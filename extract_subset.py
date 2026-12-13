#!/usr/bin/env python3
"""
本票CSV（全国・年ごと）から指定府県の行だけを抜き出し、
UTF-8 の gzip CSV 1本にまとめる（全項目を保持、年で列が違っても和集合で揃える）。

    python3 extract_subset.py data/honhyo_*.csv --pref 62 --out processed/honhyo_osaka.csv.gz
"""
import argparse
import csv
import gzip
import io
import sys
import unicodedata
from pathlib import Path


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return "".join(s.split())


def open_csv(path: Path):
    for enc in ("cp932", "utf-8-sig"):
        try:
            f = open(path, encoding=enc, newline="")
            f.read(1 << 20)
            f.seek(0)
            return f
        except UnicodeDecodeError:
            f.close()
    sys.exit(f"文字コードを判定できへん: {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="+")
    ap.add_argument("--pref", nargs="+", default=["62"])
    ap.add_argument("--out", default="processed/honhyo_osaka.csv.gz")
    args = ap.parse_args()
    prefs = {str(int(p)) for p in args.pref}

    rows, cols = [], []
    for path in sorted(args.csv):
        with open_csv(Path(path)) as f:
            reader = csv.reader(f)
            header = [norm(h) for h in next(reader)]
            for h in header:
                if h not in cols:
                    cols.append(h)
            ip = header.index("都道府県コード")
            n = 0
            for r in reader:
                if r[ip].strip().lstrip("0") in prefs:
                    rows.append(dict(zip(header, (v.strip() for v in r))))
                    n += 1
            print(f"{path}: {n} 行")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # mtime=0 で中身が同じなら毎回同じバイト列になる（無駄な commit を防ぐ）
    with gzip.GzipFile(out, "wb", mtime=0) as gz, io.TextIOWrapper(gz, encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, restval="")
        w.writeheader()
        w.writerows(rows)
    print(f"→ {out}: {len(rows)} 行 / {len(cols)} 列")


if __name__ == "__main__":
    main()
