"""Concise sample descriptions and automatic k=2 coverage policies."""
import re
from examples.verification.paths import EURAMET_CG19_MODELS
from src.utils.evaluation_snapshot import EvaluationSnapshot


def tidy_sample(project, area, key):
    # Preserve all numerical inputs and the resulting k at every point.
    snapshot = EvaluationSnapshot(project)
    for name in project['result_variables']:
        info = project['variable_values'][name]
        policy = info.get('coverage', {'method':'legacy'})
        if policy.get('method') == 'manual' and float(policy.get('k', 0)) == 2:
            results = [snapshot.output(name, i) for i in range(len(project['value_names']))]
            if all(r['df'] is not None and r['df'] >= 10 and r['k'] == 2 for r in results):
                info['coverage'] = {'method':'legacy'}
        elif policy.get('method') == 'legacy':
            info['coverage'] = {'method':'legacy'}
        if info.get('coverage', {}).get('method') != 'manual':
            info.get('coverage', {}).pop('note', None)
        else:
            note = info['coverage'].get('note','')
            source = re.search(r'EA-4/02 S\d+', note)
            if source: info['coverage']['note'] = source[0]
    if area in ('ea402','gum'):
        from examples.verification.sample_presentation import CASES, MEANINGS, case_id
        cid = case_id(area,key)
        overview, model, conditions, _ = CASES[cid]
        conditions = {
            'S6':'校正周波数18 GHz、参照周波数50 MHz。',
            'S7':'ミスマッチの不確かさは反射係数と散乱係数から評価します。',
            'S10':'包含係数k=1.83（EA-4/02 S10）。',
            'S11':'包含係数k=1.81（EA-4/02 S11）。',
            'H2':'同時観測の平均と共分散を使用します。',
        }.get(cid,conditions)
        source = ('EA-4/02 M:2022 / '+key.split('_')[0] if area=='ea402' else 'JCGM 100:2008 / '+key.split('_')[0].replace('H','H.'))
        if key=='S12_probability': conditions='包含確率95.45%、自由度を整数に切り捨ててt分位点を計算します。'
        if key.startswith(('H2','H4')): model += ' '+('各観測組で変換してから平均します。' if key.endswith('approach2') else '観測平均から結果を計算します。')
        text=overview+'\n\n'+model+'\n\n'+conditions+'\n\n出典：'+source
        meanings=dict(part.split('=',1) for part in MEANINGS[cid].split('|'))
    elif area == 'euramet' and key in EURAMET_CG19_MODELS:
        text=('秤量差を水と空気の密度差で割り、分銅の浮力補正と20 °Cへの温度補正を加えて体積を求めます。'
              '\n\n密度と標準不確かさはcg-19の表の値を使用し、入力間の共分散は0とします。'
              '熱膨張係数は中心値の±5%、メニスカスは'+('±0.015 mLの矩形分布です。' if key=='flask' else '不確かさ0として扱います。')+
              '\n\n出典：EURAMET cg-19 v4.1、§'+('7.1' if key=='flask' else '7.2'))
        from examples.verification.sample_presentation import MEANINGS
        meanings=dict(part.split('=',1) for part in MEANINGS['volume'].split('|'))
    elif area == 'euramet':
        text={
            'tank_2000L':'500.26 Lの標準器で4回充填した2000 Lタンクの容量を評価します。取り除いた体積は−0.556 Lとして補正します。\n\n同じ標準器の校正誤差は共通です。4回分の体積と不確かさをNVに集約し、他の要因の共分散は0とします。\n\n出典：EURAMET cg-21 v3.0、第7章、式(17)、表3・4。',
            'reference_four_transfers':'同じ500.26 L標準器を4回使った合計体積を求めます。\n\n標準器の校正不確かさは4回に共通するため、u(NV)=4u(V0)です。\n\n出典：EURAMET cg-21 v3.0、§7.2.1。',
            'water_temperature':'標準器の水温20.45 °Cについて、校正・ドリフト・分解能・温度勾配・時間変化の不確かさを合成します。\n\n出典：EURAMET cg-21 v3.0、§7.2.2。',
        }[key]
        meanings={'NV':'4回の充填体積','V0':'標準器の校正体積','N':'充填回数','tRS':'標準器内の水温','tSCM':'タンク内の水温','gRS':'標準器の体膨張係数','gSCM':'タンクの体膨張係数','beta':'水の体膨張係数','dV':'取り除いた体積の補正量','men':'メニスカスの補正量','rep':'繰返しによる平均体積の補正','extra':'追加要因の補正量','t0':'基準温度','reading':'温度計の指示値','cal':'温度計の校正補正','drift':'温度計のドリフト補正','resolution':'温度計の分解能補正','gradient':'標準器内の温度勾配補正','trend':'測定中の水温変化補正'}
    else:
        text='1 V・5 V・10 VでDUTと参照電圧計を比較し、観測平均の差を求めます。\n\n分解能と参照器の安定性を別の補正量として加えます。観測値と仕様値は動作確認用の仮データです。'
        meanings={}
    document=project['document_info']
    original=document.get('description_markdown','')
    images=re.findall(r'!\[[^\]]*\]\(asset:[^)]+\)',original)
    document['description_markdown']=text+'\n\n'+'\n\n'.join(images) if images else text
    document.pop('description_html',None)
    for name,info in project['variable_values'].items():
        if info['type']=='result':continue
        existing=info.get('definition','')
        images=re.findall(r'!\[[^\]]*\]\(asset:[^)]+\)',existing)
        label=meanings.get(name,existing.split('。')[0])
        info['definition']=label+('\n\n'+'\n\n'.join(images) if images else '')
        for value in info['values']:
            images=re.findall(r'!\[[^\]]*\]\(asset:[^)]+\)',value.get('description',''))
            source=value.get('input_source')
            if info['type']=='fixed': explanation='固定値。'
            elif source:
                explanation=('測定表の列「'+source['column']+'」の平均と共分散を使用。' if source['kind']=='table' else '回帰の平均応答と残差自由度を使用。')
            elif info['type']=='A':
                mode=value.get('evaluation_mode','sample')
                explanation={'sample':'観測平均と、標本標準偏差を√nで割った標準不確かさを使用。','pooled':'観測平均と、事前のプール標準偏差を√nで割った標準不確かさを使用。','summary':'評価済みの中心値・標準不確かさ・自由度を使用。'}[mode]
                value.pop('evaluation_note',None)
            else:
                width = '拡張不確かさ' if info.get('distribution') == 'NORMAL_DISTRIBUTION' else '半値幅'
                explanation=width+'を除数で割り、標準不確かさを求めます。'
            value['description']=explanation+('\n\n'+'\n\n'.join(images) if images else '')
    return project
