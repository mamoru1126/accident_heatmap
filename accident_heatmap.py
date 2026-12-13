#!/usr/bin/env python3
"""
警察庁「交通事故統計情報のオープンデータ」本票CSVから、
事故多発エリアのヒートマップ（単体HTML）を作るスクリプト。

使い方:
    python3 accident_heatmap.py honhyo_2024.csv honhyo_2025.csv
    python3 accident_heatmap.py honhyo_2025.csv --pref 62 63 --out kinki.html

都道府県コード（警察本部コード）:
    60 滋賀 / 61 京都 / 62 大阪 / 63 兵庫 / 64 奈良 / 65 和歌山

標準ライブラリだけで動く（pip install 不要）。
"""
import argparse
import csv
import datetime
import json
import os
import sys
import unicodedata
from pathlib import Path

PREF_NAMES = {60: "滋賀", 61: "京都", 62: "大阪", 63: "兵庫", 64: "奈良", 65: "和歌山"}

# 正規化後の項目名（空白除去・NFKC）で探す
COLS = {
    "pref": "都道府県コード",
    "kind": "事故内容",
    "dead": "死者数",
    "injured": "負傷者数",
    "year": "発生日時年",
    "month": "発生日時月",
    "day": "発生日時日",
    "hour": "発生日時時",
    "lat": "地点緯度(北緯)",
    "lon": "地点経度(東経)",
}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return "".join(s.split())


def dms_to_deg(s: str, deg_digits: int) -> float | None:
    """'ddmmss.sss' 形式の固定長文字列（小数点なし）を10進度に変換"""
    s = s.strip()
    if not s.isdigit() or int(s) == 0:
        return None
    d = int(s[:deg_digits])
    m = int(s[deg_digits:deg_digits + 2])
    sec = int(s[deg_digits + 2:]) / 1000.0
    return d + m / 60.0 + sec / 3600.0


def open_csv(path: Path):
    for enc in ("cp932", "utf-8-sig"):
        try:
            f = open(path, encoding=enc, newline="")
            f.readline()
            f.seek(0)
            return f
        except UnicodeDecodeError:
            f.close()
    sys.exit(f"文字コードを判定できへん: {path}")


def load(paths, prefs):
    rows = []
    for path in paths:
        with open_csv(Path(path)) as f:
            reader = csv.reader(f)
            header = [norm(h) for h in next(reader)]
            idx = {}
            for key, name in COLS.items():
                if name not in header:
                    sys.exit(f"{path}: 項目「{name}」が見つからへん。ヘッダ: {header[:10]}...")
                idx[key] = header.index(name)

            n_all = n_skip = 0
            for r in reader:
                try:
                    pref = int(r[idx["pref"]])
                except ValueError:
                    continue
                if pref not in prefs:
                    continue
                n_all += 1
                lat = dms_to_deg(r[idx["lat"]], 2)
                lon = dms_to_deg(r[idx["lon"]], 3)
                if lat is None or lon is None:
                    n_skip += 1
                    continue
                try:
                    y, mo, d = int(r[idx["year"]]), int(r[idx["month"]]), int(r[idx["day"]])
                    hour = int(r[idx["hour"]])
                    wd = datetime.date(y, mo, d).weekday()  # 0=月 ... 6=日
                except ValueError:
                    n_skip += 1
                    continue
                fatal = 1 if r[idx["kind"]].strip() == "1" else 0
                rows.append([round(lat, 5), round(lon, 5), y, mo, hour, wd, fatal, pref])
            print(f"{path}: 対象 {n_all} 件（座標・日時なしで除外 {n_skip} 件）")
    # 各年のファイルには前年以前の発生分が少し混ざるので、件数の少ない年は落とす
    yc = {}
    for r in rows:
        yc[r[2]] = yc.get(r[2], 0) + 1
    keep = {y for y, c in yc.items() if c >= max(yc.values()) * 0.2}
    if len(keep) < len(yc):
        print(f"発生年が {sorted(set(yc) - keep)} の事故を除外")
    return [r for r in rows if r[2] in keep]


HTML = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  html, body { margin: 0; height: 100%; font-family: system-ui, -apple-system, "Hiragino Sans", sans-serif; }
  #map { position: absolute; inset: 0; }
  #panel {
    position: absolute; top: 10px; right: 10px; z-index: 1000; width: 250px;
    background: rgba(255,255,255,.95); border-radius: 10px; padding: 12px 14px;
    box-shadow: 0 2px 10px rgba(0,0,0,.2); font-size: 13px; max-height: calc(100% - 40px); overflow: auto;
  }
  #panel h1 { font-size: 15px; margin: 0 0 4px; }
  #panel .count { font-size: 22px; font-weight: 700; margin: 2px 0 8px; }
  #panel fieldset { border: 0; padding: 0; margin: 0 0 10px; }
  #panel legend { font-weight: 600; margin-bottom: 3px; }
  #panel label { display: inline-block; margin-right: 8px; white-space: nowrap; }
  #panel input[type=range] { width: 100%; }
  #toggle { display: none; }
  .src { color: #666; font-size: 11px; margin-top: 6px; }
  @media (max-width: 600px) {
    #panel { left: 10px; right: 10px; width: auto; top: auto; bottom: 20px; max-height: 45%; }
    #panel.collapsed > :not(.head) { display: none; }
    #toggle { display: inline-block; float: right; }
  }
</style>
</head>
<body>
<div id="map"></div>
<div id="panel">
  <div class="head">
    <button id="toggle">▼</button>
    <h1>__TITLE__</h1>
    <div class="count"><span id="count">0</span> 件</div>
  </div>
  <fieldset id="years"><legend>年</legend></fieldset>
  <fieldset id="prefs"><legend>府県</legend></fieldset>
  <fieldset>
    <legend>事故の種類</legend>
    <label><input type="radio" name="kind" value="all" checked> すべて</label>
    <label><input type="radio" name="kind" value="fatal"> 死亡事故のみ</label>
  </fieldset>
  <fieldset>
    <legend>時間帯 <span id="hourLabel"></span></legend>
    <input type="range" id="hourFrom" min="0" max="23" value="0">
    <input type="range" id="hourTo" min="0" max="23" value="23">
  </fieldset>
  <fieldset id="wdays"><legend>曜日</legend></fieldset>
  <fieldset>
    <legend>ぼかし半径 <span id="radiusLabel"></span></legend>
    <input type="range" id="radius" min="10" max="80" value="30">
  </fieldset>
  <div style="margin-top:8px"><a href="analysis.html">路線・多発地点・曜日×時間帯の分析 →</a></div>
  <div class="src">出典：警察庁「交通事故統計情報のオープンデータ」（人身事故）を加工して作成</div>
</div>

<script src="https://cdn.jsdelivr.net/npm/deck.gl@9/dist.min.js"></script>
<script>
// [lat, lon, year, month, hour, weekday(0=月), fatal, pref]
const DATA = __DATA__;
const PREF_NAMES = __PREFS__;
const WD = ["月","火","水","木","金","土","日"];
const CENTER = __CENTER__;
// 白→黄→橙→赤（deck.gl の HeatmapLayer 用）
const COLORS = [[255,255,178],[254,217,118],[254,178,76],[253,141,60],[240,59,32],[189,0,38]];

let map = null, overlay = null, lastPts = [], lastRadius = 30;

function initMap() {
  map = new google.maps.Map(document.getElementById("map"), {
    center: { lat: CENTER[0], lng: CENTER[1] }, zoom: 11,
    mapTypeControl: false, streetViewControl: false, fullscreenControl: false,
    clickableIcons: false, gestureHandling: "greedy",
    styles: [
      { featureType: "poi", stylers: [{ visibility: "off" }] },
      { featureType: "transit", elementType: "labels.icon", stylers: [{ visibility: "off" }] },
    ],
  });
  overlay = new deck.GoogleMapsOverlay({ layers: [] });
  overlay.setMap(map);
  draw();
}
window.initMap = initMap;

function draw() {
  if (!overlay) return;
  overlay.setProps({ layers: [new deck.HeatmapLayer({
    id: "heat", data: lastPts, getPosition: d => [d[1], d[0]], getWeight: 1,
    radiusPixels: lastRadius, intensity: 1, threshold: 0.05, colorRange: COLORS, opacity: 0.75,
  })] });
}

function checkboxes(id, values, labelFn) {
  const fs = document.getElementById(id);
  values.forEach(v => {
    const l = document.createElement("label");
    l.innerHTML = `<input type="checkbox" value="${v}" checked> ${labelFn(v)}`;
    fs.appendChild(l);
  });
  if (values.length <= 1) fs.style.display = "none";
}
const years = [...new Set(DATA.map(d => d[2]))].sort();
const prefs = [...new Set(DATA.map(d => d[7]))].sort();
checkboxes("years", years, v => v);
checkboxes("prefs", prefs, v => PREF_NAMES[v] || v);
checkboxes("wdays", [0,1,2,3,4,5,6], v => WD[v]);

const checked = id => new Set([...document.querySelectorAll(`#${id} input:checked`)].map(e => +e.value));

function update() {
  const ys = checked("years"), ps = checked("prefs"), ws = checked("wdays");
  const fatalOnly = document.querySelector("input[name=kind]:checked").value === "fatal";
  let h1 = +document.getElementById("hourFrom").value, h2 = +document.getElementById("hourTo").value;
  document.getElementById("hourLabel").textContent = h1 <= h2 ? `${h1}時〜${h2}時台` : `${h1}時〜翌${h2}時台`;
  const inHour = h => h1 <= h2 ? (h >= h1 && h <= h2) : (h >= h1 || h <= h2);
  const r = +document.getElementById("radius").value;
  document.getElementById("radiusLabel").textContent = r + "px";

  const pts = [];
  for (const d of DATA) {
    if (!ys.has(d[2]) || !ps.has(d[7]) || !ws.has(d[5]) || !inHour(d[4])) continue;
    if (fatalOnly && !d[6]) continue;
    pts.push(d);
  }
  lastPts = pts; lastRadius = r;
  draw();
  document.getElementById("count").textContent = pts.length.toLocaleString();
}

document.getElementById("panel").addEventListener("input", update);
document.getElementById("toggle").addEventListener("click", () => {
  const p = document.getElementById("panel");
  p.classList.toggle("collapsed");
  document.getElementById("toggle").textContent = p.classList.contains("collapsed") ? "▲" : "▼";
});
update();
</script>
<script async src="https://maps.googleapis.com/maps/api/js?key=__GMAPS_KEY__&callback=initMap&v=weekly&language=ja&region=JP"></script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="交通事故オープンデータからヒートマップHTMLを作る")
    ap.add_argument("csv", nargs="+", help="本票CSV（honhyo_YYYY.csv）。複数年OK")
    ap.add_argument("--pref", nargs="+", type=int, default=[62], help="都道府県コード（既定: 62=大阪）")
    ap.add_argument("--out", default="accident_heatmap.html", help="出力HTML")
    ap.add_argument("--title", default=None, help="ページタイトル")
    args = ap.parse_args()

    rows = load(args.csv, set(args.pref))
    if not rows:
        sys.exit("対象データが0件。--pref のコードを確認してな")

    lat_c = sum(r[0] for r in rows) / len(rows)
    lon_c = sum(r[1] for r in rows) / len(rows)
    title = args.title or ("・".join(PREF_NAMES.get(p, str(p)) for p in args.pref) + " 交通事故ヒートマップ")

    key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if not key:
        sys.exit("環境変数 GOOGLE_MAPS_API_KEY が空。Google Maps の API キーを設定してな")

    html = (HTML
            .replace("__GMAPS_KEY__", key)
            .replace("__TITLE__", title)
            .replace("__DATA__", json.dumps(rows, separators=(",", ":")))
            .replace("__PREFS__", json.dumps({str(k): v for k, v in PREF_NAMES.items()}, ensure_ascii=False))
            .replace("__CENTER__", json.dumps([round(lat_c, 4), round(lon_c, 4)])))
    Path(args.out).write_text(html, encoding="utf-8")
    print(f"→ {args.out} に {len(rows)} 件を書き出した")


if __name__ == "__main__":
    main()
