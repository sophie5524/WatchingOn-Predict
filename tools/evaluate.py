"""리드타임·오탐률 평가 (프로젝트 핵심 성과 지표)
python evaluate.py --csv detection_1.csv --labels labels.csv
- 리드타임: 경보(위험도≥임계)가 '장애(failure)' 시작보다 몇 초 앞섰는가 (음수 = 늦게 울림)
- 오탐률: 정상(normal) 구간 측정 중 경보 비율
여러 임계치로 돌려 '평균 리드타임 vs 오탐률' 표를 출력 → 발표 임계치 근거
"""
import argparse
import numpy as np
from build_rep_errors import load, runs

ap = argparse.ArgumentParser()
ap.add_argument("--csv", nargs="+", required=True); ap.add_argument("--labels", required=True)
a = ap.parse_args()
rows = sorted(sum((load(p) for p in a.csv), []), key=lambda r: r["t"])
for r in rows:
    r["risk"] = float(r["risk"]) if r["risk"] not in ("", "None") else None
R = runs(a.labels)
print(f"{'임계치':>6} | {'평균 리드타임(초)':>16} | {'탐지율':>6} | {'오탐률':>6}")
for thr in (50, 60, 70, 80, 90):
    leads, fa, normal_n = [], 0, 0
    for (sc, run), ph in R.items():
        if not {"normal", "precursor", "failure", "cooldown"} <= ph.keys():
            continue
        for r in rows:
            if ph["normal"] <= r["t"] < ph["precursor"] and r["risk"] is not None:
                normal_n += 1; fa += r["risk"] >= thr
        hit = next((r for r in rows if ph["precursor"] <= r["t"] <= ph["cooldown"] and (r["risk"] or 0) >= thr), None)
        if hit:
            leads.append((ph["failure"] - hit["t"]).total_seconds())
    n = sum(1 for ph in R.values() if "failure" in ph)
    print(f"{thr:>6} | {np.mean(leads) if leads else float('nan'):>16.1f} | {len(leads)}/{n:<4} | {fa / max(normal_n, 1):>6.1%}")
