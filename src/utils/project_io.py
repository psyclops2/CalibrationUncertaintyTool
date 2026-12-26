"""Project validation and atomic JSON / ZIP persistence."""
import base64
import copy
import errno
import hashlib
import json
import os
import shutil
import tempfile
import time
import math
import re
import zipfile
from pathlib import Path
from decimal import Decimal


MAX_PROJECT_BYTES = 256 * 1024 * 1024
_IMAGE_TYPES = {'image/png': 'png', 'image/jpeg': 'jpg'}
_FSYNC_IGNORABLE_ERRNOS = {
    errno.EINVAL,
    errno.EBADF,
    errno.EACCES,
    errno.EPERM,
    getattr(errno, 'ENOTSUP', -1),
    getattr(errno, 'EOPNOTSUPP', -1),
}
_FSYNC_IGNORABLE_WINERRORS = {1, 5, 50, 87}
_REPLACE_RETRY_WINERRORS = {5, 32, 33}


def _safe_fsync(stream):
    """Best-effort fsync that tolerates network filesystems without fsync support."""
    try:
        os.fsync(stream.fileno())
    except OSError as error:
        if error.errno in _FSYNC_IGNORABLE_ERRNOS or getattr(error, 'winerror', None) in _FSYNC_IGNORABLE_WINERRORS:
            return
        raise


def _is_retryable_replace_error(error):
    return isinstance(error, PermissionError) or getattr(error, 'winerror', None) in _REPLACE_RETRY_WINERRORS


def _replace_with_fallback(temporary, target_path):
    """Atomically replace target_path, retrying transient SMB locks and falling back if needed."""
    delays = (0.05, 0.1, 0.2, 0.4)
    last_error = None
    for attempt in range(len(delays) + 1):
        try:
            os.replace(temporary, target_path)
            return
        except OSError as error:
            if not _is_retryable_replace_error(error):
                raise
            last_error = error
            if attempt < len(delays):
                time.sleep(delays[attempt])
    try:
        shutil.copyfile(temporary, target_path)
    except OSError:
        raise last_error


def _safe_unlink(path):
    if not path:
        return
    try:
        if os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass


def validate_assets(assets):
    """Images are addressed by SHA-256; no external paths are followed."""
    if not isinstance(assets, dict):
        raise ValueError('image_assets: expected an object')
    decoded = {}
    total = 0
    for ident, asset in assets.items():
        if not isinstance(ident, str) or not re.fullmatch(r'[0-9a-f]{64}', ident):
            raise ValueError('Invalid image ID')
        if not isinstance(asset, dict) or asset.get('media_type') not in _IMAGE_TYPES:
            raise ValueError('Unsupported image media type')
        if not isinstance(asset.get('data'), str) or len(asset['data']) > (MAX_PROJECT_BYTES + 2) // 3 * 4:
            raise ValueError('Invalid or oversized image data')
        try:
            raw = base64.b64decode(asset['data'], validate=True)
        except (KeyError, ValueError, TypeError) as error:
            raise ValueError('Invalid image data') from error
        total += len(raw)
        if total > MAX_PROJECT_BYTES:
            raise ValueError('Project images exceed size limit')
        is_png = raw.startswith(b'\x89PNG\r\n\x1a\n')
        is_jpeg = raw.startswith(b'\xff\xd8\xff')
        if not (is_png if asset['media_type'] == 'image/png' else is_jpeg):
            raise ValueError('Image signature does not match media type')
        if hashlib.sha256(raw).hexdigest() != ident:
            raise ValueError('Image checksum mismatch')
        decoded[ident] = raw
    return decoded


def read_project(path):
    """Read legacy JSON or a versioned ZIP without extracting files to disk."""
    if not zipfile.is_zipfile(path):
        if Path(path).stat().st_size > MAX_PROJECT_BYTES:
            raise ValueError('Project exceeds size limit')
        with open(path, encoding='utf-8-sig') as stream:
            data = json.load(stream)
    else:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(names) != len(set(names)):
                raise ValueError('Duplicate ZIP entries')
            if sum(entry.file_size for entry in entries) > MAX_PROJECT_BYTES:
                raise ValueError('Project exceeds size limit')
            manifest = json.loads(archive.read('manifest.json'))
            if manifest.get('format') != 'CalibrationUncertaintyTool' or manifest.get('version') != 1:
                raise ValueError('Unsupported project archive version')
            data = json.loads(archive.read('project.json'))
            if not isinstance(data, dict):
                raise ValueError('Project must be an object')
            assets = data.get('image_assets', {})
            if not isinstance(assets, dict):
                raise ValueError('image_assets: expected an object')
            expected = {'manifest.json', 'project.json'}
            for ident, asset in assets.items():
                if not re.fullmatch(r'[0-9a-f]{64}', ident) or not isinstance(asset, dict):
                    raise ValueError('Invalid image reference')
                extension = _IMAGE_TYPES.get(asset.get('media_type'))
                if extension is None or set(asset) != {'media_type'}:
                    raise ValueError('Invalid archived image metadata')
                name = f'images/{ident}.{extension}'
                expected.add(name)
                asset['data'] = base64.b64encode(archive.read(name)).decode('ascii')
            if set(names) != expected:
                raise ValueError('Unexpected project archive entries')
    validate_project(data)
    return data


def write_project(path, data):
    """Persist JSON or ZIP atomically; standalone JSON embeds any images."""
    validate_project(data)
    if data.get('certificate'):
        from .certificate import normalize_certificate
        data = copy.deepcopy(data)
        data['certificate'] = normalize_certificate(data['certificate'])
    if Path(path).suffix.lower() == '.json':
        encoded = json.dumps(data, indent=4, ensure_ascii=False, allow_nan=False,
            default=lambda v: str(v) if isinstance(v, Decimal) else _unsupported(v))
        if len(encoded.encode('utf-8')) > MAX_PROJECT_BYTES:
            raise ValueError('Project exceeds size limit')
        atomic_write_json(path, data)
        return
    payload = copy.deepcopy(data)
    images = validate_assets(payload.get('image_assets', {}))
    for asset in payload.get('image_assets', {}).values():
        asset.pop('data')
    manifest_bytes = json.dumps({
        'format': 'CalibrationUncertaintyTool', 'version': 1}).encode('utf-8')
    project_bytes = json.dumps(
        payload, ensure_ascii=False, indent=2, allow_nan=False,
        default=lambda v: str(v) if isinstance(v, Decimal) else _unsupported(v),
    ).encode('utf-8')
    if len(manifest_bytes) + len(project_bytes) + sum(len(raw) for raw in images.values()) > MAX_PROJECT_BYTES:
        raise ValueError('Project exceeds size limit')
    target_path = Path(os.path.abspath(os.fspath(path)))
    directory = target_path.parent
    temporary = None
    use_copy_fallback = False
    try:
        try:
            stream = tempfile.NamedTemporaryFile(
                dir=directory, prefix='project-', suffix='.tmp', delete=False,
            )
        except PermissionError:
            stream = tempfile.NamedTemporaryFile(
                prefix='project-', suffix='.tmp', delete=False,
            )
            use_copy_fallback = True
        with stream:
            temporary = stream.name
            with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('manifest.json', manifest_bytes)
                archive.writestr('project.json', project_bytes)
                for ident, raw in images.items():
                    extension = _IMAGE_TYPES[payload['image_assets'][ident]['media_type']]
                    archive.writestr(f'images/{ident}.{extension}', raw)
            stream.flush()
            _safe_fsync(stream)
        if use_copy_fallback:
            shutil.copyfile(temporary, target_path)
        else:
            _replace_with_fallback(temporary, target_path)
    finally:
        _safe_unlink(temporary)


def _archive_entries(path):
    with zipfile.ZipFile(path) as archive:
        return archive.infolist()


def atomic_write_json(path, data):
    text = json.dumps(data, indent=4, ensure_ascii=False,
                      default=lambda value: str(value) if isinstance(value, Decimal) else _unsupported(value),
                      allow_nan=False)
    target_path = os.path.abspath(os.fspath(path))
    directory = os.path.dirname(target_path)
    temporary = None
    use_copy_fallback = False
    try:
        try:
            stream = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory,
                prefix="project-", suffix=".tmp", delete=False,
            )
        except PermissionError:
            stream = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8",
                prefix="project-", suffix=".tmp", delete=False,
            )
            use_copy_fallback = True
        with stream:
            temporary = stream.name
            stream.write(text)
            stream.flush()
            _safe_fsync(stream)
        if use_copy_fallback:
            shutil.copyfile(temporary, target_path)
        else:
            _replace_with_fallback(temporary, target_path)
    finally:
        _safe_unlink(temporary)


def _unsupported(value):
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def validate_project(data):
    if not isinstance(data, dict):
        raise ValueError("Project must be a JSON object")
    validate_assets(data.get('image_assets', {}))
    if 'certificate' in data and data['certificate'] != {}:
        from .certificate import validate_certificate
        validate_certificate(data['certificate'])
    if data.get('model_notation', 'legacy') not in ('legacy', 'workbench'):
        raise ValueError('Unknown model notation')
    if data.get('kind')=='monte_carlo_trial':
        raise ValueError('これはモデルではなくMCの試行記録です。モデルのスナップショットはproject項目に保存されています。')
    for key in ("variables", "result_variables", "value_names"):
        if key in data and (not isinstance(data[key], list) or
                            any(not isinstance(v, str) or not v.strip() for v in data[key])):
            raise ValueError(f"{key}: expected a list of nonempty names")
        if key in data and len(data[key]) != len(set(data[key])):
            raise ValueError(f"{key}: duplicate names")
    if 'model_functions' in data:
        from .model_functions import compile_model_functions
        functions = compile_model_functions(data['model_functions'])
        if set(functions).intersection(data.get('variables', [])):
            raise ValueError('量名と関数名には異なる名前を指定してください。')
    for key in ("document_info", "variable_values", "correlation_coefficients", "regressions"):
        if key in data and not isinstance(data[key], dict):
            raise ValueError(f"{key}: expected an object")
    for key in ("value_count", "current_value_index"):
        if key in data and (type(data[key]) is not int or data[key] < (1 if key == "value_count" else 0)):
            raise ValueError(f"{key}: invalid index/count")
    if "value_names" in data and not data["value_names"]:
        raise ValueError("value_names: at least one point is required")
    if not isinstance(data.get("last_equation", ""), str):
        raise ValueError("last_equation: expected text")
    for name, info in data.get("variable_values", {}).items():
        if not isinstance(info, dict):
            raise ValueError(f"variable_values.{name}: expected an object")
        if info.get("type", "A") not in ("A", "B", "fixed", "result"):
            raise ValueError(f"variable_values.{name}.type: unknown type")
        if 'coverage' in info:
            from .coverage import validate_coverage
            if info.get('type') != 'result': raise ValueError(f'{name}: coverage policy requires an output')
            validate_coverage(info['coverage'])
        values = info.get("values", [])
        if not isinstance(values, list) or any(not isinstance(v, dict) for v in values):
            raise ValueError(f"variable_values.{name}.values: expected objects")
        for value in values:
            if 'coverage' in value:
                from .coverage import validate_coverage
                raise ValueError(f'{name}: coverage belongs to the output, not a calibration point')
            if 'evaluation_mode' in value:
                from .variable_utils import TYPE_A_MODES
                if value['evaluation_mode'] not in TYPE_A_MODES:
                    raise ValueError(f'{name}: unknown Type A evaluation mode')
            if 'input_source' in value:
                if info.get('type')!='A':
                    raise ValueError(f'{name}: linked statistical estimates require Type A')
                source = value['input_source']
                if not isinstance(source, dict) or source.get('kind') not in ('regression', 'table'):
                    raise ValueError(f'{name}: invalid input source')
                fields = ('model_id', 'x_expression') if source['kind']=='regression' else ('table_id','column')
                if any(not isinstance(source.get(field),str) or not source[field].strip() for field in fields):
                    raise ValueError(f'{name}: incomplete input source')
            if 'direct_input' in value and not isinstance(value['direct_input'],dict):
                raise ValueError(f'{name}: invalid saved direct input')
        for field in ("unit", "definition", "distribution"):
            if field in info and not isinstance(info[field], str):
                raise ValueError(f"variable_values.{name}.{field}: expected text")
    for name, model in data.get("regressions", {}).items():
        if not isinstance(model, dict):
            raise ValueError(f"regressions.{name}: expected an object")
        if 'id' in model and (not isinstance(model['id'],str) or not model['id']):
            raise ValueError(f'regressions.{name}: invalid ID')

    for key, value in data.get("document_info", {}).items():
        if not isinstance(value, str):
            raise ValueError(f"document_info.{key}: expected text")
    coefficients = data.get("correlation_coefficients", {})
    for name, row in coefficients.items():
        if not isinstance(row, dict):
            raise ValueError(f"correlation_coefficients.{name}: expected an object")
        for other, value in row.items():
            try:
                number = float(value)
            except (ValueError, TypeError):
                raise ValueError(f"correlation_coefficients.{name}.{other}: invalid coefficient")
            if not math.isfinite(number) or abs(number) > 1:
                raise ValueError(f"correlation_coefficients.{name}.{other}: coefficient out of range")
    declared = set(data.get("variables", [])) | set(data.get("result_variables", []))
    if any(name not in declared for name in data.get("variable_values", {})):
        raise ValueError("variable_values: undeclared variable")

    if "value_references" in data:
        from .value_references import validate_references
        validate_references(data["value_references"], len(data.get("value_names", [""])))
    validate_external_data(data)
    tables = data.get('measurement_tables', {})
    if not isinstance(tables,dict) or any(not isinstance(table,dict) or not isinstance(table.get('columns'),list)
            or not isinstance(table.get('rows'),list) for table in tables.values()):
        raise ValueError('measurement_tables: expected named tables with columns and rows')
    for ident,table in tables.items():
        if not isinstance(ident,str) or not isinstance(table.get('name',''),str):
            raise ValueError('measurement_tables: invalid ID or name')
        for column in table['columns']:
            if not isinstance(column,dict) or not isinstance(column.get('id'),str) or any(
                    not isinstance(column.get(field,''),str) for field in ('unit','expression')):
                raise ValueError('measurement_tables: invalid column definition')
        if any(not isinstance(row,dict) or type(row.get('excluded',False)) is not bool for row in table['rows']):
            raise ValueError('measurement_tables: invalid observation row or exclusion flag')


def validate_external_data(data):
    sources = data.get('external_sources', {})
    attributes = data.get('point_attributes', {})
    bindings = data.get('external_bindings', {})
    for key, section in (('external_sources', sources), ('point_attributes', attributes),
                         ('external_bindings', bindings)):
        if not isinstance(section, dict):
            raise ValueError(f'{key}: expected an object')

    def text(value):
        return isinstance(value, str) and bool(value.strip())

    for key, source in sources.items():
        if (not text(key) or not isinstance(source, dict)
                or not all(text(source.get(field)) for field in ('name', 'path'))
                or source.get('format') not in ('csv', 'json_table', 'json_certificate')
                or ('encoding' in source and not text(source['encoding']))
                or ('image_dir' in source and (source['format'] != 'json_certificate'
                                               or not text(source['image_dir'])))):
            raise ValueError(f'external_sources.{key}: invalid source')
    certificate_source = data.get('certificate', {}).get('source_id')
    if certificate_source and sources.get(certificate_source, {}).get('format') != 'json_certificate':
        raise ValueError('certificate.source_id: expected a registered certificate JSON source')
    points = (data.get('value_references') or {}).get('points', [])
    for point, fields in attributes.items():
        if point not in points or not isinstance(fields, dict) or any(
                not text(key) or not isinstance(value, str) for key, value in fields.items()):
            raise ValueError(f'point_attributes.{point}: expected a known point and string attributes')
    if bindings and not points:
        raise ValueError('external_bindings: calibration point reference IDs are required')
    variables = data.get('variable_values', {})
    for name, binding in bindings.items():
        label = f'external_bindings.{name}'
        if (name not in variables or name in data.get('result_variables', [])
                or variables[name].get('type') == 'result' or not isinstance(binding, dict)):
            raise ValueError(f'{label}: expected an input variable binding')
        source = binding.get('source_id')
        if not text(source) or source not in sources:
            raise ValueError(f'{label}: unknown source')
        if sources[source]['format'] == 'json_certificate':
            raise ValueError(f'{label}: certificate JSON cannot be assigned to an input variable')
        mode = binding.get('mode')
        if mode not in ('series', 'mean', 'single', 'bound_min', 'ols_intercept', 'ols_slope'):
            raise ValueError(f'{label}: unknown mode')
        target = binding.get('target_field', 'measurements' if mode == 'series' else 'central_value')
        allowed = ('half_width', 'central_value') if mode in ('single', 'bound_min') else (
            ('measurements',) if mode == 'series' else ('central_value',))
        if target not in allowed or (target == 'measurements' and variables[name].get('type', 'A') != 'A'
                                     or target == 'half_width' and variables[name].get('type') != 'B'):
            raise ValueError(f'{label}: incompatible target field')
        if mode in ('mean', 'ols_intercept', 'ols_slope') and variables[name].get('type') != 'fixed':
            raise ValueError(f'{label}: {mode} requires a fixed input')
        if binding.get('on_missing', 'skip_point') not in ('skip_point', 'clear_value', 'error'):
            raise ValueError(f'{label}: unknown on_missing policy')
        point_match = binding.get('point_match', {})
        if not isinstance(point_match, dict) or any(not text(key) or not isinstance(value, str)
                                                     for key, value in point_match.items()):
            raise ValueError(f'{label}: invalid point_match')
        aliases = binding.get('value_columns', [])
        if not isinstance(aliases, list) or any(not text(column) for column in aliases):
            raise ValueError(f'{label}: invalid value_columns')
        if 'value_column' in binding and not text(binding['value_column']):
            raise ValueError(f'{label}: invalid value_column')
        if 'point_id_column' in binding and not text(binding['point_id_column']):
            raise ValueError(f'{label}: invalid point_id_column')
        if mode in ('ols_intercept', 'ols_slope'):
            fields = ('x_column', 'y_column')
        else:
            fields = ('compare_column', 'point_attr') if mode == 'bound_min' else ()
            if not binding.get('value_column') and not aliases:
                raise ValueError(f'{label}: expected a value column')
        if any(not text(binding.get(field)) for field in fields):
            raise ValueError(f'{label}: missing or invalid {", ".join(fields)}')
        if mode == 'bound_min' and binding.get('direction') not in ('upper', 'lower', 'by_sign'):
            raise ValueError(f'{label}: invalid bound direction')
        if 'df_column' in binding and (mode not in ('single', 'bound_min') or not text(binding['df_column'])):
            raise ValueError(f'{label}: invalid df_column')
        filters = binding.get('filters', [])
        if not isinstance(filters, list):
            raise ValueError(f'{label}: filters must be a list')
        for rule in filters:
            if (not isinstance(rule, dict) or not text(rule.get('column'))
                    or rule.get('op') not in ('==', '!=', '>', '>=', '<', '<=')
                    or ('value' in rule) == ('point_attr' in rule)
                    or ('value' in rule and not isinstance(rule['value'], str))
                    or ('point_attr' in rule and not text(rule['point_attr']))):
                raise ValueError(f'{label}: invalid filter')
