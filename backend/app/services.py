
"""수집·판정·요약·삭제 등 핵심 로직 (라우터와 백그라운드 작업이 공유)"""
from collections import Counter
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import ai, config
from .models import (
    Detection,
    Device,
    ErrorInterval,
    Measurement,
    MeasurementMinute,
    PersonalModel,
    RepError,
    Report,
)


# ---------------- 모델 선택 ----------------

def bundle_for(db: Session, user_id: int):
    pm = db.query(PersonalModel).filter_by(user_id=user_id).first()

    if pm and pm.active and pm.model_path:
        return ai.load_bundle(pm.model_path), pm.threshold, True

    q = pm.threshold if pm else 0.99
    return ai.default_bundle(), q, False


# ---------------- 네트워크 조기 탐지 ----------------

def _network_early_alert(
    previous: list[Measurement],
    current: Measurement
) -> bool:
    """
    네트워크 트래픽 조기 탐지

    - 과거 6개 데이터로 기준값 계산
    - 최근 3개 데이터가 모두 임계치를 초과하면 이상 판정
    - 송신 또는 수신 중 하나라도 해당하면 탐지
    """

    if len(previous) < 8:
        return False

    baseline_rows = previous[-8:-2]
    check_rows = previous[-2:] + [current]

    for metric in ("sent_bps", "recv_bps"):
        baseline = np.array([
            max(float(getattr(row, metric) or 0), 0)
            for row in baseline_rows
        ])

        median = float(np.median(baseline))
        mad = float(np.median(np.abs(baseline - median)))

        threshold = max(
            512 * 1024,
            median * 5,
            median + 6 * mad
        )

        recent_values = [
            max(float(getattr(row, metric) or 0), 0)
            for row in check_rows
        ]

        if all(value >= threshold for value in recent_values):
            return True

    return False


# ---------------- 수집 ----------------

def ingest(db: Session, dev: Device, samples: list[dict]) -> dict:
    dev.last_seen = datetime.utcnow()

    det = (
        db.query(Detection)
        .filter_by(device_id=dev.id, status="진행중")
        .first()
    )

    if not det:
        db.commit()
        return {"stored": 0, "detecting": False}

    bundle, q, _ = bundle_for(db, det.user_id)
