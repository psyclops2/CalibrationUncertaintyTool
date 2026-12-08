"""Refresh calibration inputs and certificate information from external files."""
import copy
import csv
import io
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace

from .certificate import FIELDS, certificate_json_sources, default_certificate
from .project_io import validate_project
from .value_references import evaluate_half_widths
from .number_formatter import normalize_zero_decimal
from .variable_utils import evaluate_type_a_value


# Each pair lists the keys preferred for a Japanese and an English certificate.
_CERTIFICATE_FIELD_KEYS = {
    'product_name': (('製品名（和）', '製品名（和', '製品名(和)'), ('製品名（英）', '製品名(英)')),
    'manufacturer': (('製造者',), ()),
    'model': (('形名',), ()),
    'serial_number': (('製造番号',), ()),
    'asset_number': (('現品管理番号',), ()),
    'calibration_date': (('作業日',), ()),
    'customer_name': (('客先名',), ('客先名(英)', '客先名（英）')),
    'customer_address': (('客先住所',), ('客先住所(英)', '客先住所（英）')),
}


def detect_external_format(path):
    """CSV and JSON arrays are tables; a JSON object is certificate metadata."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        return 'csv'
    try:
        with path.open(encoding='utf-8-sig', errors='replace') as stream:
            while chunk := stream.read(4096):
                content = chunk.lstrip()
                if content:
                    return 'json_certificate' if content.startswith('{') else 'json_table'
    except OSError:
        pass  # Report the file error when the registered source is reloaded.
    return 'json_table'


def load_certificate_info(source, language, base_dir):
    path = Path(base_dir or '.') / source['path']
    with path.open(encoding=source.get('encoding') or 'utf-8-sig') as stream:
        data = json.load(stream, parse_float=Decimal)
    if not isinstance(data, dict):
        raise ValueError(f'{path}: expected a JSON object for certificate information')

    info = {}
    recognized = False
    for field in FIELDS:
        japanese, english = _CERTIFICATE_FIELD_KEYS.get(field, ((), ()))
        aliases = english + japanese if language == 'en' else japanese + english
        for key in (field, *aliases):
            if key not in data:
                continue
            recognized = True
            raw = data[key]
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                continue
            if not isinstance(raw, str):
                if type(raw) not in (int, Decimal) or not Decimal(raw).is_finite():
                    raise ValueError(f'{path}: {key}: expected text or a finite number')
            info[field] = str(raw).strip()
            break
    if not recognized:
        raise ValueError(f'{path}: no recognized certificate fields')
    return info


def load_external_table(source_spec, *, base_dir=None) -> list[dict[str, str]]:
    path = Path(base_dir or '.') / source_spec['path']
    encoding = source_spec.get('encoding')
    if source_spec['format'] == 'csv':
        raw = path.read_bytes()
        for candidate in (encoding,) if encoding else ('utf-8-sig', 'utf-8', 'cp932'):
            try:
                content = raw.decode(candidate)
                break
            except UnicodeDecodeError:
                if encoding or candidate == 'cp932':
                    raise
        reader = csv.DictReader(io.StringIO(content, newline=''))
        reader.fieldnames = [key.lstrip('\ufeff').strip() for key in reader.fieldnames or []]
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f'{path}: duplicate CSV columns')
        rows = list(reader)
    elif source_spec['format'] == 'json_table':
        rows = json.loads(path.read_text(encoding=encoding or 'utf-8-sig'), parse_float=Decimal)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f'{path}: expected a JSON list of row objects')
    else:
        raise ValueError(f'{path}: unknown external table format')

    def cell(value):
        if isinstance(value, (dict, list)):
            raise ValueError(f'{path}: table cells must be scalar')
        return '' if value is None else str(value).strip()

    result = []
    for row in rows:
        if None in row and any(cell(value) for value in row[None]):
            raise ValueError(f'{path}: row contains more cells than the header')
        cleaned = {key.strip(): cell(value) for key, value in row.items() if key is not None}
        if any(cleaned.values()):
            result.append(cleaned)
    return result


def _decimal(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def compare_table_values(left, op, right):
    left, right = left.strip(), right.strip()
    x, y = _decimal(left), _decimal(right)
    if op in ('==', '!='):
        equal = x == y if x is not None and y is not None else left == right
        return equal if op == '==' else not equal
    if x is None or y is None:
        return False
    return {'>': x > y, '>=': x >= y, '<': x < y, '<=': x <= y}[op]


def matches_point(attributes, match):
    return all(key in attributes and compare_table_values(attributes[key], '==', value)
               for key, value in match.items())


def _bound_rows(rows, binding, attributes):
    column = binding['compare_column']
    target = attributes[binding['point_attr']]
    number = _decimal(target)
    if number is None:
        raise ValueError(f'Invalid bound target {target!r}')
    direction = binding['direction']
    upper = number > 0 if direction == 'by_sign' else direction == 'upper'
    op = '>' if upper else '<'
    strict = [row for row in rows if compare_table_values(row[column], op, target)]
    return strict or [row for row in rows if compare_table_values(row[column], op + '=', target)]


def _number(row, column):
    number = _decimal(row[column])
    if number is None:
        raise ValueError(f'{column}: expected a finite number, got {row[column]!r}')
    return number


def _filtered_rows(binding, rows, attributes, *, allow_missing_columns=False):
    for rule in binding.get('filters', []):
        target = attributes[rule['point_attr']] if 'point_attr' in rule else rule['value']
        column = rule['column']
        rows = [row for row in rows if
                (allow_missing_columns and not row.get(column)) or
                compare_table_values(row[column], rule['op'], target)]
    return rows


def _resolve(binding, table, point, attributes, info, original):
    mode = binding['mode']
    id_column = binding.get('point_id_column')
    labelled = [row for row in table if row.get(id_column) == point] if id_column else []
    if labelled:
        rows = _filtered_rows(binding, labelled, attributes, allow_missing_columns=True)
        if len(rows) != len(labelled):
            raise ValueError(f'{id_column}: conflicting row conditions for {point}')
    else:
        fallback = [row for row in table if not row.get(id_column)] if id_column else table
        rows = _filtered_rows(binding, fallback, attributes)
    if mode == 'bound_min':
        rows = _bound_rows(rows, binding, attributes)
    if not rows:
        raise ValueError('no matching rows')

    if mode in ('ols_intercept', 'ols_slope'):
        xs = [_number(row, binding['x_column']) for row in rows]
        ys = [_number(row, binding['y_column']) for row in rows]
        x_mean, y_mean = sum(xs) / len(xs), sum(ys) / len(ys)
        denominator = sum((x - x_mean) ** 2 for x in xs)
        if not denominator:
            raise ValueError('linear fit requires distinct x values')
        slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denominator
        return dict(original, central_value=str(slope if mode == 'ols_slope' else y_mean - slope * x_mean))

    columns = [binding['value_column']] if 'value_column' in binding else []
    columns.extend(binding.get('value_columns', []))
    column = next((col for col in columns if any(col in row for row in rows)), None)
    if column is None:
        raise ValueError(f'none of the value columns exist: {", ".join(columns)}')
    rows = [row for row in rows if row.get(column, '')]
    if not rows:
        raise ValueError(f'{column}: no numeric values')
    values = [_number(row, column) for row in rows]

    value = dict(original)
    if mode == 'series':
        value.pop('input_source', None)
        value.pop('direct_input', None)
        value.update(evaluation_mode='sample', measurements=','.join(str(number) for number in values))
        return evaluate_type_a_value(value)
    if mode == 'mean':
        return dict(value, central_value=str(sum(values) / len(values)))
    if mode == 'single' and len(values) != 1:
        raise ValueError(f'expected one value, found {len(values)}')
    selected = min(range(len(values)), key=values.__getitem__) if mode == 'bound_min' else 0
    number = values[selected]
    field = binding.get('target_field', 'central_value')
    value[field] = str(number)
    if 'df_column' in binding:
        df = Decimal(rows[selected][binding['df_column']])
        if df.is_nan() or df <= 0:
            raise ValueError('degrees of freedom must be positive')
        value['degrees_of_freedom'] = 'inf' if df.is_infinite() else str(df)
    if field == 'half_width':
        divisor = _decimal(value.get('divisor') or info.get('divisor'))
        if divisor is None or divisor <= 0 or number < 0:
            raise ValueError('half-width requires a nonnegative value and a positive divisor')
        std_u = normalize_zero_decimal(number / divisor)
        value.update(divisor=str(divisor), standard_uncertainty=str(std_u))
    elif info.get('type', 'A') == 'A':
        value.pop('input_source', None)
        value.pop('direct_input', None)
        value['evaluation_mode'] = 'summary'
        value = evaluate_type_a_value(value)
    return value


def _clear_bound_value(binding, info, original):
    field = binding.get('target_field', 'central_value')
    fields = {field}
    if 'df_column' in binding:
        fields.add('degrees_of_freedom')
    if field == 'half_width':
        fields.add('standard_uncertainty')
    elif info.get('type', 'A') == 'A':
        fields.update(('central_value', 'measurements', 'standard_uncertainty', 'degrees_of_freedom',
                       'evaluation_mode', 'input_source', 'direct_input'))
    return {key: value for key, value in original.items() if key not in fields}


def _prune(project, active):
    refs = project['value_references']
    points = [refs['points'][index] for index in active]
    point_ids = set(points)
    if not active:
        raise ValueError('No calibration points matched all external bindings')
    project['value_names'] = [project['value_names'][index] for index in active]
    project['value_count'] = len(active)
    current = project.get('current_value_index', 0)
    project['current_value_index'] = active.index(current) if current in active else 0
    for info in project['variable_values'].values():
        values = info.get('values', [])
        info['values'] = [values[index] if index < len(values) else {} for index in active]
    refs['points'] = points
    for entry in (*refs['values'].values(), *refs['rules'].values()):
        if 'overrides' in entry:
            entry['overrides'] = {key: value for key, value in entry['overrides'].items() if key in point_ids}
    if 'point_attributes' in project:
        project['point_attributes'] = {key: value for key, value in project['point_attributes'].items()
                                       if key in point_ids}
    if project.get('certificate'):
        sections = project['certificate']['sections']
        for section in sections:
            section['rows'] = [row for row in section['rows'] if row['point_id'] in point_ids]
        project['certificate']['sections'] = [section for section in sections
                                               if any(row['included'] for row in section['rows'])]


def select_calibration_points(project, indices):
    selected = copy.deepcopy(project)
    _prune(selected, indices)
    return selected


def apply_external_bindings(project, *, base_dir=None, source_overrides=None,
                            prune_missing_points=False, refresh_certificate=True) -> tuple[dict, dict]:
    """Return a refreshed project and diagnostics keyed by original point ID.

    By default a skipped point keeps its previous inputs. Clear-value bindings
    clear unavailable inputs and allow the other inputs to refresh. Pruning
    requires at least one complete point. Set refresh_certificate=False to refresh
    the model inputs without reading certificate JSON.
    """
    validate_project(project)
    updated = copy.deepcopy(project)
    sources = updated.get('external_sources', {})
    if source_overrides is not None and not isinstance(source_overrides, dict):
        raise ValueError('source_overrides: expected an object')
    for source_id, path in (source_overrides or {}).items():
        if source_id not in sources or not isinstance(path, str) or not path.strip():
            raise ValueError(f'Invalid override for external source {source_id!r}')
        sources[source_id]['path'] = path
    certificate_fields = {}
    if refresh_certificate:
        for source in certificate_json_sources(updated.get('certificate', {}), sources).values():
            certificate = updated.get('certificate') or default_certificate()
            fields = load_certificate_info(source, certificate['language'], base_dir)
            certificate['info'].update(fields)
            certificate_fields.update(fields)
            updated['certificate'] = certificate

    bindings = updated.get('external_bindings', {})
    tables = {key: load_external_table(sources[key], base_dir=base_dir)
              for key in dict.fromkeys(binding['source_id'] for binding in bindings.values())}
    refs = updated.get('value_references')
    names = updated.get('value_names', [])
    points = refs['points'] if refs else names
    variables = updated.get('variable_values', {})
    statuses, active = {}, []
    for index, point in enumerate(points):
        attributes = updated.get('point_attributes', {}).get(point, {})
        status = statuses[point] = dict(status='active', warnings=[], errors=[])
        resolved = {}
        keep_previous = False
        for name, binding in bindings.items():
            if not matches_point(attributes, binding.get('point_match', {})):
                continue
            info = variables[name]
            values = info.get('values', [])
            original = values[index] if index < len(values) else {}
            try:
                resolved[name] = _resolve(binding, tables[binding['source_id']], point, attributes, info, original)
            except (KeyError, ValueError, ArithmeticError) as error:
                message = f'{names[index]} / {name}: {error}'
                if binding.get('on_missing') == 'error':
                    raise ValueError(message) from error
                if binding.get('on_missing') == 'clear_value':
                    resolved[name] = _clear_bound_value(binding, info, original)
                else:
                    keep_previous = True
                status['warnings'].append(message)
        if status['warnings']:
            status['status'] = 'missing_data'
            if keep_previous:
                continue
        else:
            active.append(index)
        for name, value in resolved.items():
            values = variables[name].setdefault('values', [])
            values.extend({} for _ in range(index + 1 - len(values)))
            values[index] = value

    skipped = len(points) - len(active)
    if prune_missing_points and skipped:
        _prune(updated, active)
    if refs and refs['rules']:
        context = SimpleNamespace(**updated)
        for (name, index), result in evaluate_half_widths(refs, variables, context).items():
            status = statuses[refs['points'][index]]
            if status['status'] != 'active':
                continue
            if result['error']:
                status['errors'].append(f'{name}: {result["error"]}')
            else:
                variables[name]['values'][index].update(half_width=str(result['value']),
                                                        standard_uncertainty=str(result['uncertainty']))
    report = dict(points=statuses, updated_points=len(active), skipped_points=skipped)
    if certificate_fields:
        report['certificate_fields'] = list(certificate_fields)
    return updated, report
