"""장애 주입 도구 — 대표오류 실측 데이터 + 리드타임 평가용 라벨 생성 (Windows/Linux 공통, 표준 라이브러리만 사용)

사용 순서
  1) 테스트 PC에서 에이전트 실행 → 웹에서 [탐지시작]
  2) python fault_inject.py --scenario cpu --repeat 3
     (각 회차: 정상 5분 → 전조(약한 부하) 2분 → 장애 5분 → 쿨다운 5분, 시각은 UTC로 labels.csv에 기록)
  3) 웹 [탐지종료] → [저장] → 마이페이지 오류분석 [CSV 내보내기]
  4) python build_rep_errors.py --csv detection_1.csv --labels labels.csv  /  python evaluate.py ...

시나리오: cpu(CPU 과부하) mem(메모리 누수) disk(디스크 포화) net(네트워크 이상)
⚠ disk는 임시 폴더에 파일을 만들고 끝나면 지운다. 여유 공간보다 큰 값을 주지 말 것 (--disk-gb)
"""
import argparse, csv, multiprocessing as mp, os, tempfile, threading, time, urllib.request
from datetime import datetime, timezone

LABELS = "labels.csv"


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def mark(scenario, run, phase):
    new = not os.path.exists(LABELS)
    with open(LABELS, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["scenario", "run", "phase", "ts_utc"])
        w.writerow([scenario, run, phase, utc()])
    print(f"[{utc()} UTC] {scenario}#{run} {phase}", flush=True)


def _burn(stop, duty):
    while not stop.is_set():
        t = time.time()
        while time.time() - t < 0.1 * duty:
            pass
        time.sleep(0.1 * (1 - duty))


def cpu(stop, level):              # level 0~1: 전조 0.4, 장애 1.0
    ev = mp.Event()
    ps = [mp.Process(target=_burn, args=(ev, level), daemon=True) for _ in range(os.cpu_count() or 2)]
    [p.start() for p in ps]
    stop.wait(); ev.set(); [p.join(2) for p in ps]


def mem(stop, level, step_mb=50):  # 계단식으로 계속 쌓기(누수)
    hold = []
    while not stop.is_set():
        hold.append(bytearray(int(step_mb * level) * 1024 * 1024))
        stop.wait(10)
    hold.clear()


def disk(stop, level, gb=5):
    path = os.path.join(tempfile.gettempdir(), "wop_fill.bin")
    chunk = b"\0" * (16 * 1024 * 1024)
    limit = gb * 1024 ** 3 * level
    try:
        with open(path, "wb") as f:
            written = 0
            while not stop.is_set() and written < limit:
                f.write(chunk); f.flush(); written += len(chunk)
                time.sleep(0.5)
            stop.wait()
    finally:
        os.remove(path) if os.path.exists(path) else None


def net(stop, level, url="https://speed.cloudflare.com/__down?bytes=100000000"):
    def pull():
        while not stop.is_set():
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    while not stop.is_set() and r.read(1 << 16):
                        pass
            except Exception:
                stop.wait(2)
    ts = [threading.Thread(target=pull, daemon=True) for _ in range(1 if level < 1 else 4)]
    [t.start() for t in ts]; stop.wait()


FUNCS = {"cpu": cpu, "mem": mem, "disk": disk, "net": net}


def phase(fn, level, minutes, **kw):
    stop = threading.Event()
    t = threading.Thread(target=fn, args=(stop, level), kwargs=kw, daemon=True)
    t.start(); time.sleep(minutes * 60); stop.set(); t.join(30)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=FUNCS, required=True)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--normal", type=float, default=5); ap.add_argument("--pre", type=float, default=2)
    ap.add_argument("--fail", type=float, default=5); ap.add_argument("--cool", type=float, default=5)
    ap.add_argument("--disk-gb", type=float, default=5)
    a = ap.parse_args()
    kw = {"gb": a.disk_gb} if a.scenario == "disk" else {}
    for r in range(1, a.repeat + 1):
        mark(a.scenario, r, "normal"); time.sleep(a.normal * 60)
        mark(a.scenario, r, "precursor"); phase(FUNCS[a.scenario], 0.4, a.pre, **kw)
        mark(a.scenario, r, "failure"); phase(FUNCS[a.scenario], 1.0, a.fail, **kw)
        mark(a.scenario, r, "cooldown"); time.sleep(a.cool * 60)
        mark(a.scenario, r, "end")
    print("완료 → labels.csv")
