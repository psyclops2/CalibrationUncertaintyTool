"""Build three cg-21 v3.0 worked models. Results are never stored in project JSON."""
import copy
import math
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from src.utils.evaluation_snapshot import EvaluationSnapshot
from src.utils.project_io import read_project, write_project
from examples.verification.check_units import require_valid_units
from examples.verification.sample_certificates import configure_sample_certificate

SOURCE='https://www.euramet.org/Media/docs/Publications/calguides/I-CAL-GUI-021_Calibration_Guideline_No._21_web.pdf'
from examples.verification.paths import EXAMPLES, OUTPUT

BASE = EXAMPLES / 'euramet'
REPORTS = OUTPUT / 'euramet' / 'cg21'

def quantity(value,u,unit,label,df='inf',bound=None):
    return dict(type='B',unit=unit,definition=label,distribution='RECTANGULAR_DISTRIBUTION' if bound is not None else 'NORMAL_DISTRIBUTION',
        divisor=str(math.sqrt(3)) if bound is not None else '1',values=[dict(central_value=str(value),half_width=str(bound if bound is not None else u),
        divisor=str(math.sqrt(3)) if bound is not None else '1',standard_uncertainty=str(u),degrees_of_freedom=str(df),description=label)])

def project(key):
    if key=='tank_2000L':
        title='2000 Lタンクの容量校正'
        v={
            'NV':quantity(2001.04,.38,'L','cg-21 §7.2.1：500.26 Lを4回。共通の校正不確かさを4倍して集約。',50),
            'tRS':quantity(20.45,.0402,'degC','§7.2.2：標準器の水温。表4の標準不確かさ。'),
            'tSCM':quantity(20.50,.0522,'degC','§7.2.3：タンクの水温。表4の標準不確かさ。'),
            'gRS':quantity(51.8e-6,2.59e-6,'1/K','§7.2.4：標準器の体膨張係数。'),
            'gSCM':quantity(51.8e-6,2.59e-6,'1/K','§7.2.4：タンクの体膨張係数。'),
            'beta':quantity(2.125e-4,2e-6,'1/K','§7.2.5：水の体膨張係数。'),
            'dV':quantity(-.556,.00014,'L','§7.1, §7.2.6：取り除いた体積を負の補正量として入力。',50),
            'men':quantity(0,.0249/math.sqrt(3),'L','§7.2.7：メニスカス、半値幅0.0249 Lの矩形分布。',bound=.0249),
            'rep':dict(type='A',unit='L',definition='繰返しによる平均の標準不確かさ',values=[dict(evaluation_mode='summary',central_value='0',standard_uncertainty=str(.05/math.sqrt(3)),degrees_of_freedom='2',evaluation_note='§7.2.8：s=0.05 L、n=3。観測列は作成していない。')]),
            'extra':quantity(0,.14,'L','§7.2.9：追加要因の標準不確かさ。'),
            't0':dict(type='fixed',unit='degC',definition='基準温度20 °C',values=[dict(central_value='20')])}
        equation='Vt = NV*(1-gRS*(t0-tRS)+beta*(tSCM-tRS)+gSCM*(t0-tSCM))+dV+men+rep+extra'
        output='Vt';unit='L';points=[title]
        note='cg-21 第7章、式(17)、表3・4に基づく。標準器の4回使用は共通のNVへ集約し、独立4回とはしない。取り除いた0.556 LはdV=-0.556 L。表4の温度uは丸め値。原文の約2000.50 L、u=0.41 L、U=0.82 Lは丸め前計算と比較する。原文の感度の見出しにはNの表記が混在するが、NVを入力とした感度は括弧内の係数とする。'
    elif key=='reference_four_transfers':
        title='500 L標準器を4回使用する場合'
        v={'V0':quantity(500.26,.19/2,'L','§7.2.1：標準器の体積。校正U=0.19 L、k=2。自由度50は表4より。',50),
           'N':dict(type='fixed',unit='1',definition='充填回数',values=[dict(central_value='4')])}
        equation='NV = N*V0';output='NV';unit='L';points=[title]
        note='cg-21 §7.2.1の部分計算。同じ標準器を4回用いるため校正誤差は共通。u(NV)=4u(V0)=0.38 Lであり、独立な4つの誤差として平方和にしない。'
    else:
        title='標準器の水温測定'
        v={'reading':dict(type='fixed',unit='degC',definition='表3の平均水温',values=[dict(central_value='20.45')]),
           'cal':quantity(0,.01/2,'K','§7.2.2–3：温度計の校正U=0.01 K、k=2。'),
           'drift':quantity(0,.01/(2*math.sqrt(3)),'K','ドリフト範囲0.01 Kの半幅。',bound=.005),
           'resolution':quantity(0,.01/(2*math.sqrt(3)),'K','表示刻み0.01 Kの半幅。',bound=.005),
           'gradient':quantity(0,0,'K','§7.2.2：標準器内の温度勾配は0 K。',bound=0),
           'trend':quantity(0,.55/(8*math.sqrt(3)),'K','§7.2.2：時間変化項、0.55/(8√3) K。',bound=.55/8)}
        equation='temperature = reading+cal+drift+resolution+gradient+trend';output='temperature';unit='degC';points=['標準器 RS']
        note='cg-21 §7.2.2の部分計算。校正・ドリフト・分解能・勾配・時間変化の項を別量として合成する。原文のu=0.0402 Kに丸めて一致する。各成分は原文の合成式に従い無相関、自由度は表4の温度成分に合わせて∞。'
    v={output:dict(type='result',unit=unit,definition=title,coverage=dict(method='legacy'),values=[{} for _ in points]),**v}
    return dict(model_notation='workbench',document_info=dict(document_number='EURAMET21-'+key,document_name=title,description_markdown=note+'\n\n出典：[EURAMET cg-21 v3.0 (02/2024)]('+SOURCE+')。TC Flowの体積校正事例。数値入力から再計算する独自サンプル。'),
        last_equation=equation,variables=list(v),result_variables=[output],variable_values=v,value_names=points,value_count=len(points),current_value_index=0,correlation_coefficients={},regressions={})

KEYS=('tank_2000L','reference_four_transfers','water_temperature')

def verify(p):
    snapshot=EvaluationSnapshot(p);out=p['result_variables'][0]
    results=[snapshot.output(out,i) for i in range(len(p['value_names']))]
    if out=='NV':
        assert math.isclose(results[0]['value'],2001.04,abs_tol=1e-10)
        assert math.isclose(results[0]['u'],.38,rel_tol=1e-12)
    elif out=='temperature':
        for i,r in enumerate(results):
            expected=math.sqrt((.01/2)**2+2*(.01/(2*math.sqrt(3)))**2+((0 if i==0 else .03)/(2*math.sqrt(3)))**2+((.55 if i==0 else .50)/(8*math.sqrt(3)))**2)
            assert math.isclose(r['u'],expected,rel_tol=1e-12)
            assert abs(r['u']-(.0402 if i==0 else .0522))<.00005
    else:
        x={n:float(d['values'][0]['central_value']) for n,d in p['variable_values'].items() if n!=out}
        a=x['NV'];factor=1-x['gRS']*(20-x['tRS'])+x['beta']*(x['tSCM']-x['tRS'])+x['gSCM']*(20-x['tSCM'])
        grad={'NV':factor,'tRS':a*(x['gRS']-x['beta']),'tSCM':a*(x['beta']-x['gSCM']),
              'gRS':-a*(20-x['tRS']),'gSCM':a*(20-x['tSCM']),'beta':a*(x['tSCM']-x['tRS']),
              'dV':1,'men':1,'rep':1,'extra':1}
        contributions={n:g*float(p['variable_values'][n]['values'][0]['standard_uncertainty']) for n,g in grad.items()}
        u=math.sqrt(sum(c*c for c in contributions.values()))
        df=u**4/sum(c**4/float(p['variable_values'][n]['values'][0]['degrees_of_freedom']) for n,c in contributions.items())
        assert math.isclose(results[0]['value'],a*factor+x['dV'],rel_tol=1e-13)
        assert math.isclose(results[0]['u'],u,rel_tol=1e-12)
        assert math.isclose(results[0]['df'],df,rel_tol=1e-12)
        assert abs(results[0]['value']-2000.50)<.005
        assert abs(u-.41)<.005 and abs(results[0]['U']-.82)<.01
    return results

def main():
    from PySide6.QtWidgets import QApplication
    from src.main_window import MainWindow
    from src.utils.language_manager import LanguageManager
    from src.utils.image_assets import import_image
    from examples.verification.sample_presentation import flow_image,ensure_sample_fonts
    app=QApplication.instance() or QApplication([]);ensure_sample_fonts()
    lang=LanguageManager();lang.current_language='ja';lang.load_language()
    MainWindow._offer_recovery=lambda self:None
    w=MainWindow(lang);w._change_timer.stop();w._recovery_timer.stop()
    REPORTS.mkdir(parents=True, exist_ok=True)
    lines=['# EURAMET cg-21 検算結果','', '| モデル・点 | 推定値 | u | νeff | k | U |','|---|---:|---:|---:|---:|---:|']
    try:
        for key in KEYS:
            from examples.verification.sample_text import tidy_sample
            p=tidy_sample(project(key), 'euramet', key)
            p['image_assets']={}
            ident=import_image(p['image_assets'],flow_image(p['document_info']['document_name'],['入力条件の確認','各要因の標準不確かさ','相関と感度係数','合成・拡張不確かさ']))
            p['document_info']['description_markdown']+='\n\n![本サンプル用に作図した計算手順](asset:'+ident+')'
            configure_sample_certificate(p, 'euramet', key)
            require_valid_units(p,key);expected=verify(p)
            path=BASE/'projects'/(key+'.cutp');write_project(path,p)
            loaded=read_project(path);assert verify(loaded)==expected
            assert w.load_data(loaded,show_message=False)
            for i,r in enumerate(expected):
                w.uncertainty_calculation_tab.value_combo.setCurrentIndex(i)
                w.uncertainty_calculation_tab.on_result_changed(p['result_variables'][0])
                actual=w.calculation_results[p['result_variables'][0]][p['value_names'][i]]
                assert math.isclose(actual['result_standard_uncertainty'],r['u'],rel_tol=1e-12)
                lines.append('| '+key+' / '+p['value_names'][i]+' | '+' | '.join(('∞' if n=='df' and r[n]>=1e100 else f'{r[n]:.12g}') for n in ('value','u','df','k','U'))+' |')
            w.report_tab.result_combo.setCurrentText(p['result_variables'][0])
            markup=w.report_tab.generate_report_html(p['last_equation'])
            assert '<table' in markup and 'data:image/png;base64,' in markup
            print(key,[(r['value'],r['u'],r['df']) for r in expected],flush=True)
        (REPORTS/'verification.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    finally:w.hide();w.close()

if __name__=='__main__':main()
