# 1 V・5 V・10 Vの電圧比較

[voltage_comparison.cutp](projects/voltage_comparison.cutp)がToolで開くプロジェクトです。利用者指定のモデルとレンジ別仕様を使用しています。5回の観測列は動作確認用の仮データです。

分解能補正は表示刻みの±1/2、REFの安定性は仕様の±限界を半値幅として、矩形分布で評価します。各補正の中心値は0です。reading項にはREFの5観測の平均の絶対値を使います。

| 測定点 | REFレンジ | DUTレンジ | DUT分解能の半値幅 | REF分解能の半値幅 | REF安定性の半値幅 |
|---|---|---|---|---|---|
| 1 V | 1 V | 5 V | 0.00005 V | 0.000005 V | 0.0001200002 V |
| 5 V | 10 V | 5 V | 0.00005 V | 0.00005 V | 0.0006 V |
| 10 V | 10 V | 50 V | 0.0005 V | 0.00005 V | 0.000700002 V |

分解能の半値幅は`resolution / 2`で計算し、resolutionへ各点の分解能を手入力します。安定性の半値幅は`a * abs(reading) * 1e-6 + b * range * 1e-6`で計算します。

| 引数 | 取得方法 | 設定値 |
|---|---|---|
| a | 全点共通の数値 | 20 ppm |
| b | 校正点ごとの数値 | 100、50、50 ppm |
| reading | 量の各点の中心値 | V_refIndcatingの観測平均 |
| range | 校正点ごとの数値 | 1、10、10 V |

DUTレンジは測定条件として記録し、分解能補正には各点のresolutionを使用します。引数の取得方法と数値は、各量の「参照式を設定」で確認・編集できます。

Type Aは5観測から評価し、Type Bの自由度は無限大、入力量間は無相関と仮定します。包含係数はNITE 指針で評価し、全点でk=2です。独立な平均・分散計算との一致、および保存・再読込後の結果一致は`tmp/example-verification/voltage_comparison/verification.json`に記録しています。

再生成：リポジトリ直下で`.\venv\Scripts\python.exe -m examples.verification.voltage_comparison.build_sample`を実行します。

レポートタブの「校正証明書」からHTMLを出力できます。結果表には公称測定点、DUTレンジ、DUT−REFの電圧差、拡張不確かさ、包含係数*k*を掲載します。REFレンジは計算条件としてプロジェクトに保持し、証明書の結果表へは掲載していません。

証明書情報と観測値は架空です。
