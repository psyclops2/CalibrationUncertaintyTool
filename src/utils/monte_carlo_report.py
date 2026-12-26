"""Present MC comparisons on screen and as separate HTML; never in project JSON."""
import math
from html import escape
from .number_formatter import is_infinite_degrees_of_freedom
from .ui_translation import tr_ui


def _number(value, places=None):
    if value is None:
        return '—'
    if places is not None and (value == 0 or 1e-4 <= abs(value) < 1e7):
        return f'{value:.{places}f}'
    text = f'{value:.3g}'
    if 'e' not in text:
        return text
    mantissa, exponent = text.split('e')
    superscript = str(int(exponent)).translate(str.maketrans('-0123456789', '⁻⁰¹²³⁴⁵⁶⁷⁸⁹'))
    return f'{mantissa} × 10{superscript}'


def validation_html(record):
    """One conclusion, one comparison table, and the relevant conditions."""
    simulation, gum, comparison = record['simulation'], record['gum'], record['comparison']
    summary = simulation['summary']
    probability = record['probability'] * 100
    selected = comparison['interval']
    label = tr_ui('両側等確率区間') if selected == 'equal_tail' else tr_ui('最短包含区間')
    status = comparison['status']
    delta = simulation['tolerance']
    differences = comparison['endpoint_differences']
    within = differences is not None and delta is not None and all(d <= delta for d in differences)
    if status == 'within_tolerance':
        conclusion = tr_ui('GUMの包含区間は、モンテカルロ法の結果と指定した許容差内で一致しました。')
    elif status == 'outside_tolerance':
        conclusion = tr_ui('区間端点の差が許容差を超えています。この条件ではGUMの包含区間の妥当性を確認できませんでした。')
    elif comparison['reason'] == 'fixed_trials':
        conclusion = tr_ui('固定試行数による参考比較です。MCの数値的安定性を確認していないため、GUMの検証は行っていません。')
    elif comparison['reason'] == 'cancelled':
        conclusion = tr_ui('計算を中断したため、GUMの検証は完了していません。')
    elif comparison['reason'] == 'invalid_samples':
        conclusion = tr_ui('計算できない試行が含まれるため、検証できません。入力範囲とモデル式を確認してください。')
    elif comparison['reason'] == 'gum_unavailable':
        conclusion = tr_ui('有効自由度が未評価のため、比較に必要なGUMの包含区間を計算できません。')
    elif comparison['reason'] == 'correlation_model':
        conclusion = tr_ui('非正規分布の相関入力では、指定相関と生成後の相関の一致を保証していないため検証を保留します。')
    elif delta is None:
        conclusion = tr_ui('許容差を自動設定できません。正の数値許容差を直接指定してください。')
    else:
        conclusion = tr_ui('試行上限までにMCの数値的安定性を確認できなかったため、検証は未完了です。')
    states = {'within_tolerance': tr_ui('許容差以内'), 'outside_tolerance': tr_ui('許容差超過'),
              'pending': tr_ui('判定保留')}
    html = '<h3>' + escape(tr_ui('GUM / モンテカルロ比較')) + '</h3>'
    context = tr_ui('対象：{0} / 校正点：{1}').format(record['result'], record['point'])
    html += '<p>' + escape(context) + '</p>'
    html += '<p><strong>' + escape(states[status]) + '</strong><br>' + escape(conclusion) + '</p>'
    conditions = tr_ui('包含確率 {0:g}%・{1}・単位：{2}').format(probability, label, record.get('unit') or '1')
    html += '<p>' + escape(conditions) + '</p>'
    resolution = delta
    if resolution is None or resolution <= 0:
        positive = [u for u in (gum['u'], None if summary is None else summary['u']) if u is not None and u > 0]
        resolution = min(positive) / 10 if positive else 1
    places = min(15, max(0, 1 - math.floor(math.log10(resolution))))
    bounds = None if summary is None else summary['intervals'][selected]
    rows = [
        (tr_ui('項目'), 'GUM', tr_ui('モンテカルロ')),
        (tr_ui('推定値'), _number(gum['mean'], places), _number(None if summary is None else summary['mean'], places)),
        (tr_ui('標準不確かさ'), _number(gum['u']), _number(None if summary is None else summary['u'])),
        (tr_ui('包含区間の下限'), _number(None if gum['interval'] is None else gum['interval'][0], places), _number(None if bounds is None else bounds[0], places)),
        (tr_ui('包含区間の上限'), _number(None if gum['interval'] is None else gum['interval'][1], places), _number(None if bounds is None else bounds[1], places)),
    ]
    html += '<table width="100%" border="1" cellspacing="0" cellpadding="6"><thead>'
    for index, cells in enumerate(rows):
        if index == 1:
            html += '</thead><tbody>'
        tag = 'th' if index == 0 else 'td'
        html += '<tr>' + ''.join(f'<{tag}>{escape(cell)}</{tag}>' for cell in cells) + '</tr>'
    html += '</tbody></table>'
    if differences is not None and delta is not None:
        difference_text = tr_ui('端点の絶対差は、下限 {0}、上限 {1}。比較許容差は {2}。').format(
            _number(differences[0]), _number(differences[1]), _number(delta))
        difference_text += ' ' + (tr_ui('両端とも許容差以内です。') if within else tr_ui('許容差を超える端点があります。'))
        html += '<p>' + escape(difference_text) + '</p>'
    count = f"{simulation['trials']:,}"
    mode = tr_ui('適応計算') if record['mode'] == 'adaptive' else tr_ui('固定試行数')
    basis = tr_ui('MC：{0}、{1}回。').format(mode, count)
    df = gum['df']
    if gum['k'] is not None:
        infinite = df is not None and is_infinite_degrees_of_freedom(df)
        basis += ' ' + (tr_ui('GUM：正規分布近似、k={0}。').format(_number(gum['k'])) if infinite else
                        tr_ui('GUM：t分布、自由度{0}、k={1}。').format(_number(float(df)), _number(gum['k'])))
    html += '<p class="conditions">' + escape(basis) + '</p>'
    if status != 'pending':
        html += '<p class="conditions">' + escape(tr_ui('判定は、指定した入力条件・包含確率・区間・許容差に対するものです。')) + '</p>'
    return html


def comparison_document(record, plot_base64=''):
    """Self-contained HTML, without a model snapshot or diagnostic data dump."""
    title = tr_ui('GUM / モンテカルロ比較')
    content = validation_html(record)
    if plot_base64:
        content += '<h3>' + escape(tr_ui('MCの出力分布')) + '</h3>'
        content += '<img width="800" alt="' + escape(tr_ui('MCの出力分布')) + '" src="data:image/png;base64,' + escape(plot_base64) + '">'
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>' + escape(title) + '</title>'
            '<style>body{font-family:Arial,"Yu Gothic",sans-serif;background-color:#fff;color:#222;line-height:1.65;'
            'max-width:850px;margin:40px auto;padding:0 24px}h3{margin:24px 0 12px}'
            'table{width:100%;border-collapse:collapse;margin:18px 0;border:none}'
            'th,td{padding:8px 12px;border:0;border-bottom:1px solid #ddd}'
            'th{text-align:left;background:#f3f5f7;border-top:2px solid #333;border-bottom:1px solid #999}'
            'td:not(:first-child){text-align:right;font-variant-numeric:tabular-nums}'
            '.conditions{font-size:.9em;color:#555}img{max-width:100%;height:auto}'
            '@media print{body{margin:0;max-width:none}table,img{break-inside:avoid}}</style>'
            '</head><body>' + content + '</body></html>')
