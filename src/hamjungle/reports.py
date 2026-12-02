"""Prepare additions and updates against one candidate catalogue, without writes."""

from copy import deepcopy

from .updates import (
    _validate_problem_contract,
    field_rules,
    find_record,
    update_record,
    validate_related_updates,
    validate_report,
    validate_value,
)


def addition_rules(schema, kind):
    """Additions accept shared field rules plus explicitly declared creation fields."""
    filename = 'instances/*.yaml' if kind == 'results' else f'{kind}.yaml'
    definition = schema['files'][filename]
    rules = {
        'id': {'type': 'string', 'allow_empty': False},
        **field_rules(schema, kind),
        **definition['add_fields'],
    }
    return rules, definition['add_required']


def validate_addition(record, kind, schema):
    """Check a new record's fields before adding it to the candidate catalogue."""
    rules, required = addition_rules(schema, kind)
    missing = set(required) - set(record)
    unknown = set(record) - set(rules)
    if missing:
        raise ValueError(f'{kind} {record["id"]}: missing fields {sorted(missing)}.')
    if unknown:
        raise ValueError(f'{kind} {record["id"]}: unknown fields {sorted(unknown)}.')
    for field, value in record.items():
        validate_value(value, rules[field], schema, f'{kind} {record["id"]}.{field}')
    if kind == 'results':
        if record['schema_version'] != schema['schema_version']:
            raise ValueError(f'{record["id"]}: unsupported schema_version.')
        if not record['references']:
            raise ValueError(f'{record["id"]}: at least one reference is required.')
    if kind == 'references' and not record.get('stub', False):
        if type(record['year']) is not int or record['year'] < 1:
            raise ValueError(f'{record["id"]}: a non-stub reference needs a positive integer year.')
        if not record['authors']:
            raise ValueError(f'{record["id"]}: a non-stub reference needs authors.')
    if kind == 'hamiltonians' and 'instances_file' in record:
        if record['instances_file'] != f'instances/{record["id"]}.yaml':
            raise ValueError(f'{record["id"]}: instances_file must match the model ID.')


def validate_links(value, rule, candidate, field):
    """Resolve scalar, array-item, nested and mapping-key references after staging."""
    if value is None:
        return
    target_kind = rule.get('reference_to') or rule.get('keys_reference_to')
    if target_kind:
        known = {record['id'] for record in candidate[target_kind]}
        targets = value.keys() if 'keys_reference_to' in rule else [value]
        for target in targets:
            if target not in known:
                raise ValueError(f'{field}: unknown {target_kind} id {target!r}.')
    if isinstance(value, list) and 'items' in rule:
        item_rule = rule['items']
        if isinstance(item_rule, dict):
            for index, item in enumerate(value):
                validate_links(item, item_rule, candidate, f'{field}[{index}]')
    if isinstance(value, dict):
        for key, item in value.items():
            nested = rule.get('properties', {}).get(key, rule.get('values', {}))
            validate_links(item, nested, candidate, f'{field}.{key}')


def report_sections(report):
    """Validate the report header and return its add/update sections in that order."""
    if not isinstance(report, dict):
        raise ValueError('The report must be a YAML mapping.')
    unknown = set(report) - {'submission_version', 'id', 'description', 'add', 'update'}
    if unknown:
        raise ValueError(f'Unsupported report fields: {sorted(unknown)}.')
    if not {'add', 'update'}.intersection(report):
        raise ValueError('The report needs at least one add or update section.')
    envelope = {key: value for key, value in report.items() if key not in {'add', 'update'}}
    sections = {}
    for operation in ('add', 'update'):
        if operation in report:
            single_operation_report = {**envelope, operation: report[operation]}
            sections[operation] = validate_report(single_operation_report, operation)
    return sections


def stage_change(entry, operation, kind, candidate, schema):
    """Change the in-memory candidate and return an independent before/after record."""
    identifier = entry['id']
    if operation == 'add':
        if any(record['id'] == identifier for record in candidate[kind]):
            raise ValueError(f'{kind} {identifier}: already exists; use update instead.')
        validate_addition(entry, kind, schema)
        after = deepcopy(entry)
        candidate[kind].append(after)
        return {
            'operation': 'add',
            'kind': kind,
            'id': identifier,
            'before': None,
            'after': deepcopy(after),
        }

    before = find_record(candidate[kind], identifier, kind)
    changed_fields = {field: value for field, value in entry.items() if field != 'id'}
    after = update_record(before, changed_fields, schema, kind)
    candidate[kind][candidate[kind].index(before)] = after
    return {
        'kind': kind,
        'id': identifier,
        'before': deepcopy(before),
        'after': deepcopy(after),
    }


def prepare_changes(report, catalogue, schema):
    """Prepare all changes without writing files or modifying the supplied catalogue.

    First stage every addition and update, then check links against the complete
    candidate. This lets records reference additions anywhere in the report.
    Additions have before=None and operation='add'; updates keep their old shape.
    """
    sections = report_sections(report)
    candidate = deepcopy(catalogue)
    prepared = []
    targets = set()
    for operation, grouped in sections.items():
        for kind, entries in grouped.items():
            for entry in entries:
                identifier = entry['id']
                target = kind, identifier
                if target in targets:
                    raise ValueError(f'{kind} {identifier}: cannot both add and update the same record.')
                targets.add(target)
                prepared.append(stage_change(entry, operation, kind, candidate, schema))

    # Existing update rules include parent-cycle checks. An empty before record
    # lets new problems use the same checks without pretending they already exist.
    changes_for_validation = [
        {**change, 'before': change['before'] or {}}
        for change in prepared
    ]
    validate_related_updates(changes_for_validation, candidate, schema)
    for change in prepared:
        if change.get('operation') != 'add':
            continue
        record = change['after']
        kind = change['kind']
        rules, _ = addition_rules(schema, kind)
        for field, value in record.items():
            validate_links(value, rules[field], candidate, f'{kind} {record["id"]}.{field}')
        if kind == 'results':
            problem = find_record(candidate['problems'], record['problem'], 'problems')
            _validate_problem_contract(problem, [record], schema)

    # Catch filename/HTML-anchor conflicts that would prevent a later build.
    # Imported here because the builder uses the report/locking entry points.
    if 'add' in sections:
        from .build import build_context
        build_context(candidate, schema)
    return prepared
