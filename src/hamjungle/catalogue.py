"""Load the YAML catalogues; validation and updates are handled separately."""

from .constants import CATALOGUE_KINDS
from .yaml_io import read_yaml


def load_instances(data_directory, schema):
    """Collect the existing instances from each model's YAML file."""

    instances = []
    paths = sorted((data_directory / 'instances').glob('*.yaml'))

    if not paths:
        raise ValueError(f'No instance YAML files found in {data_directory / "instances"}.')

    seen = set()
    for path in paths:
        document = read_yaml(path)
        if not isinstance(document, dict) or not isinstance(document.get('instances'), list):
            raise ValueError(f'{path}: expected a mapping containing an instances list.')
        if document.get('schema_version') != schema['schema_version']:
            raise ValueError(f'{path}: unsupported schema_version.')
        if document.get('hamiltonian_model') != path.stem:
            raise ValueError(f'{path}: model does not match the filename.')
        for instance in document['instances']:
            if not isinstance(instance, dict) or not isinstance(instance.get('id'), str):
                raise ValueError(f'{path}: each instance needs a string id.')
            if instance.get('hamiltonian_model') != path.stem:
                raise ValueError(f'{path}: instance {instance["id"]} has a different model.')
            if instance.get('schema_version') != schema['schema_version']:
                raise ValueError(f'{path}: instance {instance["id"]} has an unsupported schema_version.')
            if instance['id'] in seen:
                raise ValueError(f'Duplicate catalogue instance id: {instance["id"]}.')

            seen.add(instance['id'])
            instances.append(instance)

    return instances


def load_catalogue(data_directory, schema):
    """Load the four shared catalogues and the separately stored result instances."""
    catalogue = {}

    for kind in CATALOGUE_KINDS:
        path = data_directory / f'{kind}.yaml'
        document = read_yaml(path)

        if not isinstance(document, dict) or not isinstance(document.get(kind), list):
            raise ValueError(f'{path}: expected a mapping containing a {kind} list.')
        if document.get('schema_version') != schema['schema_version']:
            raise ValueError(f'{path}: unsupported schema_version.')
        seen = set()
        for record in document[kind]:
            if not isinstance(record, dict) or not isinstance(record.get('id'), str) or not record['id'].strip():
                raise ValueError(f'{path}: each record needs a nonempty string id.')
            if record['id'] in seen:
                raise ValueError(f'{path}: duplicate record id {record["id"]}.')

            seen.add(record['id'])

        catalogue[kind] = document[kind]

    catalogue['results'] = load_instances(data_directory, schema)

    return catalogue
