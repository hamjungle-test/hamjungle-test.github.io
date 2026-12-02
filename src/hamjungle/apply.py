"""Save reviewed reports with backups and rollback if a file replacement fails.

Before saving, check that the report, catalogue and validation code still match
the preview. File preparation, backup creation and replacement are separate steps.
"""

from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import uuid
import zipfile

import yaml

from .catalogue import load_catalogue
from .reports import prepare_changes
from .yaml_io import parse_yaml, read_yaml


def yaml_bytes(value):
    """Serialise a complete document, preserving dictionary order and Unicode."""

    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=110).encode('utf-8')


def fingerprint(contents):
    """Return a SHA-256 digest for detecting changes to file contents."""
    return hashlib.sha256(contents).hexdigest()


@contextmanager
def catalogue_lock(root, exclusive=False):
    """Let previews share a read lock; an apply needs exclusive access."""

    (root / '.build').mkdir(exist_ok=True)
    with (root / '.build' / 'apply.lock').open('a') as lock:
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.flock(lock, mode | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Another preview or apply is using the catalogue. Wait for it to finish.') from error
        yield


def catalogue_state(root):
    """Fingerprint input files and code; previews, backups and HTML are excluded."""

    paths = list((root / 'data').glob('*.yaml'))
    paths += list((root / 'data' / 'instances').glob('*.yaml'))
    paths += list((root / 'reports' / 'applied').glob('*.yaml'))

    source_directory = root / 'src' / 'hamjungle'

    source_names = (
        'apply.py', 'updates.py', 'reports.py', 'build.py', 'catalogue.py', 'yaml_io.py', 'manage.py', 'constants.py',
    )
    for name in source_names:
        source_path = source_directory / name
        if source_path.is_file():
            paths.append(source_path)

    hashes = {str(path.relative_to(root)): fingerprint(path.read_bytes()) for path in sorted(paths)}

    return fingerprint(json.dumps(hashes, sort_keys=True).encode())


def read_history(root):
    """Load the applied-report history and reject duplicate report IDs."""
    path = root / 'data' / 'applied_reports.yaml'
    history = read_yaml(path) if path.exists() else {'reports': []}

    if not isinstance(history, dict) or not isinstance(history.get('reports'), list):
        raise ValueError(f'{path}: expected a reports list.')
    seen = set()
    for entry in history['reports']:
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str):
            raise ValueError(f'{path}: every history entry needs an id.')
        if entry['id'] in seen:
            raise ValueError(f'{path}: repeated report id {entry["id"]}.')
        seen.add(entry['id'])
    return history


def prepare_report(report_path, root):
    """Read and revalidate a report against a stable snapshot of the catalogue."""
    state = catalogue_state(root)
    contents = Path(report_path).read_bytes()
    report = parse_yaml(contents.decode('utf-8'), source=report_path)
    schema = read_yaml(root / 'data' / 'schema.yaml')
    catalogue = load_catalogue(root / 'data', schema)
    prepared = prepare_changes(report, catalogue, schema)
    history = read_history(root)
    if any(entry['id'] == report['id'] for entry in history['reports']):
        raise ValueError(f'Report {report["id"]} has already been applied. Use a new report id for a correction.')
    if (root / 'reports' / 'applied' / f'{report["id"]}.yaml').exists():
        raise ValueError(f'An archived report named {report["id"]} already exists; it will not be overwritten.')
    if catalogue_state(root) != state:
        raise ValueError('The catalogue changed while reading it. Run preview again.')
    return {
        'report': report,
        'contents': contents,
        'prepared': prepared,
        'state': state,
        'history': history,
    }


def preview_receipt(context):
    """Describe exactly what was previewed, without storing the whole catalogue."""
    return {
        'format_version': 1,
        'report_id': context['report']['id'],
        'report_sha256': fingerprint(context['contents']),
        'catalogue_sha256': context['state'],
        'changes_sha256': fingerprint(yaml_bytes(context['prepared'])),
    }


def receipt_path(root, report_id):
    """Locate the receipt that connects an apply command to its reviewed preview."""
    return root / '.build' / 'previews' / report_id / 'receipt.yaml'


def save_preview(context, root, diff):
    """Save a receipt and readable diff; do not write catalogue data."""
    path = receipt_path(root, context['report']['id'])
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / 'changes.diff').write_text(diff, encoding='utf-8')
    path.write_bytes(yaml_bytes(preview_receipt(context)))
    return path


def build_file_updates(prepared, root):
    """Append additions and replace updates in complete catalogue documents.

    New models get an instance document even when they have no results yet.
    Grouping by path keeps additions and updates to one file in one write.
    """
    grouped = defaultdict(list)
    new_models = {
        change['id']
        for change in prepared
        if change['kind'] == 'hamiltonians' and change.get('operation') == 'add'
    }
    for change in prepared:
        if change['before'] == change['after']:
            continue
        if change['kind'] == 'results':
            model = change['after']['hamiltonian_model']
            path = Path('data') / 'instances' / f'{model}.yaml'
        else:
            path = Path('data') / f'{change["kind"]}.yaml'
        grouped[path].append(change)
        if change['kind'] == 'hamiltonians' and change.get('operation') == 'add':
            grouped.setdefault(Path('data') / 'instances' / f'{change["id"]}.yaml', [])

    files = {}
    for path, changes in grouped.items():
        is_instances = path.parent == Path('data') / 'instances'
        list_key = 'instances' if is_instances else path.stem
        if (root / path).exists():
            document = read_yaml(root / path)
        elif is_instances:
            # A model with no recorded results may not have an instance file
            # yet. Create it for additions, but never recreate a lost update target.
            if path.stem not in new_models and (
                    not changes or any(change.get('operation') != 'add' for change in changes)):
                raise ValueError(f'{path}: missing instance document; run preview again.')
            schema = read_yaml(root / 'data' / 'schema.yaml')
            document = {
                'schema_version': schema['schema_version'],
                'hamiltonian_model': path.stem,
                'instances': [],
            }
        else:
            raise ValueError(f'{path}: missing catalogue document; run preview again.')
        if not changes:
            # An existing empty instance document needs no rewrite.
            if not (root / path).exists():
                files[path] = yaml_bytes(document)
            continue
        for change in changes:
            matches = [
                index for index, record in enumerate(document[list_key])
                if record['id'] == change['id']
            ]
            if change.get('operation') == 'add':
                if matches:
                    raise ValueError(f'{path}: {change["id"]} already exists; run preview again.')
                document[list_key].append(change['after'])
            else:
                if len(matches) != 1 or document[list_key][matches[0]] != change['before']:
                    raise ValueError(f'{path}: {change["id"]} no longer matches its preview.')
                document[list_key][matches[0]] = change['after']
        files[path] = yaml_bytes(document)
    return files


def _atomic_restore(path, contents):
    """Restore one original file through a temporary neighbour and atomic replace."""
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix='.restore-')
    temporary = Path(name)
    try:
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(contents)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(mode)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_transaction(files, root, report_id, expected_state):
    """Stage every write, back up originals, then replace files with rollback on error.

    Each replacement is atomic. Multiple files are not a database transaction:
    a power loss or forced termination may require restoring the durable backup.
    """
    originals = {path: (root / path).read_bytes() if (root / path).exists() else None
                 for path in files}
    backup_directory = root / '.backups'
    backup_directory.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = backup_directory / f'{timestamp}-{report_id}-{uuid.uuid4().hex[:8]}.zip'

    with tempfile.TemporaryDirectory(dir=root / '.build') as directory:
        staged = Path(directory)
        for path, contents in files.items():
            destination = staged / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open('wb') as handle:
                handle.write(contents)
                handle.flush()
                os.fsync(handle.fileno())
            mode = stat.S_IMODE((root / path).stat().st_mode) if originals[path] is not None else 0o644
            destination.chmod(mode)

        with backup.open('xb') as handle:
            with zipfile.ZipFile(handle, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('manifest.json', json.dumps({
                    'report_id': report_id,
                    'new_files': [str(path) for path, contents in originals.items() if contents is None],
                }, indent=2))
                for path, contents in originals.items():
                    if contents is not None:
                        archive.writestr(str(path), contents)
            handle.flush()
            os.fsync(handle.fileno())
        print(f'Backup: {backup}', flush=True)

        if catalogue_state(root) != expected_state:
            raise ValueError('The catalogue changed before saving. Run preview again.')
        written = []
        try:
            for path in files:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                # Track the attempt first, so an interruption immediately after
                # replacement still restores this target.
                written.append(path)
                os.replace(staged / path, target)
        except BaseException:
            failures = []
            for path in reversed(written):
                try:
                    if originals[path] is None:
                        (root / path).unlink(missing_ok=True)
                    else:
                        _atomic_restore(root / path, originals[path])
                except BaseException as error:
                    failures.append(f'{path}: {error}')
            if failures:
                raise RuntimeError(f'Rollback incomplete. Restore {backup}. Details: {failures}')
            raise
    return backup


def apply_updates(report_path, root):
    """Explicit approval command: revalidate, check preview, back up and save YAML."""
    root = Path(root)
    with catalogue_lock(root, exclusive=True):
        context = prepare_report(report_path, root)
        report_id = context['report']['id']
        path = receipt_path(root, report_id)
        if not path.exists() or read_yaml(path) != preview_receipt(context):
            raise ValueError('Preview is missing or stale. Run preview for this report and review it first.')

        files = build_file_updates(context['prepared'], root)
        context['history']['reports'].append({
            'id': report_id,
            'sha256': fingerprint(context['contents']),
            'applied_at': datetime.now(timezone.utc).isoformat(),
        })
        files[Path('data') / 'applied_reports.yaml'] = yaml_bytes(context['history'])
        files[Path('reports') / 'applied' / f'{report_id}.yaml'] = context['contents']
        backup = write_transaction(files, root, report_id, context['state'])
    return {'id': report_id, 'files': list(files), 'backup': backup}
