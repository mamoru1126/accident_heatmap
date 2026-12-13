#!/usr/bin/env python3
"""
抽出済みの本票データ（extract_subset.py の出力）から解析ページを作る。

- 路線別ランキング（国道・府道・高速など）と、その路線の事故地点を地図表示
- 多発地点ランキング（半径30m以内に事故が集中している場所）
- 曜日×時間帯の分析（1日あたり平均件数、死亡事故の割合）

    python3 analyze.py processed/honhyo_subset.csv.gz --codebook processed/codebook.xlsx --out analysis.html
"""
import argparse
import datetime as dt
import json
import os
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import openpyxl
from scipy.spatial import cKDTree

WD_LABELS = ["月", "火", "水", "木", "金", "土", "日"]
HOTSPOT_RADIUS_M = 30      # この半径に入る事故を「同じ地点」とみなす
HOTSPOT_SEPARATION_M = 120  # ランキングで近すぎる地点を重複させない距離
N_ROUTES = 25
N_HOTSPOTS = 40

SHAPE = {"01": "交差点", "31": "交差点", "07": "交差点付近", "37": "交差点付近",
         "11": "トンネル", "12": "橋", "13": "カーブ", "14": "単路",
         "21": "踏切", "22": "踏切", "23": "踏切", "00": "一般交通の場所"}


def dms(s: str, deg_digits: int) -> float:
    s = s.zfill(deg_digits + 7)
    return int(s[:deg_digits]) + int(s[deg_digits:deg_digits + 2]) / 60 + int(s[deg_digits + 2:]) / 3600000


def load_codebook(path):
    wb = openpyxl.load_workbook(path, read_only=True)
    police, express = {}, {}
    for r in wb["警察署等"].iter_rows(values_only=True):
        if r and r[1] and r[2] and r[4] and str(r[1]).isdigit():
            police[(str(int(r[1])), str(r[2]).zfill(3))] = str(r[4]).strip()
    for r in wb["路線 (高速)"].iter_rows(values_only=True):
        if r and isinstance(r[1], int) and isinstance(r[2], int) and r[4]:
            name = re.sub(r"[\s　]*(上り|下り)$", "", str(r[4])).replace("　", " ")
            express[(str(r[1]), str(r[2]).zfill(4))] = name
    return police, express


def route_label(r4: str, pref: str, express: dict) -> tuple[str, str]:
    """(表示名, 種別) を返す。同じ表示名は同じ路線として集計する"""
    n = int(r4)
    if 1 <= n <= 999:
        return f"国道{n}号", "国道"
    if 4000 <= n <= 5999:
        name = express.get((pref, r4))
        return (name or f"高速・専用道（コード{r4}）"), "高速・専用道"
    if 1000 <= n <= 1499:
        return f"主要地方道（府県道）コード{r4}", "府県道"
    if 1500 <= n <= 1999:
        return f"主要地方道（市道）コード{r4}", "市道"
    if 2000 <= n <= 2999:
        return f"一般府県道 コード{r4}", "府県道"
    if 3000 <= n <= 3999:
        return ("市町村道（一括）" if n == 3099 else f"市町村道 コード{r4}"), "市町村道"
    return "その他の道路", "その他"


def prepare(path, police, express):
    df = pd.read_csv(path, dtype=str).fillna("")
    out = pd.DataFrame()
    out["lat"] = df["地点緯度(北緯)"].map(lambda s: dms(s, 2))
    out["lon"] = df["地点経度(東経)"].map(lambda s: dms(s, 3))
    out["year"] = df["発生日時年"].astype(int)
    out["date"] = pd.to_datetime(dict(year=out["year"], month=df["発生日時月"].astype(int), day=df["発生日時日"].astype(int)))
    out["hour"] = df["発生日時時"].astype(int)
    out["wd"] = out["date"].dt.weekday  # 0=月
    out["fatal"] = (df["事故内容"] == "1").astype(int)
    pa, pb = df["当事者種別(当事者A)"], df["当事者種別(当事者B)"]
    out["ped"] = ((df["事故類型"] == "01") | (pa == "61") | (pb == "61")).astype(int)
    out["bike"] = (pa.isin(["51", "52"]) | pb.isin(["51", "52"])).astype(int)
    out["shape"] = df["道路形状"].map(lambda c: SHAPE.get(c.zfill(2), "その他"))
    pref = df["都道府県コード"].str.lstrip("0")
    out["police"] = [police.get((p, s.zfill(3)), "") for p, s in zip(pref, df["警察署等コード"])]
    r4 = df["路線コード"].str.zfill(5).str[:4]
    labels = [route_label(c, p, express) for c, p in zip(r4, pref)]
    out["route"] = [l[0] for l in labels]
    out["rtype"] = [l[1] for l in labels]
    # 各年のファイルには前年以前に発生した事故が少し混ざるので、件数の少ない年は落とす
    yc = out["year"].value_counts()
    keep = yc[yc >= yc.max() * 0.2].index
    dropped = int((~out["year"].isin(keep)).sum())
    if dropped:
        print(f"発生年が対象外の事故 {dropped} 件を除外（{sorted(set(yc.index) - set(keep))}年）")
    # 対象期間の前年に発生して翌年ファイルに入った件数（月別）＝「遅れて計上される量」の実績
    prev = out[out["year"] == min(keep) - 1]
    late = np.bincount(prev["date"].dt.month - 1, minlength=12).tolist()
    res = out[out["year"].isin(keep)].reset_index(drop=True)
    res.attrs["late_by_month"] = late
    return res


def day_counts(d: pd.DataFrame) -> np.ndarray:
    """期間中の各曜日の日数"""
    days = pd.date_range(d["date"].min().replace(month=1, day=1), d["date"].max().replace(month=12, day=31))
    return np.bincount(days.weekday, minlength=7)


def matrix(d: pd.DataFrame, mask=None) -> list:
    s = d if mask is None else d[mask]
    m = np.zeros((7, 24), dtype=int)
    np.add.at(m, (s["wd"].values, s["hour"].values), 1)
    return m.tolist()


def hotspots(d: pd.DataFrame):
    lat0 = np.radians(d["lat"].mean())
    xy = np.c_[d["lon"].values * 111320 * np.cos(lat0), d["lat"].values * 110540]
    tree = cKDTree(xy)
    neigh = tree.query_ball_point(xy, HOTSPOT_RADIUS_M)
    counts = np.array([len(n) for n in neigh])
    order = np.argsort(-counts, kind="stable")
    chosen, taken = [], np.zeros(len(d), bool)
    centers = []
    for i in order:
        if len(chosen) >= N_HOTSPOTS:
            break
        if taken[i]:
            continue
        c = xy[neigh[i]].mean(axis=0)
        if any(np.hypot(*(c - cc)) < HOTSPOT_SEPARATION_M for cc in centers):
            taken[i] = True
            continue
        members = d.iloc[neigh[i]]
        taken[neigh[i]] = True
        centers.append(c)
        top_route = Counter(members["route"]).most_common(2)
        routes = [r for r, _ in top_route if r not in ("市町村道（一括）", "その他の道路")]
        chosen.append({
            "lat": round(float(members["lat"].mean()), 5),
            "lon": round(float(members["lon"].mean()), 5),
            "n": int(len(members)),
            "fatal": int(members["fatal"].sum()),
            "ped": int(members["ped"].sum()),
            "bike": int(members["bike"].sum()),
            "police": Counter(members["police"]).most_common(1)[0][0],
            "routes": routes or ["市町村道など"],
            "shape": Counter(members["shape"]).most_common(1)[0][0],
            "hours": np.bincount(members["hour"], minlength=24).tolist(),
            "wds": np.bincount(members["wd"], minlength=7).tolist(),
        })
    return chosen


def build(d: pd.DataFrame):
    years = sorted(d["year"].unique().tolist())
    ny = len(years)
    res = {"years": years, "total": int(len(d)), "fatal": int(d["fatal"].sum()),
           "daycount": day_counts(d).tolist(), "wd_labels": WD_LABELS}

    # 年・月の推移（カテゴリ別、年ごとに12か月の件数）
    month = d["date"].dt.month.values - 1
    def monthly(mask):
        return {str(y): np.bincount(month[(d["year"].values == y) & mask], minlength=12).tolist() for y in years}
    allm = np.ones(len(d), bool)
    res["monthly"] = {"all": monthly(allm), "fatal": monthly(d["fatal"].values == 1),
                      "ped": monthly(d["ped"].values == 1), "bike": monthly(d["bike"].values == 1)}
    res["mdays"] = {str(y): [pd.Period(f"{y}-{m:02d}").days_in_month for m in range(1, 13)] for y in years}
    res["late_by_month"] = d.attrs.get("late_by_month", [0] * 12)

    # 曜日×時間帯
    res["matrix"] = {
        "all": matrix(d), "fatal": matrix(d, d["fatal"] == 1),
        "ped": matrix(d, d["ped"] == 1), "bike": matrix(d, d["bike"] == 1),
    }

    # 路線ランキング（市町村道一括・その他は名前で場所が特定できないので除外）
    rt = d.groupby("route").agg(n=("lat", "size"), fatal=("fatal", "sum"), ped=("ped", "sum"),
                                bike=("bike", "sum"), rtype=("rtype", "first"))
    excluded = rt.loc[rt.index.isin(["市町村道（一括）", "その他の道路"]), "n"].to_dict()
    rt = rt.drop(index=list(excluded), errors="ignore").sort_values("n", ascending=False).head(N_ROUTES)
    routes = []
    for name, r in rt.iterrows():
        s = d[d["route"] == name]
        pts = s[["lat", "lon", "fatal"]].round(5).values.tolist()
        routes.append({
            "name": name, "type": r["rtype"], "n": int(r["n"]), "per_year": round(r["n"] / ny, 1),
            "fatal": int(r["fatal"]), "ped": int(r["ped"]), "bike": int(r["bike"]),
            "hours": np.bincount(s["hour"], minlength=24).tolist(),
            "wds": np.bincount(s["wd"], minlength=7).tolist(),
            "pts": [[p[0], p[1], int(p[2])] for p in pts],
        })
    res["routes"] = routes
    res["excluded"] = {k: int(v) for k, v in excluded.items()}
    res["hotspots"] = hotspots(d)
    res["radius_m"] = HOTSPOT_RADIUS_M
    res["center"] = [round(float(d["lat"].mean()), 4), round(float(d["lon"].mean()), 4)]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--codebook", required=True)
    ap.add_argument("--out", default="analysis.html")
    ap.add_argument("--template", default=str(Path(__file__).with_name("analysis_template.html")))
    args = ap.parse_args()

    key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if not key:
        raise SystemExit("環境変数 GOOGLE_MAPS_API_KEY が空。Google Maps の API キーを設定してな")

    police, express = load_codebook(args.codebook)
    d = prepare(args.csv, police, express)
    res = build(d)
    html = Path(args.template).read_text(encoding="utf-8")
    html = html.replace("__GMAPS_KEY__", key)
    html = html.replace("__DATA__", json.dumps(res, ensure_ascii=False, separators=(",", ":")))
    Path(args.out).write_text(html, encoding="utf-8")
    print(f"→ {args.out}: 事故 {res['total']} 件, 路線 {len(res['routes'])}, 多発地点 {len(res['hotspots'])}")


if __name__ == "__main__":
    main()
