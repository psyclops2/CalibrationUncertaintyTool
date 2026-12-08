"""Certificate schema, explicit result bindings and self-contained HTML rendering."""
import base64
import copy
import html
import re
from decimal import Decimal, ROUND_HALF_UP, ROUND_UP, ROUND_DOWN
from pathlib import Path
from string import Template
from .cmc import (CertificateCMC, CMCError, expanded_uncertainties, reported_coverage_factor,
                  validate_cmc_conditions, validate_cmc_settings)
from .evaluation_snapshot import EvaluationSnapshot, finite_number
from .number_formatter import is_infinite_degrees_of_freedom
from .uncertainty_rounding import get_uncertainty_rounding_settings


FIELDS = {
    'certificate_number': ('証明書番号', 'Certificate number'), 'issue_date': ('発行日', 'Issue date'),
    'calibration_date': ('校正日', 'Calibration date'), 'customer_name': ('依頼者名', 'Customer'),
    'customer_address': ('依頼者住所', 'Customer address'), 'location': ('校正実施場所', 'Calibration location'),
    'product_name': ('品名', 'Instrument'), 'manufacturer': ('製造者', 'Manufacturer'),
    'model': ('型式', 'Model'), 'serial_number': ('製造番号', 'Serial number'), 'asset_number': ('管理番号', 'Asset number'),
    'conditions': ('共通の校正条件', 'Common calibration conditions'), 'issuer_name': ('発行機関名', 'Issuing laboratory'),
    'issuer_address': ('発行機関住所', 'Laboratory address'), 'responsible_person': ('責任者', 'Responsible person'),
    'statement': ('注記', 'Notes'),
    'traceability': ('計量トレーサビリティ', 'Metrological traceability'),
    'receipt_date': ('受領日', 'Date received'),
    'item_condition': ('対象器物の状態', 'Condition of item'),
    'departures': ('方法からの逸脱・追加・除外', 'Departures from method'),
}
METRICS = {'value', 'u', 'U', 'k', 'df', 'coverage'}
_REMOVED_COLUMN_METRICS = {'tc_k_temperature', 'pt100_temperature'}
CERTIFICATE_IMAGE_DIR = Path(__file__).resolve().parents[2] / 'templates' / 'certificate' / 'img'
CERTIFICATE_IMAGE_FILENAMES = {
    'accredited_symbol': 'Accredited symbol.png',
    'company_logo': 'Company logo.png',
    'signature': 'lab manager signature.png',
}


def certificate_image_path(role):
    return CERTIFICATE_IMAGE_DIR / CERTIFICATE_IMAGE_FILENAMES[role]


def certificate_json_sources(config, sources):
    """Older projects used all registered certificate JSON files in source order."""
    source_id = config.get('source_id')
    return {key: source for key, source in sources.items()
            if source['format'] == 'json_certificate' and (source_id is None or source_id == key)}


def certificate_image_directory(project, base_dir=None):
    sources = certificate_json_sources(project.get('certificate', {}), project.get('external_sources', {}))
    if not sources:
        return CERTIFICATE_IMAGE_DIR
    source = sources[next(reversed(sources))]
    base = Path(base_dir or '.')
    if 'image_dir' in source:
        return base / source['image_dir']
    return (base / source['path']).parent / 'img'


def certificate_image_html(directory, role, alt):
    try:
        raw = (directory / CERTIFICATE_IMAGE_FILENAMES[role]).read_bytes()
    except FileNotFoundError:
        return ''
    if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError(f'Invalid certificate PNG: {CERTIFICATE_IMAGE_FILENAMES[role]}')
    encoded = base64.b64encode(raw).decode('ascii')
    width = {'accredited_symbol': 180, 'company_logo': 200, 'signature': 170}[role]
    return f'<img class="{role}" alt="{alt}" width="{width}" src="data:image/png;base64,{encoded}">'


def default_templates():
    root = Path(__file__).resolve().parents[2]
    directory = root / 'templates' / 'certificate'
    templates = {name: (directory / f'{name}.html').read_text(encoding='utf-8-sig')
                 for name in ('document', 'cover', 'section')}
    templates['css'] = (root / 'css' / 'certificate.css').read_text(encoding='utf-8-sig')
    custom = root / 'css' / 'certificate_custom.css'
    if custom.exists():
        templates['css'] += '\n' + custom.read_text(encoding='utf-8-sig')
    return templates


def default_certificate():
    return dict(version=2, language='ja', info={key: '' for key in FIELDS}, sections=[], images={})


def coverage_columns(columns, language='ja'):
    """Keep each calculated coverage factor immediately after its uncertainty."""
    result = []
    for column in columns:
        if column['kind'] == 'result' and column['metric'] == 'k': continue
        result.append(copy.deepcopy(column))
        if column['kind'] == 'result' and column['metric'] == 'U':
            result.append(dict(id=column['id'] + ':k', label='包含係数' if language == 'ja' else 'Coverage factor',
                               kind='result', quantity_id=column['quantity_id'], metric='k', unit='', scale='1'))
    return result


def normalize_certificate(config):
    """Copy the current configuration and build its managed table columns."""
    if not isinstance(config, dict) or config.get('version') != 2:
        raise ValueError('certificate: unsupported version')
    if config.keys() - {'source_id', 'cmc'} != {'version', 'language', 'info', 'sections', 'images'}:
        raise ValueError('certificate: unexpected configuration fields')
    result = {key: copy.deepcopy(config[key]) for key in ('language', 'info', 'sections', 'images')}
    result['version'] = 2
    if 'cmc' in config:
        validate_cmc_settings(config['cmc'])
        result['cmc'] = copy.deepcopy(config['cmc'])
    if 'source_id' in config:
        if not isinstance(config['source_id'], str):
            raise ValueError('certificate.source_id: expected text')
        result['source_id'] = config['source_id']
    if any(key in result['info'] for key in ('coverage_probability', 'coverage_basis')):
        raise ValueError('Coverage conditions belong to the output calculation settings')
    for section in result['sections']:
        columns = [column for column in section['columns'] if column.get('metric') not in _REMOVED_COLUMN_METRICS]
        if len(columns) != len(section['columns']) and section['notes'] == (
                'Temperature is a reference conversion of the electrical value.'):
            section['notes'] = ''
        section['columns'] = coverage_columns(columns, result['language'])
        for column in section['columns']:
            column.pop('decimals', None)
            column.pop('note', None)
        manual = {c['id'] for c in section['columns'] if c['kind'] == 'manual'}
        for row in section['rows']:
            row['cells'] = {key: value for key, value in row['cells'].items() if key in manual}
    return result


def validate_certificate(config):
    config = normalize_certificate(config)
    if config.get('language') not in ('ja', 'en'): raise ValueError('certificate.language')
    for key in ('info', 'images'):
        if not isinstance(config.get(key), dict): raise ValueError('certificate.'+key)
        if any(not isinstance(v, str) for v in config[key].values()): raise ValueError('certificate.'+key+': expected text')
    if not isinstance(config.get('sections'), list): raise ValueError('certificate.sections')
    ids = set()
    for section in config['sections']:
        if not isinstance(section, dict): raise ValueError('certificate.section')
        for key in ('id', 'title', 'method', 'conditions', 'notes'):
            if not isinstance(section.get(key), str): raise ValueError('certificate.section.'+key)
        if section['id'] in ids: raise ValueError('certificate: duplicate section')
        ids.add(section['id'])
        if 'cmc_conditions' in section:
            validate_cmc_conditions(section['cmc_conditions'])
        if not isinstance(section.get('columns'), list) or not isinstance(section.get('rows'), list): raise ValueError('certificate.section table')
        column_ids = set()
        for column in section['columns']:
            if not isinstance(column, dict): raise ValueError('certificate.column')
            for key in ('id', 'label', 'kind', 'quantity_id', 'metric', 'unit', 'scale'):
                if not isinstance(column.get(key), str): raise ValueError('certificate.column.'+key)
            if column['id'] in column_ids: raise ValueError('certificate: duplicate column')
            column_ids.add(column['id'])
            if column['kind'] not in ('manual', 'point', 'quantity', 'result'): raise ValueError('certificate.column.kind')
            if column['metric'] not in METRICS: raise ValueError('certificate.column.metric')
            if 'cmc_quantity' in column and not isinstance(column['cmc_quantity'], str):
                raise ValueError('certificate.column.cmc_quantity: expected text')
            scale = Decimal(column['scale'])
            if not scale.is_finite() or scale <= 0: raise ValueError('certificate.column.scale: positive finite multiplier required')
        points = set()
        for row in section['rows']:
            if not isinstance(row, dict) or not isinstance(row.get('point_id'), str) or type(row.get('included')) is not bool:
                raise ValueError('certificate.row')
            if row['point_id'] in points: raise ValueError('certificate: duplicate point')
            points.add(row['point_id'])
            if not isinstance(row.get('note'), str) or not isinstance(row.get('cells'), dict) or any(not isinstance(v, str) for v in row['cells'].values()):
                raise ValueError('certificate.row.cells')


def escaped(value):
    return html.escape(str(value), quote=True).replace('\n', '<br>')


def round_uncertainty(value):
    """Certificate U uses at most two significant digits, independent of UI precision."""
    if not value: return Decimal(0)
    quantum = Decimal(1).scaleb(value.adjusted() - 1)
    if get_uncertainty_rounding_settings()['rounding_mode'] == 'round_up':
        return value.quantize(quantum, rounding=ROUND_UP)
    down = value.quantize(quantum, rounding=ROUND_DOWN)
    return down + quantum if (value - down) / value >= Decimal('0.05') else down


def certificate_uncertainty(result, scale, cmc):
    _, reported = expanded_uncertainties(result, cmc)
    rounded = round_uncertainty(reported * scale)
    if cmc is not None:
        floor = Decimal(str(cmc)) * scale
        if rounded < floor:
            rounded = floor.quantize(Decimal(1).scaleb(floor.adjusted() - 1), rounding=ROUND_UP)
    return rounded


def format_certificate_number(snapshot, column, name, point, language=None, cmc_override=None):
    """Use identical numeric presentation in the table editor and exported HTML."""
    metric = column['metric']
    result = snapshot.output(name, point) if column['kind'] == 'result' else None
    if result is not None and metric == 'k':
        raw = reported_coverage_factor(result, cmc_override)
        if raw is None:
            raise ValueError(result.get('coverage_error') or 'Not evaluated')
        return format(finite_number(raw, column['label']), '.10g')
    raw = result[metric] if result is not None else snapshot.central(name, point)
    if raw is None:
        raise ValueError((result or {}).get('coverage_error') or 'Not evaluated')
    if result is not None and metric == 'df' and is_infinite_degrees_of_freedom(raw):
        return 'Infinite'
    scale = Decimal(column['scale'])
    value = Decimal(str(finite_number(raw, column['label']))) * scale
    if result is not None and metric == 'u':
        return format(round_uncertainty(value), 'f')
    if result is not None and metric in ('value', 'U'):
        if result['U'] is None:
            from .ui_translation import tr_ui
            message = '拡張不確かさが未評価です。'
            raise ValueError(tr_ui(message) if language is None else message if language == 'ja' else 'Expanded uncertainty not evaluated')
        rounded = certificate_uncertainty(result, scale, cmc_override)
        if metric == 'U':
            return format(rounded, 'f')
        if rounded or cmc_override is not None:
            return format(value.quantize(Decimal(1).scaleb(rounded.as_tuple().exponent), rounding=ROUND_HALF_UP), 'f')
    return format(value, '.12g')


def coverage_text(result, language):
    if result['k'] is None:
        raise ValueError(result['coverage_error'] or 'Coverage factor is not evaluated')
    prefix = '信頼の水準：' if language == 'ja' else 'Level of confidence: '
    probability = result['coverage_probability']
    if probability is None:
        return prefix + ('未設定' if language == 'ja' else 'not specified')
    approximate_method = result['coverage']['method'] in ('ea', 'legacy')
    approximate = ('約' if language == 'ja' else 'approximately ') if approximate_method else ''
    return prefix + approximate + f'{probability*100:g}%'


def substitute(template, values):
    # Templates are markup/styles, not a second computation or scripting system.
    if re.search(r'<\s*(script|iframe|object|embed|base|link)\b|\bon\w+\s*=|javascript\s*:', template, re.I):
        raise ValueError('Certificate templates support HTML/CSS only')
    if re.search(r'(?:src\s*=\s*[\"\']\s*(?:https?:|file:|//))', template, re.I):
        raise ValueError('Certificate images must be embedded')
    try: return Template(template).substitute(values)
    except (KeyError, ValueError) as error: raise ValueError('Certificate template placeholder: '+str(error)) from error


def render_certificate(project, config=None, *, require_identity=True, cmc_overrides=None,
                       snapshot=None, base_dir=None, cmc_audit=None):
    if config is not None:
        project = dict(project, certificate=config)
    config = normalize_certificate(project.get('certificate', {}))
    templates = default_templates()
    validate_certificate(config)
    info = config['info']; language = config['language']; ja = language == 'ja'
    required = ('certificate_number', 'issue_date', 'calibration_date', 'customer_name', 'product_name', 'issuer_name', 'issuer_address', 'customer_address', 'location', 'responsible_person', 'traceability')
    missing = [FIELDS[k][0 if ja else 1] for k in required if not info.get(k, '').strip()]
    if not (info.get('serial_number', '').strip() or info.get('asset_number', '').strip()):
        missing.append('対象器物の識別番号' if ja else 'Item identification number')
    for section in config['sections']:
        if not section['method'].strip():
            missing.append(('校正方法：' if ja else 'Calibration method: ') + section['title'])
    if require_identity:
        if missing: raise ValueError(('未入力：' if ja else 'Missing: ') + ', '.join(missing))
    if not config['sections']: raise ValueError('校正項目を設定してください。' if ja else 'Add a calibration section.')
    refs = project.get('value_references')
    if not refs: raise ValueError('Certificate point bindings are missing')
    point_ids = refs['points']; quantities = {ident: name for name, ident in refs['variables'].items()}
    cmc_policy = CertificateCMC(project, config, base_dir)
    if snapshot is None:
        snapshot = EvaluationSnapshot(project)
    sections = []
    cmc_by_result = {}
    for section in config['sections']:
        if not section['title'].strip() or not section['columns']: raise ValueError('Certificate section needs a title and columns')
        outputs = [c for c in section['columns'] if c['kind'] == 'result' and c['metric'] == 'value']
        if not outputs:
            raise ValueError('報告する出力量を追加してください。' if ja else 'Add an output to report.')
        for column in section['columns']:
            if column['kind'] != 'result' or column['metric'] not in ('value', 'U'): continue
            counterpart = 'U' if column['metric'] == 'value' else 'value'
            if not any(c['kind'] == 'result' and c['quantity_id'] == column['quantity_id'] and c['metric'] == counterpart
                       and Decimal(c['scale']) == Decimal(column['scale']) and c['unit'] == column['unit'] for c in section['columns']):
                raise ValueError('結果値と対応する拡張不確かさを同じ単位で設定してください。' if ja else 'Pair each output with its expanded uncertainty in the same unit.')
        notes = []; coverage = []
        floor_applied = False
        rows = []
        headings = []
        for column in section['columns']:
            if not column['label'].strip(): raise ValueError('Missing column label')
            unit = column['unit']
            if column['kind'] in ('quantity', 'result'):
                name = quantities.get(column['quantity_id'])
                if name not in project['variable_values']: raise ValueError('Missing quantity for column: '+column['label'])
                model_unit = project['variable_values'][name].get('unit', '') if column['metric'] not in ('k', 'df', 'coverage') else ''
                if Decimal(column['scale']) != 1 and not unit: raise ValueError('Set a display unit for scaled column: '+column['label'])
                unit = unit or model_unit
            if column['kind'] == 'result' and column['metric'] == 'k':
                headings.append(escaped(column['label']) + '<br><var class="math-symbol" style="font-style:italic">k</var>')
            else:
                headings.append(escaped(column['label']) + ('<br><small>'+escaped(unit)+'</small>' if unit else ''))
        for row in section['rows']:
            if not row['included']: continue
            if row['point_id'] not in point_ids: raise ValueError('Deleted calibration point in section: '+section['title'])
            point = point_ids.index(row['point_id']); point_name = project['value_names'][point]
            resolved = {}
            for output in outputs:
                name = quantities.get(output['quantity_id'])
                if name is None:
                    continue  # The column validation below reports deleted outputs.
                result = snapshot.output(name, point)
                try:
                    cmc, audit = cmc_policy.resolve(section, output, name, row['point_id'], result,
                                                    final=require_identity)
                    if cmc_policy.enabled and cmc_policy.settings is None and cmc_overrides is not None:
                        cmc = cmc_overrides.get((name, point))
                    if audit is not None:
                        scale = Decimal(output['scale'])
                        display_unit = output['unit'] or result['unit']
                        key = row['point_id'], output['quantity_id']
                        decision = audit['rule_id'], cmc
                        if cmc_by_result.setdefault(key, decision) != decision:
                            raise CMCError('Conflicting CMC decisions for the same point and output')
                        audit.update(section_id=section['id'], point_id=row['point_id'],
                                     quantity_id=output['quantity_id'], display_unit=display_unit,
                                     U_display=format(certificate_uncertainty(result, scale, cmc), 'f'))
                        if cmc_audit is not None:
                            cmc_audit.append(audit)
                        if audit['floor_applied']:
                            floor_applied = True
                            if not cmc_policy.settings.get('floor_note', '').strip():
                                missing.append('CMC review')
                    resolved[name] = cmc
                except CMCError as error:
                    issue = f'{section["title"]} / {point_name} / {name}: {error}'
                    if require_identity:
                        raise CMCError(issue) from error
                    missing.append(issue)
                    notes.append(issue)
                    resolved[name] = error
            cells = []
            for column in section['columns']:
                try:
                    kind = column['kind']; metric = column['metric']; numeric = kind in ('quantity', 'result') and metric != 'coverage'
                    if kind == 'manual':
                        value = row['cells'].get(column['id'], '')
                        if not value.strip(): raise ValueError('Missing entry')
                    elif kind == 'point': value = point_name
                    else:
                        name = quantities[column['quantity_id']]
                        if kind == 'quantity': value = snapshot.central(name, point)
                        else:
                            result = snapshot.output(name, point)
                            if metric == 'coverage': value = coverage_text(result, language)
                            else:
                                value = result[metric]
                                if value is None: raise ValueError(result['coverage_error'] or 'Not evaluated')
                            if metric == 'U':
                                description = coverage_text(result, language)
                                if result['coverage_probability'] is None:
                                    issue = '計算側で信頼の水準を設定してください。' if ja else 'Set the level of confidence in the calculation settings.'
                                    if require_identity: raise ValueError(issue)
                                    if issue not in missing: missing.append(issue)
                                coverage.append((point_name, name, description))
                        if numeric:
                            override = resolved.get(name) if kind == 'result' else None
                            value = '—' if isinstance(override, CMCError) else format_certificate_number(
                                snapshot, column, name, point, language, override)
                    cells.append('<td'+(' class="numeric"' if numeric else '')+'>'+escaped(value)+'</td>')
                except Exception as error:
                    raise ValueError(f'{section["title"]} / {point_name} / {column["label"]}: {error}') from error
            if row['note']: notes.append(point_name+': '+row['note'])
            rows.append('<tr>'+''.join(cells)+'</tr>')
        if not rows: raise ValueError('No points selected: '+section['title'])
        if floor_applied:
            note = cmc_policy.settings.get('floor_note', '').strip()
            notes.append(note or ('CMC下限を適用した結果は発行前に確認してください。' if ja else
                                  'Review results with a CMC floor before issuing this certificate.'))
        levels = {description for _, _, description in coverage}
        descriptions = dict((name, description) for _, name, description in coverage)
        coverage_html = escaped(next(iter(levels))) if len(levels) == 1 else '<br>'.join(
            escaped(f'{name} — {description}') for name, description in descriptions.items())
        sections.append(substitute(templates['section'], dict(section_title=escaped(section['title']), method=escaped(section['method']),
            method_label='校正方法' if ja else 'Method', conditions=escaped(section['conditions']),
            headings=''.join(f'<th>{heading}</th>' for heading in headings), rows=''.join(rows),
            coverage=coverage_html, notes='<br>'.join(escaped(n) for n in [section['notes'], *notes] if n))))
    labels = {key: escaped(names[0 if ja else 1]) for key, names in FIELDS.items()}
    values = {key: escaped(info.get(key, '')) for key in FIELDS}
    metadata_order = ('customer_name', 'customer_address', 'location', 'product_name', 'model', 'serial_number',
                      'asset_number', 'manufacturer', 'item_condition', 'receipt_date', 'conditions', 'calibration_date')
    metadata = ''.join(f'<tr><th>{labels[key]}</th><td>{values[key]}</td></tr>'
                       for key in metadata_order if info.get(key, '').strip())
    directory = certificate_image_directory(project, base_dir)
    placeholders = Template(templates['cover']).get_identifiers()
    image_labels = {
        'accredited_symbol': ('認定シンボル', 'Accreditation symbol'),
        'company_logo': ('試験所のロゴ', 'Laboratory logo'),
        'signature': ('責任者の署名', 'Laboratory manager signature'),
    }
    images = {}
    for placeholder in ('accredited_symbol', 'company_logo', 'logo', 'signature'):
        if placeholder in placeholders:
            role = 'company_logo' if placeholder == 'logo' else placeholder
            images[placeholder] = certificate_image_html(directory, role, image_labels[role][0 if ja else 1])
    title = '校正証明書' if ja else 'CALIBRATION CERTIFICATE'
    supporting = ''.join(f'<section class="supporting"><h2>{labels[key]}</h2><p>{values[key]}</p></section>'
                         for key in ('traceability', 'departures', 'statement') if info.get(key, '').strip())
    cover = substitute(templates['cover'], dict(values, **{f'{key}_label': label for key, label in labels.items()},
                                               document_title=title, metadata_rows=metadata, supporting=supporting,
                                               **images))
    css = templates['css']
    if re.search(r'@import|url\s*\(|</', css, re.I): raise ValueError('Certificate CSS must be self-contained')
    def css_string(text):
        return '"' + text.replace('\n', ' ').replace('\r', ' ').replace('\\', '\\\\').replace('"', '\\"').replace('<', '\\3c ').replace('>', '\\3e ') + '"'
    header_css = '@page { @top-left { content: '+css_string(info.get('issuer_name', ''))+'; font-size:8pt; } @top-right { content: '+css_string(info.get('certificate_number', '')+' / '+info.get('issue_date', ''))+'; font-size:8pt; } }'
    values.update(language=language, document_title=title, css=css, cover=cover, sections=''.join(sections),
                  draft_notice='下書き / DRAFT' if missing else '', results_title='校正結果' if ja else 'Calibration results',
                  results_class='result-pages separate-results' if len(sections) > 1 else 'result-pages',
                  print_header_css=header_css, end_label='以上' if ja else 'End of certificate')
    return substitute(templates['document'], values)
