"""Promote a reviewed build to website/ after confirmation and a dated backup."""

from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid
from zoneinfo import ZoneInfo

from .apply import catalogue_lock
from .build import BUILD_MARKER, build_input_state, check_local_links, site_file_hashes


def checked_build(root):
    """Require a fresh, unchanged build with valid local links."""
    site = root / '.build' / 'site'
    website = root / 'website'
    if site.is_symlink() or website.is_symlink():
        raise ValueError('The build and website directories cannot be symbolic links.')
    if not website.is_dir():
        raise ValueError('Missing website/ directory.')
    marker = site / '.build-manifest.json'
    if not marker.is_file() or not (site / 'index.html').is_file():
        raise ValueError('Missing complete build. Run jungle build first.')
    manifest = json.loads(marker.read_text())
    if not isinstance(manifest, dict) or manifest.get('builder') != BUILD_MARKER:
        raise ValueError('Unrecognised build. Run jungle build first.')
    if manifest.get('input_sha256') != build_input_state(root):
        raise ValueError('The build is stale. Run jungle build and review it again.')
    if manifest.get('file_sha256') != site_file_hashes(site):
        raise ValueError('The exported files changed. Run jungle build and review it again.')
    # Check the source tree too before copying it to the backup and staging area.
    site_file_hashes(website)
    check_local_links(site)
    return site, manifest


def confirm_publish():
    """Ask until the user answers yes/no; cancellation counts as no."""
    while True:
        try:
            answer = input('Are you sure? [y/n] ').strip().lower()
        except (EOFError, KeyboardInterrupt):
            print('\nPublish cancelled.')
            return False
        if answer in {'n', 'no', ''}:
            print('Publish cancelled.')
            return False
        if answer in {'y', 'yes'}:
            return True
        print('Enter y or n.')


def publish_site(root):
    """Confirm, back up website/, then replace its HTML and overlay build assets.

    Non-HTML source files are retained. Directory renames avoid an incrementally
    deleted website; the old directory is restored if promotion fails. A crash
    between renames can require recovery from the durable dated backup.
    """
    root = Path(root).resolve()
    with catalogue_lock(root, exclusive=True):
        site, manifest = checked_build(root)
        print(f'Publish {site} to {root / "website"}. A dated backup will be saved first.')
        if not confirm_publish():
            return None

        # Detect manual edits made while the confirmation prompt was open.
        checked_build(root)
        website = root / 'website'
        original_hashes = site_file_hashes(website)
        now = datetime.now(ZoneInfo('Australia/Sydney'))
        backup = (root / '.backups' / 'website' / now.strftime('%Y-%m-%d') /
                  f'{now:%H%M%S}-{uuid.uuid4().hex[:8]}')
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(website, backup)
        if site_file_hashes(backup) != original_hashes:
            raise ValueError(f'Website backup verification failed: {backup}. No files were replaced.')
        print(f'Backup: {backup}', flush=True)

        temporary = Path(tempfile.mkdtemp(prefix='publish-', dir=root / '.build'))
        staged = temporary / 'site'
        previous = temporary / 'previous'
        completed = False
        try:
            shutil.copytree(website, staged)
            # Delete only in the staged copy. The real website is still intact.
            for path in staged.rglob('*.html'):
                path.unlink()
            shutil.copytree(site, staged, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('.build-manifest.json', '.DS_Store'))
            check_local_links(staged)
            checked_build(root)
            if site_file_hashes(website) != original_hashes:
                raise ValueError('The website changed during publishing. Run jungle build again.')
            try:
                os.replace(website, previous)
                os.replace(staged, website)
                completed = True
            except BaseException:
                if previous.exists():
                    try:
                        if website.exists():
                            os.replace(website, temporary / 'failed')
                        os.replace(previous, website)
                    except BaseException as error:
                        raise RuntimeError(
                            f'Could not restore website/. Restore backup {backup}; '
                            f'the previous directory is also at {previous}.') from error
                raise
        finally:
            # Retain a displaced original if rollback itself could not finish.
            if completed or not previous.exists():
                shutil.rmtree(temporary)
        return {
            'website': website,
            'backup': backup,
            'applied_reports': manifest.get('applied_reports', []),
        }
