"""Read YAML files."""

from pathlib import Path

import yaml


class UniqueKeyLoader(yaml.SafeLoader):
    """A safe YAML loader that rejects repeated keys."""


def _unique_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)

        if not isinstance(key, str):
            raise ValueError(f'YAML keys must be strings (line {key_node.start_mark.line + 1}).')
        if key in mapping:
            raise ValueError(f'Duplicate YAML key {key!r} (line {key_node.start_mark.line + 1}).')

        mapping[key] = loader.construct_object(value_node, deep=deep)

    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _unique_mapping,
)


def read_yaml(path):
    """Return a YAML file's contents as Python dictionaries, lists and values."""
    path = Path(path)
    try:
        contents = path.read_text(encoding='utf-8')
    except OSError as error:
        raise ValueError(f'{path}: {error}') from error

    return parse_yaml(contents, source=path)


def parse_yaml(contents, source='YAML'):
    """Parse YAML text using the same duplicate-key checks as read_yaml."""
    try:
        return yaml.load(contents, Loader=UniqueKeyLoader)
    except (yaml.YAMLError, ValueError) as error:
        raise ValueError(f'{source}: {error}') from error
