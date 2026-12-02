"""Preview and apply reports, build the website, then publish the reviewed build."""

import argparse
import difflib
from pathlib import Path
import subprocess
import sys

import yaml

from .apply import apply_updates, catalogue_lock, prepare_report, save_preview
from .build import build_site
from .constants import CYN, GRN, RED, RST
from .publish import publish_site

ROOT = Path(__file__).resolve().parents[2]


def show_site(output):
    """Open the generated homepage specifically in Google Chrome on macOS."""
    homepage = (Path(output) / 'index.html').resolve()
    if not homepage.is_file():
        raise ValueError(f'Generated homepage not found: {homepage}')
    if sys.platform != 'darwin':
        raise ValueError('--show currently supports Google Chrome on macOS.')
    try:
        subprocess.run(['open', '-a', 'Google Chrome', homepage.as_uri()], check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(
            f'The site is built at {homepage}, but Chrome could not be opened: {error}'
        ) from error


def preview_updates(report_path, root=ROOT):
    """Show proposed changes and save a receipt for a later apply command."""
    with catalogue_lock(root):
        context = prepare_report(report_path, root)
        return display_preview(context, root)


def colour_diff(lines):
    """Highlight removed, added and section-header lines in a terminal diff."""
    coloured_lines = []
    for line in lines:
        if line.startswith('-'):
            coloured_lines.append(f'{RED}{line}{RST}')
        elif line.startswith('+'):
            coloured_lines.append(f'{GRN}{line}{RST}')
        elif line.startswith('@@'):
            coloured_lines.append(f'{CYN}{line}{RST}')
        else:
            coloured_lines.append(line)
    return ''.join(coloured_lines)


def display_preview(context, root):
    """Print a prepared diff and save its receipt while the read lock is held."""
    prepared = context['prepared']
    all_diffs = []

    for change in prepared:
        is_add = change.get('operation') == 'add'
        before = '' if is_add else yaml.safe_dump(change['before'], sort_keys=False, allow_unicode=True)
        after = yaml.safe_dump(change['after'], sort_keys=False, allow_unicode=True)
        label = f'{"add " if is_add else ""}{change["kind"]}: {change["id"]}'
        if change['kind'] == 'results':
            model_id = change['after']['hamiltonian_model']
            destination = f'data/instances/{model_id}.yaml'
        else:
            destination = f'data/{change["kind"]}.yaml'
        print(label)
        if is_add:
            print(f'Destination: {destination}')
        diff_lines = difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile='/dev/null' if is_add else f'{change["id"]} (current)',
            tofile=f'{change["id"]} (proposed)',
        )

        diff = colour_diff(diff_lines)
        print(diff or 'No changes: the supplied values already match.', end='\n')
        saved_diff = f'{label}\n'
        if is_add:
            saved_diff += f'Destination: {destination}\n'
        saved_diff += f'{diff or "No changes."}\n'
        all_diffs.append(saved_diff)

    receipt = save_preview(context, root, '\n'.join(all_diffs))
    additions = sum(change.get('operation') == 'add' for change in prepared)
    if additions:
        print(f'Previewed {additions} addition(s) and {len(prepared) - additions} update(s). '
              'No catalogue files were changed.')
    else:
        print(f'Previewed {len(prepared)} record update(s). No catalogue files were changed.')
    print(f'Preview receipt: {receipt}')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    preview = commands.add_parser('preview', help='Show proposed catalogue changes without saving.')
    preview.add_argument('report', type=Path)
    apply_command = commands.add_parser('apply', help='Approve and save a previously previewed report.')
    apply_command.add_argument('report', type=Path)
    build = commands.add_parser('build', help='Render accepted YAML to .build/site without changing sources.')
    build.add_argument('--show', action='store_true', help='Open the built site in Google Chrome (macOS).')
    commands.add_parser('publish', help='Confirm, back up website/ and replace it with .build/site/.')
    arguments = parser.parse_args()
    try:
        if arguments.command == 'preview':
            preview_updates(arguments.report, ROOT)
        elif arguments.command == 'apply':
            result = apply_updates(arguments.report, ROOT)
            print(f'Applied {result["id"]}. Saved:')
            for path in result['files']:
                print(f'  {path}')
            print('Catalogue YAML updated. HTML generation is a separate step.')
        elif arguments.command == 'build':
            output = build_site(ROOT)
            print(f'Built website: {output}')
            print('All model pages, homepage, glossary and references were regenerated.')
            if arguments.show:
                show_site(output)
        else:
            result = publish_site(ROOT)
            if result is not None:
                print(f'Published locally: {result["website"]}')
                print('Commit and push website/ to main to trigger the GitHub Pages deployment.')
    except (ValueError, OSError, RuntimeError) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
