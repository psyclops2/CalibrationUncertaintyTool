# サンプルの生成と検証

このフォルダーには、計算サンプルの生成・検証スクリプトを置いています。アプリで開くプロジェクトは [サンプル一覧](../README.md) から選べます。

リポジトリ直下で次を実行すると、既存のプロジェクトの単位、埋め込み画像、外部参照などを確認できます。

```powershell
.\venv\Scripts\python.exe -m examples.verification.rebuild --check-only
```

`--check-only` を外すと、サンプルの入力定義から `.cutp` を再生成し、独立計算との照合を実行します。再生成は同じ場所にある `.cutp` を上書きし、検算記録は `tmp/example-verification/` に出力します。レポートの生成は検証中にメモリー上で確認します。

単位と次元だけを調べるには、次を実行します。

```powershell
.\venv\Scripts\python.exe -m examples.verification.check_units
```
