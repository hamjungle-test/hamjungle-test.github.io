"""Addition previews: dependency resolution, rejection and filesystem boundaries."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import shutil
import tempfile
import unittest

from hamjungle.apply import apply_updates, catalogue_state, receipt_path
from hamjungle.catalogue import load_catalogue
from hamjungle.manage import preview_updates
from hamjungle.reports import prepare_changes
from hamjungle.updates import prepare_updates
from hamjungle.yaml_io import read_yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'reports/examples/appendix-c-frustration-free-add.yaml'


class AddPreviewTests(unittest.TestCase):
    def setUp(self):
        self.schema = read_yaml(ROOT / 'data/schema.yaml')
        self.catalogue = load_catalogue(ROOT / 'data', self.schema)
        self.report = read_yaml(EXAMPLE)

    def prepare(self, report=None):
        return prepare_changes(report or self.report, self.catalogue, self.schema)

    def complete_report(self):
        report = deepcopy(self.report)
        result = report['add']['results'][0]
        problem = deepcopy(self.catalogue['problems'][0])
        problem.update(id='example-problem', parent_problem='example-parent', expected_complexity='ExampleClass')
        parent = deepcopy(problem)
        parent.update(id='example-parent', parent_problem=None)
        complexity = deepcopy(self.catalogue['complexity_classes'][0])
        complexity.update(id='ExampleClass', anchor='ExampleClass')
        reference = deepcopy(self.catalogue['references'][0])
        reference.update(id='ExampleRef', anchor='ExampleRef')
        model = deepcopy(self.catalogue['hamiltonians'][0])
        model.update(id='example-model', instances_file='instances/example-model.yaml',
                     problem_labels={'example-problem': 'Example problem'})
        result.update(problem='example-problem', hamiltonian_model='example-model', references=['ExampleRef'])
        result['result']['complexity_class'] = 'ExampleClass'
        # Intentionally put dependents first, and the parent after its child.
        report['add'].update(problems=[problem, parent], complexity_classes=[complexity],
                             references=[reference], hamiltonians=[model])
        return report

    def test_example_prepares_without_mutating_catalogue_or_report(self):
        original, report = deepcopy(self.catalogue), deepcopy(self.report)
        prepared = self.prepare()
        self.assertIsNone(prepared[0]['before'])
        self.assertEqual(prepared[0]['operation'], 'add')
        prepared[0]['after']['references'].append('Example')
        self.assertEqual(self.catalogue, original)
        self.assertEqual(self.report, report)

    def test_all_five_kinds_and_forward_links(self):
        changes = self.prepare(self.complete_report())
        self.assertEqual({c['kind'] for c in changes}, set(self.catalogue))
        self.assertEqual(len(changes), 6)

    def test_mixed_updates_can_reference_new_problem(self):
        report = self.complete_report()
        model = self.catalogue['hamiltonians'][0]['id']
        report['update'] = {'hamiltonians': [{'id': model, 'problem_labels': {'example-problem': 'New'}}]}
        changes = self.prepare(report)
        self.assertIsNotNone(changes[-1]['before'])

    def test_update_only_preparation_is_unchanged(self):
        report = read_yaml(ROOT / 'reports/examples/example-2.yaml')
        self.assertEqual(self.prepare(report), prepare_updates(report, self.catalogue, self.schema))

    def test_duplicate_and_existing_ids(self):
        report = deepcopy(self.report)
        report['add']['results'].append(deepcopy(report['add']['results'][0]))
        with self.assertRaisesRegex(ValueError, 'Repeated'):
            self.prepare(report)
        report = deepcopy(self.report)
        report['add']['results'][0]['id'] = self.catalogue['results'][0]['id']
        with self.assertRaisesRegex(ValueError, 'already exists'):
            self.prepare(report)

    def test_missing_required_field_for_every_kind(self):
        fields = {'results': 'result', 'problems': 'problem_statement', 'hamiltonians': 'equation',
                  'complexity_classes': 'quantifiers', 'references': 'authors'}
        for kind, field in fields.items():
            with self.subTest(kind=kind):
                report = self.complete_report()
                del report['add'][kind][0][field]
                with self.assertRaisesRegex(ValueError, 'missing fields'):
                    self.prepare(report)

    def test_unknown_links_include_nested_classes_and_reference_arrays(self):
        for field in ('problem', 'hamiltonian_model', 'references', 'complexity_class'):
            with self.subTest(field=field):
                report = deepcopy(self.report)
                result = report['add']['results'][0]
                if field == 'complexity_class':
                    result['result'][field] = 'Missing'
                else:
                    result[field] = ['Missing'] if field == 'references' else 'missing'
                with self.assertRaisesRegex(ValueError, 'unknown'):
                    self.prepare(report)

    def test_invalid_fields_types_versions_and_enums(self):
        for field, value in [('nmae', 'Typo'), ('schema_version', '1.0'), ('conditions', 'wrong'),
                             ('id', '../escape'), ('references', [])]:
            with self.subTest(field=field):
                report = deepcopy(self.report)
                report['add']['results'][0][field] = value
                with self.assertRaises(ValueError):
                    self.prepare(report)
        report = deepcopy(self.report)
        report['add']['results'][0]['result']['result_type'] = 'invalid'
        with self.assertRaisesRegex(ValueError, 'expected one of'):
            self.prepare(report)

    def test_parent_cycles_and_problem_extra_contracts(self):
        report = self.complete_report()
        report['add']['problems'][1]['parent_problem'] = 'example-problem'
        with self.assertRaisesRegex(ValueError, 'cycle'):
            self.prepare(report)
        report = self.complete_report()
        report['add']['results'][0]['extras'] = {'undeclared': 'value'}
        with self.assertRaisesRegex(ValueError, 'declared'):
            self.prepare(report)
        report = self.complete_report()
        report['add']['problems'][0]['has_reductions'] = False
        with self.assertRaisesRegex(ValueError, 'has_reductions'):
            self.prepare(report)

    def test_build_conflicts_and_reference_years(self):
        report = self.complete_report()
        report['add']['hamiltonians'][0].update(id='index', instances_file='instances/index.yaml')
        report['add']['results'][0]['hamiltonian_model'] = 'index'
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            self.prepare(report)
        report = self.complete_report()
        report['add']['complexity_classes'][0]['anchor'] = 'P'
        with self.assertRaisesRegex(ValueError, 'duplicate HTML anchors'):
            self.prepare(report)
        report = self.complete_report()
        report['add']['references'][0].update(year=None, stub=False)
        with self.assertRaisesRegex(ValueError, 'positive integer year'):
            self.prepare(report)
        report['add']['references'][0]['stub'] = True
        self.prepare(report)

    def test_invalid_envelopes_and_conflicting_operations(self):
        for section in ({}, {'results': []}, {'unknown': [{'id': 'test'}]}):
            report = deepcopy(self.report)
            report['add'] = section
            with self.assertRaises(ValueError):
                self.prepare(report)
        report = deepcopy(self.report)
        report['update'] = {'results': [{'id': report['add']['results'][0]['id'], 'notes': 'Conflict'}]}
        with self.assertRaisesRegex(ValueError, 'both add and update'):
            self.prepare(report)

    def test_preview_writes_receipt_and_diff_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'data', root / 'data')
            report = root / 'report.yaml'
            shutil.copy2(EXAMPLE, report)
            before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            output = io.StringIO()
            with redirect_stdout(output):
                preview_updates(report, root)
            self.assertIn('add results: glstoq-stoq-001', output.getvalue())
            self.assertIn('Destination: data/instances/stoquastic.yaml', output.getvalue())
            self.assertIn('--- /dev/null', output.getvalue())
            receipt = receipt_path(root, self.report['id'])
            self.assertTrue(receipt.is_file())
            self.assertTrue((receipt.parent / 'changes.diff').is_file())
            for path, contents in before.items():
                self.assertEqual((root / path).read_bytes(), contents)
            added = {str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()} - set(before)
            self.assertEqual(added, {'.build/apply.lock', str(receipt.relative_to(root)),
                                     str((receipt.parent / 'changes.diff').relative_to(root))})

    def test_catalogue_fingerprint_includes_shared_metadata_and_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'data', root / 'data')
            state = catalogue_state(root)
            path = root / 'data/schema.yaml'
            path.write_text(path.read_text() + '\n# changed\n')
            self.assertNotEqual(state, catalogue_state(root))

    def test_update_only_preview_and_apply_still_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'data', root / 'data')
            report = ROOT / 'reports/examples/example-1.yaml'
            with redirect_stdout(io.StringIO()):
                preview_updates(report, root)
                applied = apply_updates(report, root)
            self.assertTrue(applied['backup'].is_file())
            catalogue = load_catalogue(root / 'data', self.schema)
            result = next(r for r in catalogue['results'] if r['id'] == 'lh-heis-101')
            self.assertEqual(result['notes'], 'Demonstration only.')
            self.assertTrue((root / 'reports/applied/example-1.yaml').is_file())


if __name__ == '__main__':
    unittest.main()
