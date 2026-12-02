"""End-to-end addition application, stale previews, backups and rollback."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from hamjungle.apply import apply_updates, build_file_updates, catalogue_lock, prepare_report
from hamjungle.build import render_catalogue_pages
from hamjungle.catalogue import load_catalogue
from hamjungle.manage import preview_updates
from hamjungle.yaml_io import read_yaml
import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'reports/examples/appendix-c-frustration-free-add.yaml'


class AddApplyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        shutil.copytree(ROOT / 'data', self.root / 'data')
        shutil.copytree(ROOT / 'src/hamjungle', self.root / 'src/hamjungle')
        self.schema = read_yaml(self.root / 'data/schema.yaml')
        self.original = load_catalogue(self.root / 'data', self.schema)
        self.report = read_yaml(EXAMPLE)
        self.path = self.root / 'report.yaml'

    def save(self):
        self.path.write_text(yaml.safe_dump(self.report, sort_keys=False))

    def preview(self):
        self.save()
        with redirect_stdout(io.StringIO()):
            preview_updates(self.path, self.root)

    def apply(self):
        with redirect_stdout(io.StringIO()):
            return apply_updates(self.path, self.root)

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for directory in ('data', 'reports')
                for p in (self.root / directory).rglob('*') if p.is_file()}

    def linked_report(self):
        additions = self.report['add']
        for kind in ('problems', 'complexity_classes', 'references', 'hamiltonians'):
            record = deepcopy(self.original[kind][0])
            record['id'] = {'problems': 'example-problem', 'complexity_classes': 'ExampleClass',
                            'references': 'ExampleRef', 'hamiltonians': 'example-model'}[kind]
            if kind in ('complexity_classes', 'references'):
                record['anchor'] = record['id']
            if kind == 'problems':
                record.update(parent_problem=None, expected_complexity='ExampleClass')
            if kind == 'hamiltonians':
                record.update(instances_file='instances/example-model.yaml',
                              problem_labels={'example-problem': 'Example'})
            additions[kind] = [record]
        result = additions['results'][0]
        result.update(hamiltonian_model='example-model', problem='example-problem', references=['ExampleRef'])
        result['result']['complexity_class'] = 'ExampleClass'
        self.report['update'] = {'results': [{'id': self.original['results'][0]['id'], 'notes': 'Updated together'}],
                                 'problems': [{'id': self.original['problems'][0]['id'], 'summary': 'Updated together'}]}

    def test_example_appends_without_changing_existing_records_and_archives(self):
        self.preview()
        before = self.snapshot()
        applied = self.apply()
        catalogue = load_catalogue(self.root / 'data', self.schema)
        new_result = self.report['add']['results'][0]
        self.assertEqual([r for r in catalogue['results'] if r['id'] == new_result['id']], [new_result])
        self.assertEqual([r for r in catalogue['results'] if r['id'] != new_result['id']], self.original['results'])
        self.assertEqual(read_yaml(self.root / 'data/applied_reports.yaml')['reports'][-1]['id'], self.report['id'])
        archive = self.root / 'reports/applied' / f'{self.report["id"]}.yaml'
        self.assertEqual(archive.read_bytes(), self.path.read_bytes())
        with zipfile.ZipFile(applied['backup']) as backup:
            self.assertEqual(backup.read('data/instances/stoquastic.yaml'), before['data/instances/stoquastic.yaml'])
            self.assertEqual(json.loads(backup.read('manifest.json'))['new_files'], [str(archive.relative_to(self.root))])
        for path, contents in before.items():
            if path not in {'data/instances/stoquastic.yaml', 'data/applied_reports.yaml'}:
                self.assertEqual((self.root / path).read_bytes(), contents)
        accepted = self.snapshot()
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.snapshot(), accepted)

    def test_linked_additions_and_updates_persist_and_render(self):
        self.linked_report()
        self.preview()
        applied = self.apply()
        catalogue = load_catalogue(self.root / 'data', self.schema)
        for kind, records in self.report['add'].items():
            stored = {r['id']: r for r in catalogue[kind]}
            for record in records:
                self.assertEqual(stored[record['id']], record)
        for kind, records in self.report['update'].items():
            stored = {r['id']: r for r in catalogue[kind]}
            for record in records:
                for field, value in record.items():
                    self.assertEqual(stored[record['id']][field], value)
        document = read_yaml(self.root / 'data/instances/example-model.yaml')
        self.assertEqual(document['schema_version'], self.schema['schema_version'])
        self.assertEqual(document['hamiltonian_model'], 'example-model')
        self.assertEqual(document['instances'], self.report['add']['results'])
        pages, _ = render_catalogue_pages(catalogue, self.schema, ROOT / 'templates')
        self.assertIn(self.report['add']['results'][0]['id'], pages['example-model.html'])
        with zipfile.ZipFile(applied['backup']) as backup:
            self.assertIn('data/instances/example-model.yaml', json.loads(backup.read('manifest.json'))['new_files'])

    def test_model_without_results_creates_empty_instance_document(self):
        self.linked_report()
        del self.report['add']['results']
        self.preview()
        self.apply()
        document = read_yaml(self.root / 'data/instances/example-model.yaml')
        self.assertEqual(document, {'schema_version': self.schema['schema_version'],
                                    'hamiltonian_model': 'example-model', 'instances': []})
        load_catalogue(self.root / 'data', self.schema)

    def test_multiple_additions_and_update_share_one_instance_file(self):
        result = deepcopy(self.report['add']['results'][0])
        result['id'] = 'glstoq-stoq-002'
        self.report['add']['results'].append(result)
        self.report['update'] = {'results': [{'id': 'lhp-stoq-001', 'notes': 'Updated together'}]}
        self.preview()
        self.apply()
        records = read_yaml(self.root / 'data/instances/stoquastic.yaml')['instances']
        self.assertEqual(records[-2:], self.report['add']['results'])
        self.assertEqual(next(r for r in records if r['id'] == 'lhp-stoq-001')['notes'], 'Updated together')

    def test_first_result_for_existing_model_without_instance_document(self):
        # This is a valid catalogue state: a model may have no results yet.
        instance_path = self.root / 'data/instances/stoquastic.yaml'
        instance_path.unlink()
        self.preview()
        self.apply()
        self.assertEqual(read_yaml(instance_path)['instances'], self.report['add']['results'])

    def test_missing_preview_is_rejected_without_catalogue_writes(self):
        self.save()
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'Preview is missing or stale'):
            self.apply()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / '.backups').exists())

    def test_report_catalogue_schema_and_code_changes_invalidate_preview(self):
        for target in ('report.yaml', 'data/references.yaml', 'data/schema.yaml', 'src/hamjungle/reports.py'):
            with self.subTest(target=target):
                self.preview()
                path = self.root / target
                original = path.read_bytes()
                path.write_bytes(original + b'\n# changed after preview\n')
                before = self.snapshot()
                with self.assertRaisesRegex(ValueError, 'Preview is missing or stale'):
                    self.apply()
                self.assertEqual(self.snapshot(), before)
                path.write_bytes(original)
        self.assertFalse((self.root / '.backups').exists())

    def test_mid_write_failure_restores_all_files_and_removes_new_files(self):
        self.linked_report()
        self.preview()
        before = self.snapshot()
        replace = os.replace
        archive = self.root / 'reports/applied' / f'{self.report["id"]}.yaml'

        def fail_after_archive(source, destination):
            replace(source, destination)
            if Path(destination) == archive:
                raise OSError('simulated failure after final replacement')

        with patch('hamjungle.apply.os.replace', side_effect=fail_after_archive):
            with self.assertRaisesRegex(OSError, 'simulated failure'):
                self.apply()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / 'data/instances/example-model.yaml').exists())
        backups = list((self.root / '.backups').glob('*.zip'))
        self.assertEqual(len(backups), 1)
        with zipfile.ZipFile(backups[0]) as backup:
            for name in backup.namelist():
                if name != 'manifest.json':
                    self.assertEqual(backup.read(name), before[name])
        # A clean rollback leaves the reviewed receipt usable for a retry.
        self.apply()

    def test_lock_contention_rejects_apply(self):
        self.preview()
        with catalogue_lock(self.root, exclusive=True):
            with self.assertRaisesRegex(ValueError, 'Another preview or apply'):
                self.apply()

    def test_file_preparation_rechecks_addition_collisions(self):
        self.preview()
        context = prepare_report(self.path, self.root)
        self.apply()
        with self.assertRaisesRegex(ValueError, 'already exists'):
            build_file_updates(context['prepared'], self.root)


if __name__ == '__main__':
    unittest.main()
