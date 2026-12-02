"""Build a complete static website from accepted YAML and reusable HTML templates.

The builder never applies a report or changes data/. It reads website/ for
hand-written pages and assets, and writes the checked result to .build/site/.
"""

from collections import Counter
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import unquote, urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateError, select_autoescape
from markupsafe import Markup

from .apply import catalogue_lock, read_history
from .catalogue import load_catalogue
from .constants import SLUG_PATTERN
from .yaml_io import read_yaml

BUILD_MARKER = 'hamjungle-static-v1'


def site_file_hashes(directory):
    """Fingerprint exported files, excluding the manifest and Finder metadata."""
    hashes = {}
    for path in sorted(Path(directory).rglob('*')):
        if path.is_symlink():
            raise ValueError(f'{path}: symbolic links are not supported in a published site.')
        if path.is_file() and path.name != '.DS_Store' and path != Path(directory) / '.build-manifest.json':
            hashes[str(path.relative_to(directory))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def html_anchor(identifier):
    """Preserve the site's existing reference/class anchor convention."""
    return re.sub(r'[^A-Za-z0-9_-]', '', identifier) or 'entry'


def inline_text(value):
    """Escape text while preserving only attribute-free inline formatting tags.

    This preserves LaTeX and existing emphasis/superscripts without treating
    catalogue strings as arbitrary HTML. Do not replace this with Jinja's safe.
    """
    escaped = html.escape(str(value), quote=False)
    return Markup(re.sub(r'&lt;(/?(?:em|strong|sup|sub|code|br)\s*/?)&gt;', r'<\1>', escaped))


def class_style(identifier):
    """Translate class IDs that need special CSS names."""
    return {'#P': 'SharpP', 'P^QMA[log]': 'PQMAlog'}.get(identifier, html_anchor(identifier))


def result_style(result):
    """Choose the badge style for a complexity class or an unclassified result."""
    if result.get('complexity_class') is None:
        return {'algorithm': 'algo', 'inapprox': 'inapprox'}.get(result['result_type'], 'other')
    return class_style(result['complexity_class'])


def extra_text(value):
    """Flatten nested extra fields into readable text for a result card."""
    if isinstance(value, list):
        return '; '.join(extra_text(item) for item in value)
    if isinstance(value, dict):
        return '; '.join(f'{key}: {extra_text(item)}' for key, item in value.items())
    return str(value)


def venue_line(reference):
    """Format a reference's venue and year for the bibliography."""
    venue = reference.get('venue') or ''
    if reference.get('venue_type') == 'preprint' and venue.lower() in {'arxiv', 'arxiv.org'}:
        venue = 'arXiv preprint'
    return f'{venue}, {reference.get("year") or ""}'


def template_environment(template_directory):
    """Load templates; missing values raise errors instead of becoming blank HTML."""
    environment = Environment(
        loader=FileSystemLoader(template_directory),
        autoescape=select_autoescape(['html']),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    environment.filters.update(
        inline=inline_text,
        anchor=html_anchor,
        class_style=class_style,
        result_style=result_style,
        extra_text=extra_text,
        venue_line=venue_line,
        arxiv_id=lambda value: re.sub(r'(?i)^arxiv:', '', value).strip(),
    )
    return environment


def build_context(catalogue, schema):
    """Join shared records by ID and check links needed to render the catalogue."""
    records_by_kind = {
        kind: {record['id']: record for record in records}
        for kind, records in catalogue.items()
    }
    for kind in ('hamiltonians', 'problems', 'results'):
        for identifier in records_by_kind[kind]:
            if not SLUG_PATTERN.fullmatch(identifier):
                raise ValueError(f'{kind}: invalid id {identifier!r}.')
    reserved_page_names = {
        'index', 'glossary', 'references', 'about', 'open-problems',
        'supplementary', 'perturbation-gadgets', 'mcmc', 'cstar-algebras',
        'cluster-expansions',
    }
    if reserved_page_names.intersection(records_by_kind['hamiltonians']):
        raise ValueError('A model ID conflicts with a hand-written or shared page filename.')
    for instance in catalogue['results']:
        identifier = instance['id']
        if instance['hamiltonian_model'] not in records_by_kind['hamiltonians']:
            raise ValueError(f'{identifier}: unknown Hamiltonian model.')
        if instance['problem'] not in records_by_kind['problems']:
            raise ValueError(f'{identifier}: unknown problem {instance["problem"]!r}.')
        result = instance['result']
        if result['result_type'] not in schema['result_types']:
            raise ValueError(f'{identifier}: unknown result type.')
        complexity_class = result['complexity_class']
        if complexity_class is not None and complexity_class not in records_by_kind['complexity_classes']:
            raise ValueError(f'{identifier}: unknown complexity class.')
        if not instance['references']:
            raise ValueError(f'{identifier}: at least one reference is required.')
        for reference in instance['references']:
            if reference not in records_by_kind['references']:
                raise ValueError(f'{identifier}: unknown reference {reference!r}.')
    for reference in catalogue['references']:
        if reference.get('url'):
            url = urlsplit(reference['url'])
            if url.scheme not in {'http', 'https'} or not url.netloc:
                raise ValueError(f'{reference["id"]}: invalid reference URL.')
    for kind in ('references', 'complexity_classes'):
        anchors = [record.get('anchor', html_anchor(record['id'])) for record in catalogue[kind]]
        if len(anchors) != len(set(anchors)):
            raise ValueError(f'{kind}: duplicate HTML anchors.')
    return {
        'models': catalogue['hamiltonians'],
        'home_models': sorted(catalogue['hamiltonians'], key=lambda model: model.get('home_order', 999)),
        'counts': Counter(instance['hamiltonian_model'] for instance in catalogue['results']),
        'problems': records_by_kind['problems'],
        'references': records_by_kind['references'],
        'complexity_classes': sorted(
            catalogue['complexity_classes'],
            key=lambda item: item.get('display_order', 999),
        ),
        'problem_list': sorted(catalogue['problems'], key=lambda item: item.get('display_order', 999)),
        'reference_list': sorted(catalogue['references'], key=lambda item: item['id'].casefold()),
    }


def render_model_page(environment, model, instances, context):
    """Group one model's instances by problem and render a complete HTML page."""
    groups = {}
    for instance in instances:
        if instance['hamiltonian_model'] != model['id']:
            continue
        problem_id = instance['problem']
        if problem_id not in groups:
            default_label = context['problems'][problem_id]['long_name']
            groups[problem_id] = {
                'id': problem_id,
                'label': model.get('problem_labels', {}).get(problem_id, default_label),
                'instances': [],
            }
        groups[problem_id]['instances'].append(instance)
    return environment.get_template('model.html').render(
        **context, title=model['long_name'], model=model, groups=list(groups.values()),
    )


def render_catalogue_pages(catalogue, schema, template_directory):
    """Render all model pages, the homepage, glossary and references in memory."""
    context = build_context(catalogue, schema)
    environment = template_environment(template_directory)
    try:
        pages = {}
        for model in catalogue['hamiltonians']:
            filename = f'{model["id"]}.html'
            pages[filename] = render_model_page(environment, model, catalogue['results'], context)
        shared_pages = (
            ('index.html', 'The Hamiltonian Jungle'),
            ('glossary.html', 'Glossary'),
            ('references.html', 'References'),
        )
        for filename, title in shared_pages:
            pages[filename] = environment.get_template(filename).render(**context, title=title)
        navigation = environment.get_template('navigation.html').render(**context).strip()
    except TemplateError as error:
        raise ValueError(f'Could not render the catalogue: {error}') from error
    return pages, navigation


def copy_static_content(source, destination, generated_names, navigation):
    """Keep hand-written pages and media; refresh navigation only in output copies."""
    if not (source / 'media').is_dir():
        raise ValueError(f'Missing website media directory: {source / "media"}.')
    shutil.copytree(source / 'media', destination / 'media', ignore=shutil.ignore_patterns('.DS_Store'))
    for path in source.glob('*.html'):
        if path.name in generated_names:
            continue
        page, count = re.subn(r'<nav class="site-nav">.*?</nav>', lambda match: navigation,
                              path.read_text(encoding='utf-8'), flags=re.DOTALL)
        if count != 1:
            raise ValueError(f'{path.name}: expected one site-nav element.')
        (destination / path.name).write_text(page, encoding='utf-8')
    for name in ('CNAME', 'robots.txt'):
        if (source / name).is_file():
            shutil.copy2(source / name, destination / name)
    (destination / '.nojekyll').write_text('')


class _PageLinks(HTMLParser):
    """Collect IDs and local resource links without fetching external URLs."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.links = []

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if attributes.get('id'):
            self.ids.append(attributes['id'])
        for attribute in ('href', 'src'):
            if attributes.get(attribute):
                self.links.append(attributes[attribute])

    handle_startendtag = handle_starttag


def check_local_links(directory):
    """Check duplicate IDs, local files and HTML fragments before accepting output."""
    directory = directory.resolve()
    documents = {}
    for path in directory.glob('*.html'):
        document = _PageLinks()
        document.feed(path.read_text(encoding='utf-8'))
        documents[path.resolve()] = document
    errors = []
    for path, document in documents.items():
        if len(document.ids) != len(set(document.ids)):
            errors.append(f'{path.name}: duplicate HTML id')
        for link in document.links:
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            target = path
            if url.path:
                target = (path.parent / unquote(url.path)).resolve()
            if not target.is_relative_to(directory) or not target.is_file():
                errors.append(f'{path.name}: missing local file {link}')
            elif url.fragment and target in documents and unquote(url.fragment) not in documents[target].ids:
                errors.append(f'{path.name}: missing anchor {link}')
    if errors:
        raise ValueError('Broken local links:\n' + '\n'.join(sorted(set(errors))))


def build_input_state(root):
    """Detect manual input edits while a build is running."""
    files = list((root / 'data').rglob('*.yaml')) + list(root.glob('*.py'))
    for directory in ('templates', 'website', 'src'):
        for path in (root / directory).rglob('*'):
            if not path.is_file() or path.name == '.DS_Store' or '__pycache__' in path.parts:
                continue
            files.append(path)
    hashes = {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(set(files))}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def build_site(root):
    """Export all accepted additions and updates, preserving the last good build.

    Model pages are derived from the catalogue, including models absent from
    website/. Shared pages and navigation are regenerated for every build.
    """
    root = Path(root)
    output = root / '.build' / 'site'
    # Serialise output replacement with other builds and catalogue applications.
    with catalogue_lock(root, exclusive=True):
        if output.is_symlink():
            raise ValueError('The build output cannot be a symbolic link.')
        if output.exists():
            marker = output / '.build-manifest.json'
            if not marker.is_file() or json.loads(marker.read_text()).get('builder') != BUILD_MARKER:
                raise ValueError(f'{output}: not a recognised generated build; move it before building.')
        before = build_input_state(root)
        schema = read_yaml(root / 'data' / 'schema.yaml')
        catalogue = load_catalogue(root / 'data', schema)
        pages, navigation = render_catalogue_pages(catalogue, schema, root / 'templates')
        with tempfile.TemporaryDirectory(prefix='build-', dir=root / '.build') as temporary:
            staged = Path(temporary) / 'site'
            staged.mkdir()
            copy_static_content(root / 'website', staged, pages.keys(), navigation)
            for filename, contents in pages.items():
                (staged / filename).write_text(contents, encoding='utf-8')
            check_local_links(staged)
            manifest = {
                'builder': BUILD_MARKER,
                'generated_pages': sorted(pages),
                'models': len(catalogue['hamiltonians']),
                'results': len(catalogue['results']),
                'catalogue_counts': {kind: len(records) for kind, records in catalogue.items()},
                'input_sha256': before,
                'file_sha256': site_file_hashes(staged),
                'applied_reports': [entry['id'] for entry in read_history(root)['reports']],
            }
            (staged / '.build-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
            if before != build_input_state(root):
                raise ValueError('Build inputs changed while rendering. Run build again.')
            previous = Path(temporary) / 'previous'
            try:
                if output.exists():
                    os.replace(output, previous)
                os.replace(staged, output)
            except BaseException:
                if previous.exists() and not output.exists():
                    os.replace(previous, output)
                raise
    return output
