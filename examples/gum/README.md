# GUM附属書Hのサンプル

出典と利用条件は [共通のNOTICE](../NOTICE.md)を参照。原本PDFはローカル参照用であり、公開・配布対象には含めない。

[JCGM 100:2008の附属書H](https://www.bipm.org/en/doi/10.59161/jcgm100-2008e)の全6事例を、現行の回帰・測定表の接続機能で試算した。手法の違いを含め8モデル。

各モデルの中心値・不確かさ・有効自由度・包含係数が保存・再読込で変わらないことを確認した。

- [確認内容と未対応事項](../docs/gum/workflow-results.md)
- [原典との不一致の調査・独立検算](../docs/numerical-discrepancies.md)
- [入力元接続の操作方法](../../docs/uncertainty-workflow-usage.md)

| フォルダ | 内容 |
|---|---|
| [projects](projects/) | Toolの「ファイル → 開く」で読み込む現行モデル |
| [出典の記録](../docs/gum/sources.md) | 出典情報 |
| [docs](../docs/gum/) | 採用条件と残る改良課題 |

H.2のR・X・Zは三角関数を含む原式で計算可能。H.3は回帰予測を接続して自由度9を保持する。H.1の二次伝播、H.5のANOVA、未提示の自由度の評価は未対応として残す。

```powershell
.\venv\Scripts\python.exe -m examples.verification.gum.verify_workflow
```

検証記録は `tmp/example-verification/gum/` に出力する。MCは自動実行しない。
