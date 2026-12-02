"""Prepare catalogue updates in memory."""

from copy import deepcopy
from urllib.parse import urlsplit

from .constants import CATALOGUE_KINDS, SLUG_PATTERN

UPDATE_KINDS = (*CATALOGUE_KINDS, 'results')


def validate_report(report, operation="update"):
    """Check one add/update section and return its entries grouped by record kind."""

    if not isinstance(report, dict):
        raise ValueError('The report must be a YAML mapping.')

    unknown = set(report) - {'submission_version', 'id', 'description', operation}

    if unknown:
        raise ValueError(
            f'Unsupported report fields: {sorted(unknown)}. '
            f'This validator supports {operation} only.'
        )
    if type(report.get('submission_version')) is not int or report['submission_version'] != 1:
        raise ValueError('The report needs submission_version: 1.')
    if not isinstance(report.get('id'), str) or not SLUG_PATTERN.fullmatch(report['id']):
        raise ValueError('The report needs a lower-kebab-case id.')
    if 'description' in report and not isinstance(report['description'], str):
        raise ValueError('The report description must be a string.')

    section = report.get(operation)

    if not isinstance(section, dict) or not section:
        raise ValueError(f'{operation} must contain at least one record kind.')

    unknown = set(section) - set(UPDATE_KINDS)

    if unknown:
        raise ValueError(
            f'Unsupported {operation} kinds: {sorted(unknown)}. '
            f'Allowed: {", ".join(UPDATE_KINDS)}.'
        )
    for kind, entries in section.items():
        if not isinstance(entries, list) or not entries:
            raise ValueError(f'{operation}.{kind} must be a nonempty list.')
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get('id'), str) or not entry['id'].strip():
                raise ValueError(f'Each {kind} {operation} needs a nonempty string id.')
            record_id = entry['id']

            # Class and reference IDs can contain punctuation: '#P', 'P^QMA[log]', 'KPT+24'.
            if kind in {'results', 'problems', 'hamiltonians'} and not SLUG_PATTERN.fullmatch(record_id):
                raise ValueError(f'Invalid {kind} id: {record_id!r}.')
            if record_id in seen:
                raise ValueError(f'Repeated {kind} {operation}: {record_id}.')
            if len(entry) == 1:
                raise ValueError(f'{record_id}: supply at least one field to {operation}.')
            seen.add(record_id)

    return section


def find_record(records, record_id, kind):
    """Find exactly one existing record; updates cannot create records."""

    matches = [record for record in records if record['id'] == record_id]

    label = 'instance' if kind == 'results' else kind

    if not matches:
        raise ValueError(
            f'Unknown {label} id: {record_id}. '
            'An update cannot create a record.'
        )
    if len(matches) > 1:
        raise ValueError(f'Duplicate catalogue {kind} id: {record_id}.')

    return matches[0]


def field_rules(schema, kind):
    """Map a report kind to its update rules in the catalogue schema."""

    if kind not in UPDATE_KINDS:
        raise ValueError(f'Unsupported record kind: {kind}.')

    filename = 'instances/*.yaml' if kind == 'results' else f'{kind}.yaml'

    return schema['files'][filename]['update_fields']


def validate_value(value, rule, schema, field):
    """Interpret small schema vocabulary, including nested lists and mappings."""

    if value is None and rule.get('nullable', False):
        return

    types = {
        'string': str,
        'array': list,
        'object': dict,
        'integer': int,
        'number': (int, float),
        'boolean': bool
    }

    allowed = rule['type'] if isinstance(rule['type'], list) else [rule['type']]

    if any(name not in types for name in allowed):
        raise ValueError(f'{field}: unsupported schema type {allowed!r}.')

    # Python treats bool as a subclass of int; the YAML schema does not.
    matches = False
    for name in allowed:
        if name in {'integer', 'number'} and isinstance(value, bool):
            continue
        if isinstance(value, types[name]):
            matches = True
            break

    if not matches:
        raise ValueError(f'{field}: expected {" or ".join(allowed)}.')

    if isinstance(value, str) and not rule.get('allow_empty', True) and not value.strip():
        raise ValueError(f'{field}: cannot be empty.')

    if type(value) in (int, float) and 'minimum' in rule and value < rule['minimum']:
        raise ValueError(f'{field}: must be at least {rule["minimum"]}.')

    choices = schema[rule['enum_from']] if 'enum_from' in rule else rule.get('enum')

    if choices is not None and value not in choices:
        raise ValueError(f'{field}: expected one of {", ".join(choices)}.')

    if rule.get('format') == 'http_url':
        url = urlsplit(value)
        if url.scheme not in {'http', 'https'} or not url.netloc:
            raise ValueError(f'{field}: expected an HTTP or HTTPS URL.')

    if isinstance(value, list) and 'items' in rule:
        item_rule = {'type': rule['items']} if isinstance(rule['items'], str) else rule['items']

        for index, item in enumerate(value):
            validate_value(item, item_rule, schema, f'{field}[{index}]')

    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise ValueError(f'{field}: mapping keys must be strings.')

        missing = set(rule.get('required', [])) - set(value)
        if missing:
            raise ValueError(f'{field}: missing fields {sorted(missing)}.')
        if 'properties' in rule:
            unknown = set(value) - set(rule['properties'])
            if unknown:
                raise ValueError(f'{field}: unknown fields {sorted(unknown)}.')
            for key, item in value.items():
                validate_value(item, rule['properties'][key], schema, f'{field}.{key}')
        if 'values' in rule:
            for key, item in value.items():
                validate_value(item, rule['values'], schema, f'{field}.{key}')


def validate_changes(changes, schema, kind='results'):
    """Validate supplied fields."""

    if not isinstance(changes, dict) or not changes:
        raise ValueError('Supply a nonempty mapping of fields to change.')

    rules = field_rules(schema, kind)
    unknown = set(changes) - set(rules)

    if unknown:
        raise ValueError(
            f'Fields not enabled for {kind} updates: {sorted(unknown)}. '
            f'Allowed fields: {", ".join(rules)}.'
        )

    for field, value in changes.items():
        validate_value(value, rules[field], schema, field)


def update_record(record, changes, schema, kind):
    """Return a validated copy with whole-field replacements."""

    validate_changes(changes, schema, kind)
    updated = deepcopy(record)
    updated.update(deepcopy(changes))

    if kind == 'references' and not updated.get('stub', False):
        if type(updated.get('year')) is not int or updated['year'] < 1:
            raise ValueError('A non-stub reference needs a positive integer year.')
    return updated


def _validate_problem_contract(problem, instances, schema):
    """Prevent metadata changes that invalidate existing instances of this problem."""

    definitions = problem.get('extra_fields', [])
    declared = {field['key']: field for field in definitions}

    if len(declared) != len(definitions):
        raise ValueError('extra_fields contains repeated keys.')

    if bool(problem.get('has_reductions')) != ('reductions' in declared):
        raise ValueError('has_reductions must agree with the reductions declaration in extra_fields.')

    supported = {
        'string',
        'integer',
        'number',
        'boolean',
        'array',
        'object',
        'array<string>'
    }

    for definition in definitions:
        for descriptor in definition.get('schema', {}).values():
            if descriptor not in supported:
                raise ValueError(f'Unsupported extra-field schema descriptor: {descriptor!r}.')

    for instance in instances:
        if instance['problem'] != problem['id']:
            continue
        for key, value in instance.get('extras', {}).items():
            if key not in declared:
                raise ValueError(f'{instance["id"]}: extras.{key} would no longer be declared.')

            definition = declared[key]
            validate_value(value, {'type': definition['type']}, schema, f'{instance["id"]}.extras.{key}')

            if key == 'reductions' and not problem.get('has_reductions'):
                raise ValueError(f'{instance["id"]}: existing reductions require has_reductions: true.')

            for subkey, descriptor in definition.get('schema', {}).items():
                if isinstance(value, dict) and subkey in value:
                    if descriptor == 'array<string>':
                        rule = {'type': 'array', 'items': 'string'}
                    else:
                        rule = {'type': descriptor}
                    validate_value(value[subkey], rule, schema, f'{instance["id"]}.extras.{key}.{subkey}')


def validate_related_updates(prepared, candidate, schema):
    """Check links against the complete candidate, after all updates are prepared."""

    for change in prepared:
        kind, record = change['kind'], change['after']
        for field, rule in field_rules(schema, kind).items():
            value = record.get(field)
            if value is None:
                continue

            target_kind = rule.get('reference_to') or rule.get('keys_reference_to')

            if not target_kind:
                continue

            if target_kind not in candidate:
                raise ValueError(f'Load {target_kind} to validate {kind}.{field}.')

            known = {entry['id'] for entry in candidate[target_kind]}
            targets = value.keys() if 'keys_reference_to' in rule else [value]

            for target in targets:
                if target not in known:
                    raise ValueError(f'{kind} {record["id"]}: {field} refers to unknown {target_kind} id {target!r}.')

            if kind == 'problems' and field == 'parent_problem':
                parents = {entry['id']: entry.get('parent_problem') for entry in candidate['problems']}
                visited = {record['id']}

                while value is not None:
                    if value in visited:
                        raise ValueError(f'{record["id"]}: parent_problem would create a cycle.')

                    visited.add(value)
                    value = parents.get(value)

        if kind != 'problems':
            continue
        contract_changed = any(
            change['before'].get(field) != record.get(field)
            for field in ('has_reductions', 'extra_fields')
        )
        if contract_changed:
            if 'results' not in candidate:
                raise ValueError('Load results before changing problem extra-field contracts.')
            _validate_problem_contract(record, candidate['results'], schema)


def prepare_updates(report, catalogue, schema):
    """Return kind/id/before/after records for every update, or fail without mutation."""
    grouped = validate_report(report)
    candidate = deepcopy(catalogue)
    prepared = []

    for kind, entries in grouped.items():
        if kind not in candidate:
            raise ValueError(f'The {kind} catalogue has not been loaded.')

        for entry in entries:
            record_id = entry['id']
            original = find_record(candidate[kind], record_id, kind)
            changes = {field: value for field, value in entry.items() if field != 'id'}

            try:
                updated = update_record(original, changes, schema, kind)
            except ValueError as error:
                raise ValueError(f'{kind} {record_id}: {error}') from error

            prepared.append(
                {
                    'kind': kind,
                    'id': record_id,
                    'before': deepcopy(original),
                    'after': updated
                }
            )
            # Store a separate copy so link validation sees the final candidate.
            candidate[kind][candidate[kind].index(original)] = deepcopy(updated)

    validate_related_updates(prepared, candidate, schema)
    return prepared


# Small compatibility wrappers for the first lesson's instance-specific functions.
def find_instance(instances, instance_id):
    return find_record(instances, instance_id, 'instance')


def update_instance(instance, changes, schema):
    return update_record(instance, changes, schema, 'results')


def prepare_instance_updates(report, instances, schema):
    if set(validate_report(report)) != {'results'}:
        raise ValueError('Use prepare_updates() for shared metadata updates.')

    return prepare_updates(report, {'results': instances}, schema)
