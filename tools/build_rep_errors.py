"""탐지 CSV + labels.csv → 대표오류 '실측' 그래프값(15개) JSON
python build_rep_errors.py --csv detection_1.csv --labels labels.csv --out rep_errors_measured.json
→ backend 에서: python -m app.load_rep_errors ../tools/rep_errors_measured.json
"""
import argparse, csv, json
from datetime import datetime
import numpy as np

NAME = {"cpu": ("CPU 과부하", "cpu"), "mem": ("메모리 누수", "mem"), "disk": ("디스크 포화", "disk"), "net": ("네트워크 이상", "net")}


def load(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    for r in rows:
        r["t"] = datetime.fromisoformat(r["ts_utc"].replace("Z", ""))
        r["net"] = float(r["sent_bps"]) + float(r["recv_bps"])
        for k in ("cpu", "mem", "disk"):
            r[k] = float(r[k])
    return rows


def runs(labels):
    out = {}
    for l in csv.DictReader(open(labels, encoding="utf-8")):
        out.setdefault((l["scenario"], l["run"]), {})[l["phase"]] = datetime.fromisoformat(l["ts_utc"])
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", nargs="+", required=True); ap.add_argument("--labels", required=True)
    ap.add_argument("--out", default="rep_errors_measured.json"); ap.add_argument("--points", type=int, default=15)
    a = ap.parse_args()
    rows = sorted(sum((load(p) for p in a.csv), []), key=lambda r: r["t"])
    curves = {}
    for (sc, _), ph in runs(a.labels).items():
        if not {"precursor", "cooldown"} <= ph.keys():
            continue
        name, col = NAME[sc]
        seg = [r[col] for r in rows if ph["precursor"] <= r["t"] <= ph["cooldown"]]
        if len(seg) < a.points:
            continue
        v = np.array(seg)
        if col == "net":                                   # 네트워크는 구간 최대 대비 %
            v = v / max(v.max(), 1) * 100
        idx = np.linspace(0, len(v) - 1, a.points)
        curves.setdefault(sc, []).append(np.interp(idx, np.arange(len(v)), v))
    out = [{"name": NAME[sc][0], "values": [round(float(x), 1) for x in np.mean(cs, 0)], "runs": len(cs)}
           for sc, cs in curves.items()]
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False))
