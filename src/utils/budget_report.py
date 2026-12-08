"""Render a self-contained uncertainty budget using the evaluated project model."""
from html import escape
from pathlib import Path

from .evaluation_snapshot import EvaluationSnapshot
from .cmc import expanded_uncertainties, reported_coverage_factor
from .number_formatter import format_effective_degrees_of_freedom


def report_table(headings, rows):
    def cells(tag, values):
        return ''.join(f'<{tag}>{escape(str(v))}</{tag}>' for v in values)

    return ('<table><thead><tr>' + cells('th', headings) + '</tr></thead><tbody>' +
            ''.join('<tr>' + cells('td', row) + '</tr>' for row in rows) + '</tbody></table>')


def report_html(title, body):
    css = (Path(__file__).resolve().parents[2] / 'css/default.css').read_text(encoding='utf-8')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title>'
            f'<style>{css}</style></head><body><main class="container"><h1>{escape(title)}</h1>'
            f'{body}</main></body></html>')


def render_budget_report(project, result_name=None, *, cmc_map=None, snapshot=None, point_outputs=None) -> str:
    """CMC overrides are keyed by (output name, zero-based point index), in model units."""
    result_name = result_name or project['result_variables'][0]
    snapshot = snapshot or EvaluationSnapshot(project)
    sections = []
    for i, label in enumerate(project['value_names']):
        name = point_outputs[i] if point_outputs is not None else result_name
        result = snapshot.output(name, i)
        rows = snapshot.input_budget(name, i)
        cmc = (cmc_map or {}).get((name, i))
        calculated, reported = expanded_uncertainties(result, cmc)
        unit = result['unit']
        equation = snapshot.equations.get_target_equation(name)
        summary = [(f'u_c ({unit})', result['u']),
                   ('ν_eff', '—' if result['df'] is None else format_effective_degrees_of_freedom(result['df'])),
                   ('k', result['k']),
                   (f'U_calc ({unit})', calculated)]
        if cmc is not None:
            summary.append((f'CMC ({unit})', cmc))
            summary.append(('k_reported', reported_coverage_factor(result, cmc)))
        summary.append((f'U_reported ({unit})', reported))
        sections.extend([f'<section><h2>{escape(label)}</h2><p class="equation">{escape(equation)}</p>',
                         report_table(('Input', 'Unit', 'Value', 'u', 'c', f'|c·u| ({unit})',
                                       '(c·u/u_c)²', 'df'),
                                      ((r['name'], r['unit'], r['value'], r['u'], r['c'],
                                        r['contribution'], r['index'], r['df'] or '—') for r in rows)),
                         report_table(('Budget result', 'Value'), summary), '</section>'])
    return report_html('Uncertainty budget', ''.join(sections))
