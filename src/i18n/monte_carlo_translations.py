"""Workflow translations for scalar GUM/MCM validation."""

MONTE_CARLO_EN = {
    '比較結果を保存…': 'Save comparison…',
    'MCの比較結果を保存': 'Save MC comparison',
    'グラフを保存できません。': 'Cannot save the plot.',
    '保存できません': 'Cannot save',
    'GUMの包含区間は、モンテカルロ法の結果と指定した許容差内で一致しました。':
        'The GUM coverage interval agrees with the Monte Carlo result within the specified tolerance.',
    '区間端点の差が許容差を超えています。この条件ではGUMの包含区間の妥当性を確認できませんでした。':
        'The endpoint differences exceed the tolerance. The GUM coverage interval has not been validated under these conditions.',
    '固定試行数による参考比較です。MCの数値的安定性を確認していないため、GUMの検証は行っていません。':
        'This is a reference comparison with a fixed number of trials. GUM validation has not been performed because MC numerical stability has not been evaluated.',
    '計算を中断したため、GUMの検証は完了していません。': 'GUM validation is incomplete because the calculation was cancelled.',
    '計算できない試行が含まれるため、検証できません。入力範囲とモデル式を確認してください。':
        'Validation is unavailable because some trials could not be evaluated. Check the input ranges and model equation.',
    '有効自由度が未評価のため、比較に必要なGUMの包含区間を計算できません。':
        'The GUM coverage interval cannot be calculated because effective degrees of freedom are unavailable.',
    '試行上限までにMCの数値的安定性を確認できなかったため、検証は未完了です。':
        'Validation is incomplete because MC numerical stability was not established before the trial limit.',
    '対象：{0} / 校正点：{1}': 'Output: {0} / Calibration point: {1}',
    '包含確率 {0:g}%・{1}・単位：{2}': 'Coverage probability {0:g}% · {1} · Unit: {2}',
    '包含区間の下限': 'Coverage interval lower endpoint',
    '包含区間の上限': 'Coverage interval upper endpoint',
    '端点の絶対差は、下限 {0}、上限 {1}。比較許容差は {2}。':
        'Absolute endpoint differences: lower {0}, upper {1}. Comparison tolerance: {2}.',
    '両端とも許容差以内です。': 'Both endpoints are within tolerance.',
    '許容差を超える端点があります。': 'At least one endpoint exceeds the tolerance.',
    '適応計算': 'Adaptive calculation',
    '固定試行数': 'Fixed trial count',
    'MC：{0}、{1}回。': 'MC: {0}, {1} trials.',
    'GUM：正規分布近似、k={0}。': 'GUM: normal approximation, k={0}.',
    'GUM：t分布、自由度{0}、k={1}。': 'GUM: Student t distribution, df={0}, k={1}.',
    '判定は、指定した入力条件・包含確率・区間・許容差に対するものです。':
        'The validation applies to the specified inputs, coverage probability, interval and tolerance.',
    'MCの出力分布': 'MC output distribution',
    'GUM / モンテカルロ比較': 'GUM / Monte Carlo comparison',
    'GUMの比較区間': 'GUM comparison interval',
    'GUM比較区間：包含確率から計算したt分布／正規分布近似（自由度は切り捨てません）':
        'GUM comparison interval: Student t / normal approximation for the selected probability (df is not rounded down)',
    'MCの安定性許容差 δ/5': 'MC stability tolerance δ/5',
    'MCの包含区間': 'MC coverage interval',
    'モデルの計算結果が複素数です。入力範囲と式を確認してください。':
        'The model returned complex values. Check the input range and equation.',
    'モンテカルロ': 'Monte Carlo',
    'モンテカルロ計算中': 'Running Monte Carlo simulation',
    '上限': 'Upper endpoint',
    '上限の絶対差': 'Absolute upper endpoint difference',
    '下限': 'Lower endpoint',
    '下限の絶対差': 'Absolute lower endpoint difference',
    '両側等確率区間': 'Equal-tail interval',
    '中断': 'Cancel',
    '中断・MC未安定': 'Cancelled; MC not stabilized',
    '乱数シード {0} / NumPy {1} / 計算日時（UTC） {2}': 'Random seed {0} / NumPy {1} / Calculation time (UTC) {2}',
    '判定保留': 'Pending',
    '包含係数 k={0} / 有効自由度={1} / 単位={2}': 'Coverage factor k={0} / Effective df={1} / Unit={2}',
    '包含確率 {0:g}% / 検証に使う区間：{1}': 'Coverage probability {0:g}% / Validation interval: {1}',
    '固定試行数・安定性は未評価': 'Fixed trials; stability not evaluated',
    '固定試行数（分布の確認）': 'Fixed trials (inspect distribution)',
    '実試行数 {0} / 有効 {1} / 非有限 {2} / 独立試行群 {3} / 試行群の大きさ {4}':
        'Trials {0} / Finite {1} / Non-finite {2} / Independent batches {3} / Batch size {4}',
    '推定値': 'Estimate',
    '数値を直接指定': 'Specify numerical tolerance',
    '数値的に安定': 'Numerically stabilized',
    '数値許容差は正の有限の数値を指定してください。': 'Enter a positive finite numerical tolerance.',
    '最短包含区間': 'Shortest coverage interval',
    '有効自由度が未評価・GUM区間を計算できません': 'Effective df unavailable; GUM interval cannot be calculated',
    '検証に使う区間': 'Validation interval',
    '検証結果': 'Validation result',
    '検証結果は記録した入力条件・包含確率・区間・許容差に対して適用します。':
        'Validation applies to the recorded inputs, coverage probability, interval and tolerance.',
    '正の数値・出力量と同じ単位（例：0.005）': 'Positive value in the output unit (e.g. 0.005)',
    '比較許容差 δ': 'Comparison tolerance δ',
    '比較許容差の設定': 'Comparison tolerance setting',
    '比較許容差を直接指定（出力量と同じ単位）': 'Comparison tolerance specified directly (in the output unit)',
    '直接指定の許容差 δ': 'Explicit tolerance δ',
    '統計的な入力元は多変量正規近似。その他の相関入力はガウシアンコピュラを使用。':
        'Linked statistical inputs use a multivariate normal approximation. Other correlated inputs use a Gaussian copula.',
    '自動：uの有効数字1桁': 'Automatic: 1 significant digit in u',
    '自動：uの有効数字2桁': 'Automatic: 2 significant digits in u',
    '計算条件の識別値：{0}': 'Calculation input fingerprint: {0}',
    '許容差はMCの標準不確かさの有効数字{0}桁から自動設定':
        'Tolerance derived automatically from {0} significant digits in the MC standard uncertainty',
    '許容差を自動設定できません。正の数値許容差を直接指定してください。':
        'Automatic tolerance is unavailable. Specify a positive numerical tolerance.',
    '許容差以内': 'Within tolerance',
    '許容差超過': 'Outside tolerance',
    '試行上限に到達・MC未安定': 'Trial limit reached; MC not stabilized',
    '試行数 {0} / 上限 {1}': 'Trials {0} / Limit {1}',
    '試行数（適応計算では上限）': 'Trials (limit for adaptive calculation)',
    '試行方法': 'Trial method',
    '試行群平均の標準誤差の2倍（推定値 / u / 下限 / 上限）：{0}':
        'Twice the standard error of batch means (estimate / u / lower / upper): {0}',
    '適応計算（JCGM 101）': 'Adaptive calculation (JCGM 101)',
    '非有限の計算結果あり・検証不可': 'Non-finite model outputs; validation unavailable',
    '項目': 'Item',
    '非正規分布の相関入力・同時分布の整合性が未確認': 'Correlated non-normal inputs; joint-distribution consistency unverified',
    '非正規分布の相関入力では、指定相関と生成後の相関の一致を保証していないため検証を保留します。':
        'Validation is pending for correlated non-normal inputs because the specified correlation is not guaranteed after the marginal transforms.',
}
