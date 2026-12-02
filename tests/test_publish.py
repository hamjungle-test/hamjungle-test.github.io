"""Publishing confirmation, complete backups, freshness checks and recovery."""

from contextlib import redirect_stdout
from datetime import datetime
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from hamjungle.build import build_site, check_local_links
from hamjungle.manage import main
from hamjungle.publish import publish_site

ROOT = Path(__file__).resolve().parents[1]


def snapshot(directory):
    return {str(p.relative_to(directory)): p.read_bytes()
            for p in directory.rglob('*') if p.is_file()}


class PublishTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in ('data', 'templates', 'website'):
            shutil.copytree(ROOT / name, self.root / name)
        self.website = self.root / 'website'
        (self.website / 'keep.txt').write_text('Keep this non-HTML source file')
        nested = self.website / 'old-pages'
        nested.mkdir()
        (nested / 'obsolete.html').write_text('Old nested HTML not included in the build')
        self.output = build_site(self.root)

    def publish(self, answer='y'):
        with patch('builtins.input', return_value=answer), redirect_stdout(io.StringIO()):
            return publish_site(self.root)

    def test_confirmed_publish_backs_up_everything_and_replaces_html(self):
        before = snapshot(self.website)
        data = snapshot(self.root / 'data')
        exported = snapshot(self.output)
        result = self.publish()
        self.assertEqual(snapshot(result['backup']), before)
        self.assertEqual(result['backup'].parent.parent, self.root / '.backups/website')
        self.assertRegex(result['backup'].parent.name, r'^\d{4}-\d{2}-\d{2}$')
        self.assertEqual(result['website'], self.website)
        self.assertEqual((self.website / 'keep.txt').read_bytes(), before['keep.txt'])
        self.assertEqual((self.website / 'build_references.py').read_bytes(), before['build_references.py'])
        self.assertFalse((self.website / 'old-pages/obsolete.html').exists())
        self.assertFalse((self.website / '.build-manifest.json').exists())
        for name, contents in exported.items():
            if name != '.build-manifest.json':
                self.assertEqual((self.website / name).read_bytes(), contents, name)
        self.assertEqual(snapshot(self.root / 'data'), data)
        self.assertEqual(snapshot(self.output), exported)
        self.assertEqual(list((self.root / '.build').glob('publish-*')), [])
        check_local_links(self.website)

    def test_negative_empty_and_interrupted_answers_leave_everything_unchanged(self):
        before = snapshot(self.website)
        for answer in ('n', 'no', ''):
            with self.subTest(answer=answer):
                self.assertIsNone(self.publish(answer))
                self.assertEqual(snapshot(self.website), before)
        for exception in (EOFError, KeyboardInterrupt):
            with patch('builtins.input', side_effect=exception), redirect_stdout(io.StringIO()):
                self.assertIsNone(publish_site(self.root))
        self.assertFalse((self.root / '.backups').exists())

    def test_invalid_answer_reprompts_and_decline_cancels(self):
        with patch('builtins.input', side_effect=['invalid', 'n']) as prompt, redirect_stdout(io.StringIO()):
            self.assertIsNone(publish_site(self.root))
        self.assertEqual(prompt.call_count, 2)
        self.assertEqual(prompt.call_args.args, ('Are you sure? [y/n] ',))
        self.assertFalse((self.root / '.backups').exists())

    def test_stale_build_and_modified_export_are_rejected_before_prompt(self):
        for target in (self.root / 'data/references.yaml', self.root / 'templates/model.html',
                       self.website / 'about.html', self.output / 'index.html', self.output / 'extra.html'):
            with self.subTest(target=target):
                original = target.read_bytes() if target.exists() else None
                target.write_bytes((original or b'') + b'\n<!-- changed -->\n')
                with patch('builtins.input') as prompt:
                    with self.assertRaisesRegex(ValueError, 'stale|exported files changed'):
                        publish_site(self.root)
                    prompt.assert_not_called()
                if original is None:
                    target.unlink()
                else:
                    target.write_bytes(original)
        self.assertFalse((self.root / '.backups').exists())

    def test_missing_or_legacy_manifest_requires_rebuild(self):
        marker = self.output / '.build-manifest.json'
        original = marker.read_bytes()
        marker.unlink()
        with self.assertRaisesRegex(ValueError, 'Run jungle build'):
            self.publish()
        manifest = json.loads(original)
        del manifest['file_sha256']
        marker.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'Run jungle build'):
            self.publish()

    def test_edits_during_confirmation_are_detected(self):
        def confirm(_):
            (self.website / 'keep.txt').write_text('Manual edit while prompt is open')
            return 'y'
        with patch('builtins.input', side_effect=confirm), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, 'stale'):
                publish_site(self.root)
        self.assertEqual((self.website / 'keep.txt').read_text(), 'Manual edit while prompt is open')
        self.assertFalse((self.root / '.backups').exists())

    def test_backup_copy_failure_never_replaces_website(self):
        before = snapshot(self.website)
        with patch('hamjungle.publish.shutil.copytree', side_effect=OSError('Backup failed')):
            with self.assertRaisesRegex(OSError, 'Backup failed'):
                self.publish()
        self.assertEqual(snapshot(self.website), before)

    def test_failed_swap_restores_website_before_and_after_replacement(self):
        before = snapshot(self.website)
        replace = os.replace
        for after_replace in (False, True):
            with self.subTest(after_replace=after_replace):
                failed = False

                def fail_once(source, destination):
                    nonlocal failed
                    if Path(destination) == self.website and Path(source).name == 'site' and not failed:
                        failed = True
                        if after_replace:
                            replace(source, destination)
                        raise OSError('Simulated promotion failure')
                    return replace(source, destination)

                with patch('hamjungle.publish.os.replace', side_effect=fail_once):
                    with self.assertRaisesRegex(OSError, 'Simulated promotion failure'):
                        self.publish()
                self.assertEqual(snapshot(self.website), before)
                self.assertEqual(list((self.root / '.build').glob('publish-*')), [])
        backups = list((self.root / '.backups/website').glob('*/*'))
        self.assertEqual(len(backups), 2)
        for backup in backups:
            self.assertEqual(snapshot(backup), before)

    def test_repeated_publish_same_date_keeps_distinct_backups(self):
        fixed = datetime(2026, 12, 2, 12, 30, 0, tzinfo=ZoneInfo('Australia/Sydney'))
        with patch('hamjungle.publish.datetime') as clock:
            clock.now.return_value = fixed
            first = self.publish()
            saved = snapshot(first['backup'])
            build_site(self.root)
            second = self.publish()
        self.assertEqual(first['backup'].parent.name, '2026-12-02')
        self.assertNotEqual(first['backup'], second['backup'])
        self.assertEqual(snapshot(first['backup']), saved)

    def test_rollback_failure_retains_original_directory_and_backup(self):
        before = snapshot(self.website)
        replace = os.replace

        def fail_promotion_and_restore(source, destination):
            if Path(destination) == self.website:
                raise OSError('Simulated replacement failure')
            return replace(source, destination)

        with patch('hamjungle.publish.os.replace', side_effect=fail_promotion_and_restore):
            with self.assertRaisesRegex(RuntimeError, 'Restore backup'):
                self.publish()
        backups = list((self.root / '.backups/website').glob('*/*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(snapshot(backups[0]), before)
        previous = list((self.root / '.build').glob('publish-*/previous'))
        self.assertEqual(len(previous), 1)
        self.assertEqual(snapshot(previous[0]), before)

    def test_cli_publish_prompts_and_reports_local_deployment_step(self):
        output = io.StringIO()
        with patch('hamjungle.manage.ROOT', self.root), patch.object(sys, 'argv', ['jungle', 'publish']), \
                patch('builtins.input', return_value='y') as prompt, redirect_stdout(output):
            main()
        prompt.assert_called_once_with('Are you sure? [y/n] ')
        self.assertIn('Published locally:', output.getvalue())
        self.assertIn('Commit and push website/', output.getvalue())


if __name__ == '__main__':
    unittest.main()
