# fsi/ — 羽根の弾性と流体構造連成(FSI)の検討

羽根の弾性(先端に 1 gf を加えると約 0.5 mm たわむ)が、回転中の推力にどれだけ効くかを調べました。
進め方は 3 つです。手元の梁+BEMT で見積もる、理究(GB200)で CFD と連成する方法を検討する、ねじり剛性を測る手順を用意する。
2026-12-02 に Claude Code と行いました。**数値はすべて見積もりです。** ねじり剛性はまだ測っていません。

## わかったこと

- 曲げはほぼ効きません。全速での先端のたわみは 0.05〜0.09 mm で、遠心力の張力が静止時の半分ほどに抑えます。
- 効くとすればねじれです。遠心ねじりモーメントが羽根を平らにする向きに働き、その大きさは空力モーメントの 15〜25 倍です。
  全速で先端のピッチは −1.0〜−3.5°、推力は −7〜−25 % と見積もられます。幅が広いのは、ねじり剛性が決まっていないためです。
- ねじり剛性を測れば、FSI を理究で行う必要があるかどうかを判断できます。詳しくは [`FSI_PLAN.md`](FSI_PLAN.md) を見てください。

## ファイル

| ファイル | 内容 |
|---|---|
| [`FSI_PLAN.md`](FSI_PLAN.md) | 検討の報告。結論、理究に残っていた CFD、手元の見積もり、連成の方式、手順と費用 |
| [`TORSION_TEST.md`](TORSION_TEST.md) | 1 円玉をつるして、羽根のねじり剛性と弾性軸を測る手順 |
| [`aeroelastic_estimate.py`](aeroelastic_estimate.py) | 静的空力弾性の見積もり。片持ち梁(遠心力による硬化を含む)とツインの BEMT を、収束するまで反復します。結果は [`fsi_estimate.json`](fsi_estimate.json) |
| [`torsion_analysis.py`](torsion_analysis.py) | ねじり試験の写真から読んだ点の座標(形式は [`torsion_points_template.csv`](torsion_points_template.csv))から、ねじり剛性と弾性軸を求め、全速のねじれを予測します |
| [`export_deformation.py`](export_deformation.py) | ビューア用のデータ [`viewer/deformation.json`](viewer/deformation.json) を書き出します。内容は、厚さ 3 通り × ねじり剛性 2 通りについて、0〜3200 rpm と静止試験での半径ごとのたわみとねじれです |
| [`viewer/index.html`](viewer/index.html) | 変形の 3D 表示とグラフ。回転数・厚さ・ねじり剛性・誇張の倍率を切り替えられます |

## 動かし方

Python 3 と numpy が要ります。ツインの `twin/bemt.py` と `twin/params.json` を読みます。

```bash
python3 fsi/aeroelastic_estimate.py
```

```bash
python3 fsi/torsion_analysis.py --selftest
```

```bash
python3 fsi/export_deformation.py
```

ねじり試験の解析は次のとおりです(縮尺は、指針の 2 点のピクセル距離 ÷ 20)。

```bash
python3 fsi/torsion_analysis.py points.csv --px-per-mm 縮尺 --t-mm 厚さ --rho 密度
```

ビューアは `deformation.json` を読み込むので、ファイルを直接開かずに、簡易サーバを立てて http://localhost:8000/ を開きます。

```bash
cd fsi/viewer && python3 -m http.server 8000
```
