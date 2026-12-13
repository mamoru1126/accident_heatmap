# accident_heatmap

大阪府の交通事故（人身事故）の多発エリアを地図上にヒートマップ表示する。

公開ページ: https://mamoru1126.github.io/accident_heatmap/

## 仕組み

1. GitHub Actions（`.github/workflows/heatmap.yml`）が警察庁「交通事故統計情報のオープンデータ」の本票CSVをダウンロード
2. `accident_heatmap.py` で大阪府分（都道府県コード 62）を抜き出し、緯度経度（度分秒）を10進度に変換
3. Leaflet + leaflet.heat の単体HTML `index.html` を生成して master に commit
4. GitHub Pages（master の root）で公開

ページ上で、年・府県・事故の種類（死亡のみ）・時間帯・曜日・ぼかし半径を切り替えられる。

### 分析ページ（analysis.html）

https://mamoru1126.github.io/accident_heatmap/analysis.html

- 多発地点ランキング：半径30m以内に事故が集中している場所の上位40（地図・ストリートビューリンク付き）
- 路線ランキング：国道・府道・高速などの路線別件数の上位25（地図で事故地点を表示）
- 曜日×時間帯：1日あたり平均件数のヒートマップ（全体・歩行者・自転車・死亡事故）、時間帯別の死亡率
- 年・月の推移：年ごとの件数と前年比、月ごとの1日あたり平均件数の折れ線
  - 年末の事故の一部は翌年のデータに遅れて入る（前年分の実績で約900件、大半が12月）ため、最新年の11〜12月は未確定として点線表示し、増減は1〜10月どうしで比べる

`extract_subset.py` で対象府県分だけを `processed/honhyo_subset.csv.gz` に抜き出し、`analyze.py` + `analysis_template.html` でページを生成する。府県道・市道の路線名はコード表に無いためコードのまま表示している。

## 地図

地図は Google Maps JavaScript API、ヒートマップや点の描画は deck.gl（`GoogleMapsOverlay`）を使う。
（Google Maps の HeatmapLayer は 2026年5月で提供終了のため使っていない）

API キーはリポジトリの Secret `GOOGLE_MAPS_API_KEY` に登録し、ビルド時に HTML へ埋め込む。
公開ページに載る値なので、Google Cloud コンソールで次の制限を必ずかけること。

- アプリケーションの制限：ウェブサイト → `https://mamoru1126.github.io/*`
- API の制限：Maps JavaScript API のみ

## 更新

- 手動: Actions タブ → accident-heatmap → Run workflow
- 自動: 毎月1日に実行（元データは年1回更新）

対象年・府県はワークフローの `YEARS` / `PREFS` で変更する。

| コード | 府県 |
|---|---|
| 60 | 滋賀 |
| 61 | 京都 |
| 62 | 大阪 |
| 63 | 兵庫 |
| 64 | 奈良 |
| 65 | 和歌山 |

## 手元で動かす

```
curl -O https://www.npa.go.jp/publications/statistics/koutsuu/opendata/2025/honhyo_2025.csv
```
```
export GOOGLE_MAPS_API_KEY=あなたのキー
```
```
python3 accident_heatmap.py honhyo_2025.csv --out index.html
```

標準ライブラリのみで動く（pip install 不要）。

## 出典

警察庁「交通事故統計情報のオープンデータ」を加工して作成。
https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html
