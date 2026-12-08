"""Configure demonstration certificates for the saved sample projects."""
import copy

from examples.verification.paths import EXAMPLES
from src.utils.certificate import default_certificate, normalize_certificate, render_certificate
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.external_binder import apply_external_bindings
from src.utils.project_io import read_project, write_project


# Each entry is the model output, certificate heading, display unit, and scale.
REPORT_RESULTS = {
    'S2': [('mx', '協定質量', 'kg', '1')],
    'S3': [('rx', '抵抗値', 'Ω', '1')],
    'S4_raw': [('lx', '基準温度における長さ', 'mm', '1000')],
    'S5_emf': [('vx', '熱起電力', 'mV', '1000')],
    'S5_temperature': [('tx', '炉温', '°C', '1')],
    'S6': [('kx', '校正係数', '1', '1')],
    'S7': [('lx', '減衰量', 'dB', '1')],
    'S9': [('Ex', '指示誤差', 'V', '1')],
    'S10': [('ex', '指示誤差', 'mm', '1000')],
    'S11': [('tx', '校正孔の温度', '°C', '1')],
    'S12_average': [('exav', '平均相対指示誤差', '%', '100')],
    'S12_probability': [('exav', '平均相対指示誤差', '%', '100')],
    'S12_staged': [('vx', '通過体積', 'L', '1000'), ('ex', '単回の相対指示誤差', '%', '100')],
    'S13_raw_temperature': [('dx', 'リングゲージの内径', 'mm', '1000')],
    'H1': [('l', 'ゲージブロックの長さ', 'mm', '1000')],
    'H2': [('R', '抵抗', 'Ω', '1'), ('X', 'リアクタンス', 'Ω', '1'), ('Z', 'インピーダンス', 'Ω', '1')],
    'H3': [('correction', '30 °Cにおける温度補正値', 'K', '1')],
    'H4': [('Ax', '放射能濃度', 'Bq/kg', '1')],
    'H5': [('voltage', '直流電圧', 'V', '1')],
    'H6': [('HRC', 'ロックウェルC硬さ', 'HRC', '1')],
    'flask': [('V20', '20 °Cにおける体積', 'mL', '1')],
    'pycnometer': [('V20', '20 °Cにおける体積', 'mL', '1')],
    'reference_four_transfers': [('NV', '4回の充填体積', 'L', '1')],
    'tank_2000L': [('Vt', 'タンクの容量', 'L', '1')],
    'water_temperature': [('temperature', '標準器の水温', '°C', '1')],
}

DEMO_INFO = {
    'ja': dict(customer_name='サンプル依頼者（架空）', customer_address='見本用の依頼者住所（架空）',
               location='見本用の校正場所（架空）', issuer_name='サンプル校正室（架空）',
               issuer_address='見本用の発行機関住所（架空）', responsible_person='見本用の発行担当者（架空）',
               traceability='事例データに基づく出力見本です。実際の計量トレーサビリティは主張しません。',
               statement='校正証明書の出力見本です。発行情報は架空です。実際の校正の証明には使用できません。'),
    'en': dict(customer_name='Sample customer (fictional)', customer_address='Sample customer address (fictional)',
               location='Sample calibration site (fictional)', issuer_name='Sample laboratory (fictional)',
               issuer_address='Sample laboratory address (fictional)', responsible_person='Sample signatory (fictional)',
               traceability='Demonstration using example data. No metrological traceability is claimed.',
               statement='Demonstration certificate with fictional issuing details. This document does not certify a calibration.'),
}


def result_sections(project, key, refs):
    case = key.split('_approach', 1)[0]
    method = project['document_info']['description_markdown'].split('\n\n', 1)[0]
    sections = []
    for name, label, unit, scale in REPORT_RESULTS[case]:
        assert name in project['result_variables'], (key, name)
        columns = [dict(id='point', label='校正点', kind='point', quantity_id='', metric='value', unit='', scale='1')]
        for metric, heading in (('value', label), ('U', '拡張不確かさ')):
            columns.append(dict(id=metric, label=heading, kind='result', quantity_id=refs['variables'][name],
                                metric=metric, unit=unit, scale=scale))
        rows = [dict(point_id=point_id, included=True, cells={}, note='') for point_id in refs['points']]
        sections.append(dict(id=name, title=label, method=method, conditions='', notes='', columns=columns, rows=rows))
    return sections


def configure_sample_certificate(project, area, key):
    certificate = project.get('certificate') or default_certificate()
    sections = certificate['sections']
    if not sections or all(section['title'] == '新しい校正項目' and not section['method'].strip() for section in sections):
        refs = project.get('value_references')
        if not refs:
            refs = dict(version=1, variables={name: f'q{index}' for index, name in enumerate(project['variable_values'], 1)},
                        points=[f'p{index}' for index in range(1, project['value_count'] + 1)], values={}, rules={})
            project['value_references'] = refs
        certificate['sections'] = result_sections(project, key, refs)

    demo_id = f'DEMO-{area.upper()}-{key.upper()}'
    defaults = dict(DEMO_INFO[certificate['language']], certificate_number=demo_id,
                    issue_date='2026-11-21', calibration_date='2026-11-21', asset_number=demo_id,
                    product_name=project['document_info']['document_name'])
    info = certificate['info']
    if info.get('serial_number'):
        defaults.pop('asset_number')
    for field, value in defaults.items():
        if not info.get(field, '').strip():
            info[field] = value

    # EA-4/02 M rev03 S9.12, S10.11 and S11.14 specify 95% for these manual k values.
    if area == 'ea402' and key in ('S9', 'S10', 'S11'):
        name = project['result_variables'][0]
        project['variable_values'][name]['coverage'].setdefault('probability', .95)
    project['certificate'] = normalize_certificate(certificate)


def check_sample_certificate(path, project):
    try:
        markup = render_certificate(project, base_dir=path.parent)
        assert '<table class="results">' in markup and '下書き / DRAFT' not in markup
    except (AssertionError, ValueError) as error:
        raise ValueError(f'{path}: {error or "certificate result table is incomplete"}') from error


def main():
    updated = []
    for path in sorted(EXAMPLES.glob('*/projects/*.cutp')):
        area = path.parent.parent.name
        original = read_project(path)
        project = copy.deepcopy(original)
        configure_sample_certificate(project, area, path.stem)

        evaluated = project
        before, after = EvaluationSnapshot(original), EvaluationSnapshot(project)
        for name in project['result_variables']:
            for point in range(project['value_count']):
                previous, current = before.output(name, point), after.output(name, point)
                assert all(previous[key] == current[key] for key in ('value', 'u', 'df', 'k', 'U')), (path, name, point)
        check_sample_certificate(path, evaluated)
        if project != original:
            updated.append((path, project))

    for path, project in updated:
        write_project(path, project)
        print(f'{path.relative_to(EXAMPLES)}: certificate configured', flush=True)


if __name__ == '__main__':
    main()
