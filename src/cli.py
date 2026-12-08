"""Evaluate a calibration template. Run with python -m src.cli run REQUEST.json."""
import argparse
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .utils.budget_report import render_budget_report
from .utils.certificate import default_certificate, normalize_certificate, render_certificate
from .utils.cmc import CertificateCMC, expanded_uncertainties, number, reported_coverage_factor
from .utils.config_loader import use_calculation_config
from .utils.evaluation_snapshot import EvaluationSnapshot
from .utils.external_binder import apply_external_bindings, matches_point, select_calibration_points
from .utils.project_io import read_project, write_project


# Older projects can still carry fields used only by the removed quality checks.
_LEGACY_CHECK_ATTRIBUTES = {'tolerance', 'fk1', 'fk1_ratio_of_tl', 'max_type_a_index', 'min_effective_df'}


def _read_json(path):
    with path.open(encoding='utf-8-sig') as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f'{path}: expected a JSON object')
    return value


def _json_values(value):
    if isinstance(value, float) and math.isinf(value):
        return 'inf' if value > 0 else '-inf'
    if isinstance(value, dict):
        return {key: _json_values(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_values(item) for item in value]
    return value


def _run(request_path):
    request = _read_json(request_path)
    base = request_path.resolve().parent
    template = base / request['template_cutp']
    project = read_project(template)
    prune = request.get('prune_missing_points', True)
    require_identity = request.get('require_identity', False)
    if type(prune) is not bool or type(require_identity) is not bool:
        raise ValueError('prune_missing_points and require_identity must be booleans')
    report_match = request.get('report_point_match')
    if report_match is not None and (not isinstance(report_match, dict) or not report_match or
                                      any(not key.strip() or not isinstance(value, str) for key, value in report_match.items())):
        raise ValueError('report_point_match: expected a nonempty object with text values')
    overrides = request.get('source_overrides', {})
    if not isinstance(overrides, dict) or any(not isinstance(path, str) or not path.strip()
                                               for path in overrides.values()):
        raise ValueError('source_overrides: expected source paths')
    overrides = {key: str(base / path) for key, path in overrides.items()}
    project, binding_report = apply_external_bindings(project, base_dir=template.parent,
                                                       source_overrides=overrides, prune_missing_points=prune)
    if binding_report['skipped_points'] and not prune and report_match is None:
        raise ValueError('Some points lack external data. Enable prune_missing_points to generate reports.')
    for source in project.get('external_sources', {}).values():
        source['path'] = str((template.parent / source['path']).resolve())
        if 'image_dir' in source:
            source['image_dir'] = str((template.parent / source['image_dir']).resolve())
    project['certificate'] = normalize_certificate(project.get('certificate') or default_certificate())
    cmc_settings = project['certificate'].get('cmc')
    if cmc_settings:
        cmc_settings['path'] = str((template.parent / cmc_settings['path']).resolve())
    info = request.get('certificate_info', {})
    if not isinstance(info, dict) or any(not isinstance(value, str) for value in info.values()):
        raise ValueError('certificate_info: expected text values')
    project['certificate']['info'].update(info)
    report_project = project
    if report_match is not None:
        points = (project.get('value_references') or {}).get('points', project['value_names'])
        attributes = project.get('point_attributes', {})
        active = [index for index, point in enumerate(points)
                  if binding_report['points'][point]['status'] == 'active'
                  and matches_point(attributes.get(point, {}), report_match)]
        if not active:
            raise ValueError('No measured calibration points matched report_point_match')
        included = {points[index] for index in active}
        for section in project['certificate']['sections']:
            for row in section['rows']:
                row['included'] = row['included'] and row['point_id'] in included
        if project['current_value_index'] not in active:
            project['current_value_index'] = active[0]
        report_project = select_calibration_points(project, active)

    snapshot = EvaluationSnapshot(report_project)
    labels = report_project['value_names']
    references = report_project.get('value_references') or {}
    point_ids = references.get('points', labels)
    attributes = report_project.get('point_attributes', {})
    outputs = {ident: name for name, ident in references.get('variables', {}).items()
               if name in report_project['result_variables']}
    default_output = report_project['result_variables'][0]
    fixed_output = request.get('result_name')
    policy = CertificateCMC(report_project, report_project['certificate']) if not cmc_settings else None
    legacy_overrides = None
    if fixed_output and policy:
        legacy_overrides = {(fixed_output, index): policy.legacy(fixed_output, point_id, default_output=fixed_output)
                            for index, point_id in enumerate(point_ids)}
    cmc_audit = []
    certificate = render_certificate(report_project, require_identity=require_identity, snapshot=snapshot,
                                     cmc_audit=cmc_audit, cmc_overrides=legacy_overrides)
    audit_by_result = {(entry['point_id'], entry['quantity_id']): entry for entry in cmc_audit}
    cmcs = {}
    points = []
    for index, (point_id, label) in enumerate(zip(point_ids, labels, strict=True)):
        point_attributes = {key: value for key, value in attributes.get(point_id, {}).items()
                            if key not in _LEGACY_CHECK_ATTRIBUTES}
        point_output = outputs.get(point_attributes.get('Result quantity'), default_output)
        result_name = fixed_output or point_output
        result = snapshot.output(result_name, index)
        decision = audit_by_result.get((point_id, references.get('variables', {}).get(result_name)))
        cmc = number(decision['cmc']) if decision else None
        if policy:
            cmc = policy.legacy(result_name, point_id, default_output=fixed_output)
        calculated, reported = expanded_uncertainties(result, cmc)
        if cmc is not None:
            cmcs[result_name, index] = cmc
        points.append(dict(result, point_id=point_id, label=label, attributes=point_attributes, result_name=result_name,
                           U_calc=float(calculated), U_reported=float(reported), cmc=float(cmc) if cmc is not None else None,
                           k_reported=reported_coverage_factor(result, cmc),
                           inputs=snapshot.input_budget(result_name, index)))
    point_outputs = [point['result_name'] for point in points]
    distinct_outputs = set(point_outputs)
    result_name = point_outputs[0] if len(distinct_outputs) == 1 else None
    results = dict(schema_version='2.0', result_name=result_name, model_equation=project['last_equation'],
                   certificate_info=project['certificate']['info'], points=points,
                   external_bindings=binding_report)
    if cmc_settings:
        results['certificate_cmc'] = cmc_audit
    reports = {
        'calibration_result.json': json.dumps(_json_values(results), ensure_ascii=False,
                                              allow_nan=False, indent=2) + '\n',
        'budget_report.html': render_budget_report(report_project, result_name, cmc_map=cmcs, snapshot=snapshot,
                                                   point_outputs=point_outputs),
        'certificate.html': certificate,
    }
    output = base / request['output_dir']
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        staging = Path(temporary)
        write_project(staging / 'evaluated.cutp', project)
        for name, content in reports.items():
            (staging / name).write_text(content, encoding='utf-8')
        for name in ('evaluated.cutp', *reports):
            (staging / name).replace(output / name)
    print(f'{len(points)} points: {output}')
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    run = parser.add_subparsers(dest='command', required=True).add_parser('run')
    run.add_argument('request', type=Path)
    args = parser.parse_args(argv)
    try:
        with use_calculation_config():
            return _run(args.request)
    except Exception as error:
        print(f'Calibration failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
