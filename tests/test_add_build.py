"""Preview/apply/build integration for combined reports and all addition kinds."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
import yaml

from hamjungle.apply import apply_updates
from hamjungle.build import build_site, check_local_links
from hamjungle.catalogue import load_catalogue
from hamjungle.manage import main, preview_updates
from hamjungle.yaml_io import read_yaml

ROOT = Path(__file__).resolve().parents[1]
COMBINED = ROOT / 'reports/examples/appendix-c-combined.yaml'


def snapshot(directory):
    return {str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob('*')
            if p.is_file() and p.name != '.DS_Store'}


class AddBuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ('data', 'templates', 'website'):
            shutil.copytree(ROOT / name, self.root / name)
        self.schema = read_yaml(self.root / 'data/schema.yaml')
        self.catalogue = load_catalogue(self.root / 'data', self.schema)
        self.report = read_yaml(COMBINED)
        self.path = self.root / 'report.yaml'

    def accept(self):
        self.path.write_text(yaml.safe_dump(self.report, sort_keys=False))
        with redirect_stdout(io.StringIO()):
            preview_updates(self.path, self.root)
            apply_updates(self.path, self.root)

    def page(self, output, name):
        return BeautifulSoup((output / name).read_text(), 'html.parser')

    def test_combined_paper_report_exports_after_apply_and_preserves_sources(self):
        output = build_site(self.root)
        self.assertEqual(output, self.root / '.build/site')
        exported_before = snapshot(output)
        website_before = snapshot(self.root / 'website')
        self.assertIsNone(self.page(output, 'stoquastic.html').find(id='glstoq-stoq-001'))
        self.accept()
        self.assertEqual(snapshot(output), exported_before)
        data_before = snapshot(self.root / 'data')
        reports_before = snapshot(self.root / 'reports')
        build_site(self.root)
        card = self.page(output, 'stoquastic.html').find(id='glstoq-stoq-001')
        self.assertIsNotNone(card)
        self.assertEqual(card.select_one('.complexity-badge').get_text(strip=True), 'BPP')
        self.assertEqual(card.select_one('.ref-chip')['href'], 'references.html#Wai25')
        self.assertIn('YES:', card.get_text())
        for filename, identifier in [('electronic-structure.html', 'nr-elst-001'),
                                     ('stoquastic.html', 'qsat-stoq-001'), ('stoquastic.html', 'sc-stoq-001')]:
            self.assertIsNone(self.page(output, filename).find(id=identifier).select_one('.card-notes'))
        rendered = {card['id'] for model in self.catalogue['hamiltonians']
                    for card in self.page(output, f'{model["id"]}.html').select('.instance-card')}
        self.assertEqual(rendered, {r['id'] for r in self.catalogue['results']} | {'glstoq-stoq-001'})
        self.assertEqual(snapshot(self.root / 'website'), website_before)
        self.assertEqual(snapshot(self.root / 'data'), data_before)
        self.assertEqual(snapshot(self.root / 'reports'), reports_before)
        self.assertTrue((output / 'media/style/main.css').is_file())
        self.assertFalse((output / 'data').exists())
        self.assertFalse((output / 'src').exists())
        manifest = json.loads((output / '.build-manifest.json').read_text())
        self.assertIn(self.report['id'], manifest['applied_reports'])
        self.assertEqual(manifest['catalogue_counts']['results'], len(rendered))
        self.assertEqual(len(manifest['input_sha256']), 64)
        check_local_links(output)

    def test_all_addition_kinds_new_navigation_and_empty_models_export(self):
        additions = self.report['add']
        for kind in ('problems', 'complexity_classes', 'references', 'hamiltonians'):
            item = deepcopy(self.catalogue[kind][0])
            item['id'] = {'problems': 'build-problem', 'complexity_classes': 'BuildClass',
                          'references': 'BuildRef', 'hamiltonians': 'build-model'}[kind]
            if kind in ('complexity_classes', 'references'):
                item.pop('anchor', None)  # Exercise generated anchor defaults.
            if kind == 'problems':
                item.update(parent_problem=None, expected_complexity='BuildClass', long_name='New build problem')
            if kind == 'hamiltonians':
                item.update(long_name='New build model', problem_labels={'build-problem': 'New build problem'})
                for field in ('instances_file', 'nav_name', 'home_name', 'home_description', 'home_tags'):
                    item.pop(field, None)  # Only core fields are needed for a new model.
            additions[kind] = [item]
        empty = deepcopy(additions['hamiltonians'][0])
        empty.update(id='build-empty-model', long_name='Empty build model')
        additions['hamiltonians'].append(empty)
        additions['results'][0].update(hamiltonian_model='build-model', problem='build-problem', references=['BuildRef'])
        additions['results'][0]['result']['complexity_class'] = 'BuildClass'
        self.accept()
        output = build_site(self.root)
        self.assertFalse((self.root / 'website/build-model.html').exists())
        card = self.page(output, 'build-model.html').find(id='glstoq-stoq-001')
        self.assertEqual(card.select_one('.card-problem a')['href'], 'glossary.html#build-problem')
        self.assertEqual(card.select_one('.ref-chip')['href'], 'references.html#BuildRef')
        self.assertIsNotNone(self.page(output, 'glossary.html').find(id='BuildClass'))
        self.assertIsNotNone(self.page(output, 'glossary.html').find(id='build-problem'))
        self.assertIsNotNone(self.page(output, 'references.html').find(id='BuildRef'))
        for path in output.glob('*.html'):
            nav = self.page(output, path.name).select_one('.site-nav')
            self.assertIsNotNone(nav.select_one('[href="build-model.html"]'), path.name)
            self.assertIsNotNone(nav.select_one('[href="build-empty-model.html"]'), path.name)
        home = self.page(output, 'index.html')
        self.assertEqual(home.select_one('.model-card[href="build-model.html"] .model-count').get_text(strip=True), '1 result')
        self.assertEqual(home.select_one('.model-card[href="build-empty-model.html"] .model-count').get_text(strip=True), '0 results')
        self.assertEqual(self.page(output, 'build-empty-model.html').select('.instance-card'), [])
        check_local_links(output)

    def test_rebuild_is_deterministic_and_cleans_stale_output(self):
        self.accept()
        output = build_site(self.root)
        expected = snapshot(output)
        (output / 'stale.html').write_text('Stale output')
        build_site(self.root)
        self.assertEqual(snapshot(output), expected)

    def test_failed_export_retains_previous_successful_site(self):
        output = build_site(self.root)
        expected = snapshot(output)
        self.accept()
        template = self.root / 'templates/model.html'
        original = template.read_text()
        template.write_text(original.replace('{% block content %}',
                                             '{% block content %}{{ missing_required_value }}'))
        with self.assertRaisesRegex(ValueError, 'Could not render'):
            build_site(self.root)
        self.assertEqual(snapshot(output), expected)
        template.write_text(original)
        about = self.root / 'website/about.html'
        about.write_text(about.read_text() + '<a href="missing.html">Broken link</a>')
        with self.assertRaisesRegex(ValueError, 'missing local file'):
            build_site(self.root)
        self.assertEqual(snapshot(output), expected)

    def test_cli_combined_report_preview_apply_build_and_show(self):
        self.path.write_text(yaml.safe_dump(self.report, sort_keys=False))
        output = io.StringIO()
        with patch('hamjungle.manage.ROOT', self.root), redirect_stdout(output):
            for args in (['preview', str(self.path)], ['apply', str(self.path)], ['build', '--show']):
                with patch.object(sys, 'argv', ['jungle', *args]), patch('hamjungle.manage.show_site') as show:
                    main()
                    if args[0] == 'build':
                        show.assert_called_once_with(self.root / '.build/site')
        self.assertIn('Previewed 1 addition(s) and 3 update(s)', output.getvalue())
        self.assertIn('Built website:', output.getvalue())
        self.assertIsNotNone(self.page(self.root / '.build/site', 'stoquastic.html').find(id='glstoq-stoq-001'))


if __name__ == '__main__':
    unittest.main()
