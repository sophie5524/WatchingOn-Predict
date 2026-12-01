"""AI 이상탐지 — Isolation Forest (baseline)

흐름: 최근 30개(5분) 윈도우 → 특징 18개 → IF 이상점수 → 정상 점수분포 기준으로 위험도(%) 환산
- 기본 모델: 서버 최초 실행 시 '정상 PC 패턴'을 흉내 낸 합성 데이터로 학습 (실제 정상 데이터로 교체 권장, tools/ 참고)
- 개인 모델: [저장]한 탐지의 정상 구간이 PERSONAL_MIN_HOURS 이상 쌓이면 학습·전환
- 임계치: 오류 커스텀(등록=놓친 이상, 삭제=오탐)으로 분위수를 보정
LSTM-AE로 바꾸려면 score_window()만 같은 시그니처로 교체하면 된다.
"""
import os
import threading
import numpy as np
import joblib
from sklearn.ensemble import IsolationForest
from .config import MODEL_DIR, RISK_ALERT, WINDOW

METRICS = ["cpu", "mem", "swap", "disk", "sent", "recv"]
GROUP = {"cpu": "CPU", "mem": "메모리", "swap": "메모리", "disk": "디스크", "sent": "네트워크", "recv": "네트워크"}
_lock = threading.Lock()
_cache: dict = {}


def to_matrix(rows) -> np.ndarray:
    """rows: dict 또는 Measurement 목록 → (n, 6). 네트워크는 log1p로 스케일 압축"""
    out = []
    for r in rows:
        g = (lambda k: r[k]) if isinstance(r, dict) else (lambda k: getattr(r, k))
        out.append([g("cpu"), g("mem"), g("swap"), g("disk"),
                    np.log1p(max(g("sent_bps"), 0)), np.log1p(max(g("recv_bps"), 0))])
    return np.asarray(out, dtype=float)


def window_features(w: np.ndarray) -> np.ndarray:
    """(30, 6) → 지표별 [평균, 변화량(최근10개 평균-처음10개 평균), 최근 10개 평균] = 18개
    순간 튐(1~2개)에는 둔하고, 지속되는 상승·추세에 민감하게 설계"""
    head, tail = w[:10].mean(0), w[-10:].mean(0)
    return np.concatenate([w.mean(0), tail - head, tail])


def windows_from_matrix(m: np.ndarray, step: int = 3) -> np.ndarray:
    if len(m) < WINDOW:
        return np.empty((0, 18))
    return np.stack([window_features(m[i:i + WINDOW]) for i in range(0, len(m) - WINDOW + 1, step)])


# ---------------- 모델 묶음 ----------------
class Bundle:
    def __init__(self, model, dist, mean, std, lo, hi):
        self.model, self.dist, self.mean, self.std = model, np.asarray(dist), np.asarray(mean), np.asarray(std)
        self.lo, self.hi = np.asarray(lo), np.asarray(hi)   # 정상 범위(0.5%~99.5% 분위)

    def range_excess(self, feat):
        """정상 범위를 벗어난 정도(범위 폭 대비). IF가 약한 '한 지표가 극단값' 상황 보완
        수준·최근값은 위쪽만, 변화량은 위쪽(증가)만, 네트워크(4,5)는 양쪽 모두 본다"""
        width = np.maximum(self.hi - self.lo, 1e-3)
        up = (feat - self.hi) / width
        down = (self.lo - feat) / width
        ex = up.copy()
        for i in (4, 5, 10, 11, 16, 17):
            ex[i] = max(up[i], down[i])
        return np.maximum(ex, 0)

    def raw_score(self, feat):                     # 클수록 이상
        return float(-self.model.score_samples(feat.reshape(1, -1))[0])


def train_bundle(X: np.ndarray) -> Bundle:
    model = IsolationForest(n_estimators=200, contamination="auto", max_samples=512, random_state=42).fit(X)
    s = -model.score_samples(X)
    dist = np.quantile(s, np.linspace(0, 1, 1001)).tolist()     # 0.1% 단위 분위수 (정상오차분포)
    return Bundle(model, dist, X.mean(0), X.std(0) + 1e-6,
                  np.quantile(X, 0.005, axis=0), np.quantile(X, 0.995, axis=0))


def synthetic_normal(n_hours: float = 24, seed: int = 0) -> np.ndarray:
    """여러 종류의 '정상 PC'를 흉내 낸 합성 데이터 (기본 모델 전용).
    30분 단위로 PC마다 다른 평소 수준(메모리 20~80%, 디스크 10~90% 등)을 뽑아 이어 붙인다.
    → 기본 모델은 일부러 관대하게(평소 수준 차이는 이상으로 보지 않게) 만들고, 개인 모델에서 촘촘해진다."""
    rng = np.random.default_rng(seed)
    seg, out = 180, []
    for _ in range(int(n_hours * 2)):
        cpu_b, cpu_n = rng.uniform(2, 35), rng.uniform(0.5, 6)
        cpu = np.clip(cpu_b + rng.gamma(1.5, cpu_n, seg), 0, 100)
        spikes = rng.random(seg) < 0.02                                   # 앱 실행 같은 짧은 튐
        cpu[spikes] = rng.uniform(50, 95, spikes.sum())
        mem = np.clip(rng.uniform(20, 80) + np.cumsum(rng.normal(0, 0.05, seg)) + rng.normal(0, rng.uniform(0.05, 1.5), seg), 0, 100)
        swap = np.clip(rng.uniform(0, 30) + rng.normal(0, rng.uniform(0, 0.5), seg), 0, 100)
        disk = np.clip(rng.uniform(10, 90) + rng.normal(0, rng.uniform(0, 0.05), seg), 0, 100)
        sent = np.log1p(rng.lognormal(rng.uniform(6, 11), rng.uniform(0.2, 1.5), seg))
        recv = np.log1p(rng.lognormal(rng.uniform(7, 12), rng.uniform(0.2, 1.5), seg))
        out.append(np.column_stack([cpu, mem, swap, disk, sent, recv]))
    return np.vstack(out)


def windows_from_segments(m: np.ndarray, seg: int = 180, step: int = 3) -> np.ndarray:
    return np.vstack([windows_from_matrix(m[i:i + seg], step) for i in range(0, len(m), seg)])


def _path(name):
    return os.path.join(MODEL_DIR, f"{name}.joblib")


def default_bundle() -> Bundle:
    with _lock:
        if "default" in _cache:
            return _cache["default"]
        p = _path("default")
        if os.path.exists(p):
            b = joblib.load(p)
        else:
            b = train_bundle(windows_from_segments(synthetic_normal()))
            joblib.dump(b, p)
        _cache["default"] = b
        return b


def load_bundle(path: str | None) -> Bundle:
    if not path or not os.path.exists(path):
        return default_bundle()
    with _lock:
        if path not in _cache:
            _cache[path] = joblib.load(path)
        return _cache[path]


def save_bundle(b: Bundle, user_id: int, version: int) -> str:
    p = _path(f"user{user_id}_v{version}")
    joblib.dump(b, p)
    return p


# ---------------- 추론 ----------------
def score_window(rows, bundle: Bundle, quantile: float = 0.99):
    """rows: 시간순 최근 측정 목록. 반환 (risk 0~100 또는 None, 기여지표 목록)"""
    if len(rows) < WINDOW:
        return None, []                                   # 처음 5분: 데이터 부족
    rows = rows[-WINDOW:]
    span = (rows[-1].ts - rows[0].ts).total_seconds() if hasattr(rows[0], "ts") else (WINDOW - 1) * 10
    expected = span / 10 + 1
    if expected > 0 and (WINDOW / expected) < 0.8:          # 결측 20% 초과
        return None, []
    feat = window_features(to_matrix(rows))
    s = bundle.raw_score(feat)
    if not np.isfinite(s):
        return None, []
    dist = bundle.dist
    p50 = dist[500]
    thr = dist[int(round(np.clip(quantile, 0.5, 0.999) * 1000))]
    if_risk = float(np.clip(RISK_ALERT * (s - p50) / max(thr - p50, 1e-6), 0, 100))
    ex = bundle.range_excess(feat)
    # 범위 초과 위험도: 조금 벗어나면 70%, 범위 폭의 50% 이상 벗어나면 100%
    rg_risk = 0.0 if ex.max() <= 0 else float(min(100, RISK_ALERT + 60 * ex.max()))
    risk = max(if_risk, rg_risk)
    contrib = []
    if risk >= 50:
        groups: dict = {}
        if ex.max() > 0:                                     # 범위를 벗어난 지표가 원인
            for i, v in enumerate(ex):
                g = GROUP[METRICS[i % 6]]
                groups[g] = max(groups.get(g, 0), v)
            contrib = [g for g, v in sorted(groups.items(), key=lambda x: -x[1]) if v > 0][:2]
        else:                                                # 조합 이상: 평소 대비 z-score가 큰 지표
            z = np.abs((feat - bundle.mean) / bundle.std)
            for i, v in enumerate(z):
                g = GROUP[METRICS[i % 6]]
                groups[g] = max(groups.get(g, 0), v)
            contrib = [g for g, v in sorted(groups.items(), key=lambda x: -x[1])][:2]
    return round(risk, 1), contrib


def calibrate_quantile(fp: int, fn: int, base: float = 0.99) -> float:
    """오탐(삭제)이 많으면 기준을 올리고, 놓친 이상(등록)이 많으면 내린다"""
    return float(np.clip(base + 0.002 * fp - 0.002 * fn, 0.95, 0.999))
