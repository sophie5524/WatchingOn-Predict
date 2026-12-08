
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
    stored = 0

    for s in sorted(samples, key=lambda x: x.get("ts", 0)):
        try:
            ts = datetime.utcfromtimestamp(float(s["ts"]))

            vals = {
                k: float(s[k])
                for k in (
                    "cpu_percent",
                    "mem_percent",
                    "swap_percent",
                    "disk_percent"
                )
            }

        except (KeyError, TypeError, ValueError):
            continue

        if any(not (0 <= v <= 100) for v in vals.values()):
            continue

        if ts < det.started_at - timedelta(seconds=15):
            continue

        if db.query(Measurement.id).filter_by(
            detection_id=det.id,
            ts=ts
        ).first():
            continue

        m = Measurement(
            detection_id=det.id,
            ts=ts,
            cpu=vals["cpu_percent"],
            mem=vals["mem_percent"],
            swap=vals["swap_percent"],
            disk=vals["disk_percent"],
            sent_bps=float(s.get("net_sent_bps", 0)),
            recv_bps=float(s.get("net_recv_bps", 0)),
            uptime=int(s.get("uptime_sec", 0)),
            proc_count=int(
                (s.get("processes") or {}).get("count", 0)
            )
        )

        recent = (
            db.query(Measurement)
            .filter(
                Measurement.detection_id == det.id,
                Measurement.ts < ts
            )
            .order_by(Measurement.ts.desc())
            .limit(config.WINDOW - 1)
            .all()
        )[::-1]

        # 기존 Isolation Forest 분석
        m.risk, m.contrib = ai.score_window(
            recent + [m],
            bundle,
            q
        )

        # 네트워크 조기 탐지 결과 통합
        if _network_early_alert(recent, m):
            m.risk = max(
                float(m.risk or 0),
                float(config.RISK_ALERT)
            )

            m.contrib = list(dict.fromkeys(
                (m.contrib or []) + ["네트워크"]
            ))

        # 상위 프로세스 저장
        last_proc = (
            db.query(Measurement.ts)
            .filter(
                Measurement.detection_id == det.id,
                Measurement.top_cpu.isnot(None)
            )
            .order_by(Measurement.ts.desc())
            .first()
        )

        if (
            (m.risk or 0) >= config.RISK_ALERT
            or not last_proc
            or (ts - last_proc[0]).total_seconds() >= config.PROC_SAMPLE_SEC
        ):
            p = s.get("processes") or {}
            m.top_cpu = p.get("top_cpu", [])[:5]
            m.top_mem = p.get("top_mem", [])[:5]

        db.add(m)
        db.flush()
        stored += 1

    db.commit()

    return {
        "stored": stored,
        "detecting": True
    }


# ---------------- 1분 요약 ----------------

def rollup(
    db: Session,
    det: Detection,
    until: datetime | None = None
):
    until = until or datetime.utcnow().replace(
        second=0,
        microsecond=0
    )

    start = (
        det.rolled_until
        or det.started_at.replace(second=0, microsecond=0)
    )

    rows = (
        db.query(Measurement)
        .filter(
            Measurement.detection_id == det.id,
            Measurement.ts >= start,
            Measurement.ts < until
        )
        .order_by(Measurement.ts)
        .all()
    )

    buckets: dict = {}

    for r in rows:
        buckets.setdefault(
            r.ts.replace(second=0, microsecond=0),
            []
        ).append(r)

    for t, rs in buckets.items():
        risks = [
            r.risk for r in rs
            if r.risk is not None
        ]

        row = (
            db.query(MeasurementMinute)
            .filter_by(detection_id=det.id, ts=t)
            .first()
            or MeasurementMinute(
                detection_id=det.id,
                ts=t
            )
        )

        row.cpu_avg = float(np.mean([r.cpu for r in rs]))
        row.cpu_max = max(r.cpu for r in rs)
        row.mem_avg = float(np.mean([r.mem for r in rs]))
        row.mem_max = max(r.mem for r in rs)
        row.disk_avg = float(np.mean([r.disk for r in rs]))
        row.sent_avg = float(np.mean([r.sent_bps for r in rs]))
        row.recv_avg = float(np.mean([r.recv_bps for r in rs]))
        row.risk_max = max(risks) if risks else None
        row.n = len(rs)

        db.add(row)

    det.rolled_until = until
    db.commit()


# ---------------- 그래프 데이터 ----------------

def series(
    db: Session,
    det: Detection,
    since: datetime | None = None,
    limit: int = 2000
):
    """원본이 있으면 원본, 원본이 삭제됐으면 1분 요약 반환"""

    q = db.query(Measurement).filter(
        Measurement.detection_id == det.id
    )

    if since:
        q = q.filter(Measurement.ts > since)

    rows = (
        q.order_by(Measurement.ts.desc())
        .limit(limit)
        .all()
    )[::-1]

    if rows:
        return "raw", [
            {
                "ts": r.ts.isoformat() + "Z",
                "cpu": r.cpu,
                "mem": r.mem,
                "disk": r.disk,
                "sent": r.sent_bps,
                "recv": r.recv_bps,
                "risk": r.risk
            }
            for r in rows
        ]

    mins = (
        db.query(MeasurementMinute)
        .filter_by(detection_id=det.id)
        .order_by(MeasurementMinute.ts)
        .all()
    )

    return "minute", [
        {
            "ts": r.ts.isoformat() + "Z",
            "cpu": r.cpu_avg,
            "mem": r.mem_avg,
            "disk": r.disk_avg,
            "sent": r.sent_avg,
            "recv": r.recv_avg,
            "risk": r.risk_max
        }
        for r in mins
    ]


# ---------------- 오류 유형 분류 ----------------

def _classify(
    db: Session,
    rows: list[Measurement]
) -> int | None:
    c = Counter(
        g
        for r in rows
        for g in (r.contrib or [])
    )

    if not c:
        return None

    rep = (
        db.query(RepError)
        .filter_by(metric=c.most_common(1)[0][0])
        .first()
    )

    return rep.id if rep else None


# ---------------- 오류 구간 생성 ----------------

def build_intervals(db: Session, det: Detection):
    """위험도 70 이상인 연속 구간을 AI 오류로 분류"""

    db.query(ErrorInterval).filter_by(
        detection_id=det.id,
        source="AI탐지"
    ).delete()

    rows = (
        db.query(Measurement)
        .filter_by(detection_id=det.id)
        .order_by(Measurement.ts)
        .all()
    )

    runs = []
    cur = []

    for r in rows:
        if r.risk is not None and r.risk >= config.RISK_ALERT:
            if (
                cur
                and (r.ts - cur[-1].ts).total_seconds() > 60
            ):
                runs.append(cur)
                cur = []

            cur.append(r)

    if cur:
        runs.append(cur)

    for run in runs:
        if (
            (run[-1].ts - run[0].ts).total_seconds() < 30
            and len(run) < 3
        ):
            continue

        db.add(
            ErrorInterval(
                detection_id=det.id,
                start=run[0].ts,
                end=run[-1].ts,
                source="AI탐지",
                rep_error_id=_classify(db, run)
            )
        )

    db.commit()


# ---------------- 시간 및 이름 ----------------

def _fmt(t: datetime) -> str:
    return (
        t + timedelta(hours=9)
    ).strftime("%m-%d %H:%M")


def auto_name(det: Detection) -> str:
    return (
        det.started_at + timedelta(hours=9)
    ).strftime("%Y-%m-%d %H:%M")


# ---------------- 분석 리포트 ----------------

def make_report(
    db: Session,
    det: Detection
) -> Report:
    """템플릿 기반 분석 리포트 생성"""

    rows = (
        db.query(Measurement)
        .filter_by(detection_id=det.id)
        .order_by(Measurement.ts)
        .all()
    )

    errs = (
        db.query(ErrorInterval)
        .filter_by(
            detection_id=det.id,
            deleted=False
        )
        .order_by(ErrorInterval.start)
        .all()
    )

    if not rows:
        text = "수집된 데이터가 없습니다."

    else:
        def stat(k):
            v = [getattr(r, k) for r in rows]
            return (
                f"평균 {np.mean(v):.1f}% "
                f"· 최대 {max(v):.1f}%"
            )

        lines = [
            f"■ 탐지 기간: {_fmt(det.started_at)} ~ "
            f"{_fmt(det.ended_at or rows[-1].ts)} (KST), "
            f"측정 {len(rows)}건",
            f"■ CPU {stat('cpu')}",
            f"■ 메모리 {stat('mem')}",
            f"■ 디스크 {stat('disk')}",
            f"■ 네트워크 평균 송신 "
            f"{np.mean([r.sent_bps for r in rows]) / 1024:.1f}KB/s "
            f"· 수신 "
            f"{np.mean([r.recv_bps for r in rows]) / 1024:.1f}KB/s",
        ]

        risks = [
            r.risk for r in rows
            if r.risk is not None
        ]

        if risks:
            lines.append(
                f"■ 오류 위험도: 평균 {np.mean(risks):.0f}% "
                f"· 최대 {max(risks):.0f}%"
            )

        if not errs:
            lines.append(
                "■ 위험도가 높았던 구간: 없음 (clear)"
            )

        for e in errs:
            seg = [
                r for r in rows
                if e.start <= r.ts <= e.end
            ]

            procs = Counter(
                p["name"]
                for r in seg
                for p in (r.top_cpu or [])[:2]
            )

            rep = (
                db.get(RepError, e.rep_error_id)
                if e.rep_error_id
                else None
            )

            lines.append(
                f"■ {_fmt(e.start)}~{_fmt(e.end)} 위험도 상승"
                f"{' — 유형: ' + rep.name if rep else ''}"
                f"{' — 원인 추정 프로세스: ' + ', '.join(n for n, _ in procs.most_common(2)) if procs else ''}"
                f"{' (' + e.source + ')' if e.source != 'AI탐지' else ''}"
            )

            if rep and rep.action:
                lines.append(
                    f"   └ 권장 조치: {rep.action}"
                )

        text = "\n".join(lines)

    rep = (
        db.query(Report)
        .filter_by(detection_id=det.id)
        .first()
        or Report(detection_id=det.id)
    )

    rep.content = text
    rep.method = "템플릿"
    rep.created_at = datetime.utcnow()

    db.add(rep)
    db.commit()

    return rep


# ---------------- 탐지 종료 처리 ----------------

def finish(
    db: Session,
    det: Detection,
    status: str = "결과확인중"
):
    det.ended_at = det.ended_at or datetime.utcnow()
    det.status = status

    if status == "자동저장됨" and not det.name:
        det.name = auto_name(det)

    db.commit()

    rollup(
        db,
        det,
        until=det.ended_at + timedelta(minutes=1)
    )

    build_intervals(db, det)
    make_report(db, det)

    if status in ("저장됨", "자동저장됨"):
        train_personal(
            db,
            det.user_id,
            new_detection=det
        )


# ---------------- 개인 모델 ----------------


def train_personal(
    db: Session,
    user_id: int,
    new_detection: Detection | None = None
):
    pm = (
        db.query(PersonalModel)
        .filter_by(user_id=user_id)
        .first()
    )

    if not pm:
        pm = PersonalModel(user_id=user_id)

    # 결과확인중 상태도 학습 대상으로 포함
    dets = (
        db.query(Detection)
        .filter(
            Detection.user_id == user_id,
            Detection.status.in_([
                "저장됨",
                "자동저장됨",
                "결과확인중",
            ])
        )
        .all()
    )

    mats = []
    total_normal_samples = 0

    for d in dets:
        active_errors = (
            db.query(ErrorInterval)
            .filter_by(
                detection_id=d.id,
                deleted=False
            )
            .all()
        )

        cleared_ai_errors = (
            db.query(ErrorInterval)
            .filter_by(
                detection_id=d.id,
                source="AI탐지",
                deleted=True
            )
            .all()
        )

        rows = (
            db.query(Measurement)
            .filter_by(detection_id=d.id)
            .order_by(Measurement.ts)
            .all()
        )

        # 정상 데이터 구간을 연속된 묶음으로 분리
        normal_segments = []
        current_segment = []

        for r in rows:
            in_active_error = any(
                e.start <= r.ts <= e.end
                for e in active_errors
            )

            in_cleared_error = any(
                e.start <= r.ts <= e.end
                for e in cleared_ai_errors
            )

            is_normal = (
                not in_active_error
                and (
                    r.risk is None
                    or r.risk < config.RISK_ALERT
                    or in_cleared_error
                )
            )

            if not is_normal:
                if current_segment:
                    normal_segments.append(current_segment)
                    current_segment = []
                continue

            # 측정 간격이 크게 벌어지면 별도 구간으로 분리
            if current_segment:
                gap = (
                    r.ts - current_segment[-1].ts
                ).total_seconds()

                if gap > max(
                    30,
                    config.INTERVAL_SEC * 2.5
                ):
                    normal_segments.append(current_segment)
                    current_segment = []

            current_segment.append(r)

        if current_segment:
            normal_segments.append(current_segment)

        for segment in normal_segments:
            total_normal_samples += len(segment)

            if len(segment) >= config.WINDOW:
                windows = ai.windows_from_matrix(
                    ai.to_matrix(segment)
                )

                if windows is not None and len(windows) > 0:
                    mats.append(windows)

    # 학습시간은 DB의 정상 측정 데이터로 재계산
    pm.train_hours = round(
        total_normal_samples
        * config.INTERVAL_SEC
        / 3600,
        2
    )

    X = (
        np.vstack(mats)
        if mats
        else np.empty((0, 18))
    )

    eligible = (
        pm.train_hours >= config.PERSONAL_MIN_HOURS
        and len(X) >= 200
    )

    print(
        f"[PERSONAL TRAIN CHECK] "
        f"user_id={user_id}, "
        f"detections={len(dets)}, "
        f"hours={pm.train_hours}, "
        f"normal_samples={total_normal_samples}, "
        f"windows={len(X)}, "
        f"required_hours={config.PERSONAL_MIN_HOURS}, "
        f"required_windows=200, "
        f"eligible={eligible}",
        flush=True
    )

    if eligible:
        try:
            next_version = (pm.version or 0) + 1

            b = ai.train_bundle(X)

            model_path = ai.save_bundle(
                b,
                user_id,
                next_version
            )

            pm.version = next_version
            pm.model_path = model_path
            pm.normal_dist = [
                round(v, 4)
                for v in b.dist[::50]
            ]
            pm.trained_at = datetime.utcnow()
            pm.active = True

            print(
                f"[PERSONAL TRAIN SUCCESS] "
                f"user_id={user_id}, "
                f"version={pm.version}, "
                f"windows={len(X)}",
                flush=True
            )

        except Exception as exc:
            print(
                f"[PERSONAL TRAIN FAILED] "
                f"user_id={user_id}, "
                f"error={type(exc).__name__}: {exc}",
                flush=True
            )
            raise

    db.add(pm)
    db.commit()
    db.refresh(pm)

    return pm


    # 개인 모델 학습 조건 로그
    print(
        f"[PERSONAL TRAIN CHECK] "
        f"user_id={user_id}, "
        f"hours={pm.train_hours}, "
        f"normal_samples={total_normal_samples}, "
        f"windows={len(X)}, "
        f"required_hours={config.PERSONAL_MIN_HOURS}, "
        f"required_windows=200, "
        f"eligible={pm.train_hours >= config.PERSONAL_MIN_HOURS and len(X) >= 200}"
    )

    if (
        pm.train_hours >= config.PERSONAL_MIN_HOURS
        and len(X) >= 200
    ):
        pm.version = (pm.version or 0) + 1

        b = ai.train_bundle(X)

        pm.model_path = ai.save_bundle(
            b,
            user_id,
            pm.version
        )

        pm.normal_dist = [
            round(v, 4)
            for v in b.dist[::50]
        ]

        pm.trained_at = datetime.utcnow()
        pm.active = True

        print(
            f"[PERSONAL TRAIN SUCCESS] "
            f"user_id={user_id}, "
            f"version={pm.version}, "
            f"windows={len(X)}"
        )

    db.add(pm)
    db.commit()


# ---------------- 임계치 보정 ----------------

def recalibrate(
    db: Session,
    user_id: int
):
    """오류 커스텀 결과로 임계치 보정"""

    det_ids = [
        d.id
        for d in db.query(Detection.id)
        .filter_by(user_id=user_id)
    ]

    if not det_ids:
        return

    base = db.query(ErrorInterval).filter(
        ErrorInterval.detection_id.in_(det_ids)
    )

    fp = base.filter(
        ErrorInterval.source == "AI탐지",
        ErrorInterval.deleted.is_(True)
    ).count()

    fn = base.filter(
        ErrorInterval.source == "사용자등록",
        ErrorInterval.deleted.is_(False)
    ).count()

    pm = db.query(PersonalModel).filter_by(
        user_id=user_id
    ).first() or PersonalModel(user_id=user_id)

    pm.threshold = ai.calibrate_quantile(fp, fn)

    db.add(pm)
    db.commit()


# ---------------- 백그라운드 정리 ----------------

def housekeeping(db: Session):
    now = datetime.utcnow()

    for det in db.query(Detection).filter_by(
        status="진행중"
    ).all():

        dev = db.get(Device, det.device_id)
        last = dev.last_seen if dev else None

        if (
            now - det.started_at
            > timedelta(hours=config.AUTO_END_HOURS)
            or (
                last
                and now - max(last, det.started_at)
                > timedelta(minutes=config.AUTO_END_OFFLINE_MIN)
            )
        ):
            finish(db, det, "자동저장됨")

        else:
            rollup(db, det)

    for det in db.query(Detection).filter_by(
        status="결과확인중"
    ).all():

        if (
            det.ended_at
            and now - det.ended_at
            > timedelta(minutes=config.RESULT_PENDING_MIN)
        ):
            det.status = "자동저장됨"
            det.name = det.name or auto_name(det)

            db.commit()

            train_personal(
                db,
                det.user_id,
                new_detection=det
            )

    db.query(Measurement).filter(
        Measurement.ts
        < now - timedelta(days=config.RAW_RETENTION_DAYS)
    ).delete(synchronize_session=False)

    for det in db.query(Detection).filter(
        Detection.ended_at
        < now - timedelta(days=config.RETENTION_DAYS)
    ).all():
        delete_detection(db, det)

    db.commit()


# ---------------- 탐지 데이터 삭제 ----------------

def delete_detection(
    db: Session,
    det: Detection
):
    """자식 행을 한 번에 삭제"""

    for M in (
        Measurement,
        MeasurementMinute,
        ErrorInterval,
        Report
    ):
        db.query(M).filter(
            M.detection_id == det.id
        ).delete(synchronize_session=False)

    db.query(Detection).filter(
        Detection.id == det.id
    ).delete(synchronize_session=False)

    db.commit()


# ---------------- 저장 용량 확인 ----------------

def storage_stats(db: Session) -> dict:
    return {
        "raw_rows": db.query(
            func.count(Measurement.id)
        ).scalar(),

        "minute_rows": db.query(
            func.count(MeasurementMinute.id)
        ).scalar()
    }
