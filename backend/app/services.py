"""수집·판정·요약·삭제 등 핵심 로직 (라우터와 백그라운드 작업이 공유)"""
from collections import Counter
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import ai, config
from .models import (Detection, Device, ErrorInterval, Measurement, MeasurementMinute,
                     PersonalModel, RepError, Report)


# ---------------- 모델 선택 ----------------
def bundle_for(db: Session, user_id: int):
    pm = db.query(PersonalModel).filter_by(user_id=user_id).first()
    if pm and pm.active and pm.model_path:
        return ai.load_bundle(pm.model_path), pm.threshold, True
    q = pm.threshold if pm else 0.99
    return ai.default_bundle(), q, False


# ---------------- 수집 ----------------
def ingest(db: Session, dev: Device, samples: list[dict]) -> dict:
    dev.last_seen = datetime.utcnow()
    det = db.query(Detection).filter_by(device_id=dev.id, status="진행중").first()
    if not det:                                   # 탐지 중이 아니면 저장하지 않음 (DB 용량 절약 1단계)
        db.commit()
        return {"stored": 0, "detecting": False}
    bundle, q, _ = bundle_for(db, det.user_id)
    stored = 0
    for s in sorted(samples, key=lambda x: x.get("ts", 0)):
        try:
            ts = datetime.utcfromtimestamp(float(s["ts"]))
            vals = {k: float(s[k]) for k in ("cpu_percent", "mem_percent", "swap_percent", "disk_percent")}
        except (KeyError, TypeError, ValueError):
            continue                               # 필드 결측 → 폐기
        if any(not (0 <= v <= 100) for v in vals.values()):
            continue                               # 센서 오류 → 폐기
        if ts < det.started_at - timedelta(seconds=15):
            continue                               # 탐지 시작 이전 데이터는 저장 안 함
        if db.query(Measurement.id).filter_by(detection_id=det.id, ts=ts).first():
            continue                               # 재전송 중복 방지
        m = Measurement(detection_id=det.id, ts=ts, cpu=vals["cpu_percent"], mem=vals["mem_percent"],
                        swap=vals["swap_percent"], disk=vals["disk_percent"],
                        sent_bps=float(s.get("net_sent_bps", 0)), recv_bps=float(s.get("net_recv_bps", 0)),
                        uptime=int(s.get("uptime_sec", 0)),
                        proc_count=int((s.get("processes") or {}).get("count", 0)))
        recent = (db.query(Measurement).filter(Measurement.detection_id == det.id, Measurement.ts < ts)
                  .order_by(Measurement.ts.desc()).limit(config.WINDOW - 1).all())[::-1]
        m.risk, m.contrib = ai.score_window(recent + [m], bundle, q)
        # 상위 프로세스: 1분에 1번 또는 위험도 70 이상일 때만 저장 (DB 용량 절약 3단계)
        last_proc = (db.query(Measurement.ts).filter(Measurement.detection_id == det.id,
                     Measurement.top_cpu.isnot(None)).order_by(Measurement.ts.desc()).first())
        if (m.risk or 0) >= config.RISK_ALERT or not last_proc or (ts - last_proc[0]).total_seconds() >= config.PROC_SAMPLE_SEC:
            p = s.get("processes") or {}
            m.top_cpu, m.top_mem = p.get("top_cpu", [])[:5], p.get("top_mem", [])[:5]
        db.add(m)
        db.flush()
        stored += 1
    db.commit()
    return {"stored": stored, "detecting": True}


# ---------------- 1분 요약 (DB 용량 절약 2단계) ----------------
def rollup(db: Session, det: Detection, until: datetime | None = None):
    until = until or datetime.utcnow().replace(second=0, microsecond=0)
    start = det.rolled_until or det.started_at.replace(second=0, microsecond=0)
    rows = (db.query(Measurement).filter(Measurement.detection_id == det.id,
            Measurement.ts >= start, Measurement.ts < until).order_by(Measurement.ts).all())
    buckets: dict = {}
    for r in rows:
        buckets.setdefault(r.ts.replace(second=0, microsecond=0), []).append(r)
    for t, rs in buckets.items():
        risks = [r.risk for r in rs if r.risk is not None]
        row = db.query(MeasurementMinute).filter_by(detection_id=det.id, ts=t).first() or MeasurementMinute(detection_id=det.id, ts=t)
        row.cpu_avg = float(np.mean([r.cpu for r in rs])); row.cpu_max = max(r.cpu for r in rs)
        row.mem_avg = float(np.mean([r.mem for r in rs])); row.mem_max = max(r.mem for r in rs)
        row.disk_avg = float(np.mean([r.disk for r in rs]))
        row.sent_avg = float(np.mean([r.sent_bps for r in rs])); row.recv_avg = float(np.mean([r.recv_bps for r in rs]))
        row.risk_max = max(risks) if risks else None
        row.n = len(rs)
        db.add(row)
    det.rolled_until = until
    db.commit()


def series(db: Session, det: Detection, since: datetime | None = None, limit: int = 2000):
    """원본이 있으면 원본, 7일이 지나 원본이 지워졌으면 1분 요약을 반환"""
    q = db.query(Measurement).filter(Measurement.detection_id == det.id)
    if since:
        q = q.filter(Measurement.ts > since)
    rows = q.order_by(Measurement.ts.desc()).limit(limit).all()[::-1]
    if rows or since:
        return "raw", [{"ts": r.ts.isoformat() + "Z", "cpu": r.cpu, "mem": r.mem, "disk": r.disk,
                        "sent": r.sent_bps, "recv": r.recv_bps, "risk": r.risk} for r in rows]
    mins = db.query(MeasurementMinute).filter_by(detection_id=det.id).order_by(MeasurementMinute.ts).all()
    return "minute", [{"ts": r.ts.isoformat() + "Z", "cpu": r.cpu_avg, "mem": r.mem_avg, "disk": r.disk_avg,
                       "sent": r.sent_avg, "recv": r.recv_avg, "risk": r.risk_max} for r in mins]


# ---------------- 탐지 종료 처리 ----------------
def _classify(db: Session, rows: list[Measurement]) -> int | None:
    c = Counter(g for r in rows for g in (r.contrib or []))
    if not c:
        return None
    rep = db.query(RepError).filter_by(metric=c.most_common(1)[0][0]).first()
    return rep.id if rep else None


def build_intervals(db: Session, det: Detection):
    """위험도 70 이상이 연속된 구간 → AI탐지 오류구간 (60초 이내 끊김은 이어 붙이고, 30초 미만은 무시)"""
    db.query(ErrorInterval).filter_by(detection_id=det.id, source="AI탐지").delete()
    rows = db.query(Measurement).filter_by(detection_id=det.id).order_by(Measurement.ts).all()
    runs, cur = [], []
    for r in rows:
        if r.risk is not None and r.risk >= config.RISK_ALERT:
            if cur and (r.ts - cur[-1].ts).total_seconds() > 60:
                runs.append(cur); cur = []
            cur.append(r)
    if cur:
        runs.append(cur)
    for run in runs:
        if (run[-1].ts - run[0].ts).total_seconds() < 30 and len(run) < 3:
            continue
        db.add(ErrorInterval(detection_id=det.id, start=run[0].ts, end=run[-1].ts, source="AI탐지",
                             rep_error_id=_classify(db, run)))
    db.commit()


def _fmt(t: datetime) -> str:
    return (t + timedelta(hours=9)).strftime("%m-%d %H:%M")      # 화면 표시는 KST


def auto_name(det: Detection) -> str:
    """이름을 비우거나 자동 저장되면 날짜·시간 이름 (KST)"""
    return (det.started_at + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")


def make_report(db: Session, det: Detection) -> Report:
    """1단계 템플릿 리포트 (LLM 연동 시 이 함수에서 분기, 실패하면 템플릿 유지)"""
    rows = db.query(Measurement).filter_by(detection_id=det.id).order_by(Measurement.ts).all()
    errs = db.query(ErrorInterval).filter_by(detection_id=det.id, deleted=False).order_by(ErrorInterval.start).all()
    if not rows:
        text = "수집된 데이터가 없습니다."
    else:
        def stat(k):
            v = [getattr(r, k) for r in rows]
            return f"평균 {np.mean(v):.1f}% · 최대 {max(v):.1f}%"
        lines = [
            f"■ 탐지 기간: {_fmt(det.started_at)} ~ {_fmt(det.ended_at or rows[-1].ts)} (KST), 측정 {len(rows)}건",
            f"■ CPU {stat('cpu')}", f"■ 메모리 {stat('mem')}", f"■ 디스크 {stat('disk')}",
            f"■ 네트워크 평균 송신 {np.mean([r.sent_bps for r in rows])/1024:.1f}KB/s · 수신 {np.mean([r.recv_bps for r in rows])/1024:.1f}KB/s",
        ]
        risks = [r.risk for r in rows if r.risk is not None]
        if risks:
            lines.append(f"■ 오류 위험도: 평균 {np.mean(risks):.0f}% · 최대 {max(risks):.0f}%")
        if not errs:
            lines.append("■ 위험도가 높았던 구간: 없음 (clear)")
        for e in errs:
            seg = [r for r in rows if e.start <= r.ts <= e.end]
            procs = Counter(p["name"] for r in seg for p in (r.top_cpu or [])[:2])
            rep = db.get(RepError, e.rep_error_id) if e.rep_error_id else None
            lines.append(f"■ {_fmt(e.start)}~{_fmt(e.end)} 위험도 상승"
                         f"{' — 유형: ' + rep.name if rep else ''}"
                         f"{' — 원인 추정 프로세스: ' + ', '.join(n for n, _ in procs.most_common(2)) if procs else ''}"
                         f"{' (' + e.source + ')' if e.source != 'AI탐지' else ''}")
            if rep and rep.action:
                lines.append(f"   └ 권장 조치: {rep.action}")
        text = "\n".join(lines)
    rep = db.query(Report).filter_by(detection_id=det.id).first() or Report(detection_id=det.id)
    rep.content, rep.method, rep.created_at = text, "템플릿", datetime.utcnow()
    db.add(rep)
    db.commit()
    return rep


def finish(db: Session, det: Detection, status: str = "결과확인중"):
    det.ended_at = det.ended_at or datetime.utcnow()
    det.status = status
    if status == "자동저장됨" and not det.name:
        det.name = auto_name(det)
    db.commit()
    rollup(db, det, until=det.ended_at + timedelta(minutes=1))
    build_intervals(db, det)
    make_report(db, det)
    if status in ("저장됨", "자동저장됨"):
        train_personal(db, det.user_id, new_detection=det)


# ---------------- 개인 모델 ----------------
def train_personal(db: Session, user_id: int, new_detection: Detection | None = None):
    pm = db.query(PersonalModel).filter_by(user_id=user_id).first() or PersonalModel(user_id=user_id)
    dets = db.query(Detection).filter(Detection.user_id == user_id, Detection.status.in_(["저장됨", "자동저장됨"])).all()
    mats, new_hours = [], 0.0
    for d in dets:
        errs = db.query(ErrorInterval).filter_by(detection_id=d.id, deleted=False).all()
        rows = db.query(Measurement).filter_by(detection_id=d.id).order_by(Measurement.ts).all()
        normal = [r for r in rows if not any(e.start <= r.ts <= e.end for e in errs)
                  and (r.risk is None or r.risk < config.RISK_ALERT)]
        if new_detection is not None and d.id == new_detection.id:
            new_hours = len(normal) * config.INTERVAL_SEC / 3600
        if len(normal) >= config.WINDOW:
            mats.append(ai.windows_from_matrix(ai.to_matrix(normal)))
    pm.train_hours = round((pm.train_hours or 0) + new_hours, 2)
    X = np.vstack(mats) if mats else np.empty((0, 18))
    if pm.train_hours >= config.PERSONAL_MIN_HOURS and len(X) >= 200:
        pm.version = (pm.version or 0) + 1
        b = ai.train_bundle(X)
        pm.model_path = ai.save_bundle(b, user_id, pm.version)
        pm.normal_dist = [round(v, 4) for v in b.dist[::50]]      # 요약 21개만 DB에
        pm.trained_at, pm.active = datetime.utcnow(), True
    db.add(pm)
    db.commit()


def recalibrate(db: Session, user_id: int):
    """오류 커스텀 결과로 임계치 보정 (my F-02-02)"""
    det_ids = [d.id for d in db.query(Detection.id).filter_by(user_id=user_id)]
    if not det_ids:
        return
    base = db.query(ErrorInterval).filter(ErrorInterval.detection_id.in_(det_ids))
    fp = base.filter(ErrorInterval.source == "AI탐지", ErrorInterval.deleted.is_(True)).count()
    fn = base.filter(ErrorInterval.source == "사용자등록", ErrorInterval.deleted.is_(False)).count()
    pm = db.query(PersonalModel).filter_by(user_id=user_id).first() or PersonalModel(user_id=user_id)
    pm.threshold = ai.calibrate_quantile(fp, fn)
    db.add(pm)
    db.commit()


# ---------------- 백그라운드 정리 (1분마다) ----------------
def housekeeping(db: Session):
    now = datetime.utcnow()
    for det in db.query(Detection).filter_by(status="진행중").all():
        dev = db.get(Device, det.device_id)
        last = dev.last_seen if dev else None
        if now - det.started_at > timedelta(hours=config.AUTO_END_HOURS) or \
           (last and now - max(last, det.started_at) > timedelta(minutes=config.AUTO_END_OFFLINE_MIN)):
            finish(db, det, "자동저장됨")
        else:
            rollup(db, det)
    # 결과 화면에서 저장/저장하지않음 없이 창을 닫은 경우 → 자동저장
    for det in db.query(Detection).filter_by(status="결과확인중").all():
        if det.ended_at and now - det.ended_at > timedelta(minutes=config.RESULT_PENDING_MIN):
            det.status = "자동저장됨"
            det.name = det.name or auto_name(det)
            db.commit()
            train_personal(db, det.user_id, new_detection=det)
    # 10초 원본: 7일 지나면 삭제 (1분 요약은 남음)
    db.query(Measurement).filter(Measurement.ts < now - timedelta(days=config.RAW_RETENTION_DAYS)).delete(synchronize_session=False)
    # 탐지·결과·리포트: 종료 한 달 후 삭제 (개인모델은 남음)
    for det in db.query(Detection).filter(Detection.ended_at < now - timedelta(days=config.RETENTION_DAYS)).all():
        delete_detection(db, det)
    db.commit()


def delete_detection(db: Session, det: Detection):
    """자식 행을 한 번에 지운다 (SQLite는 FK CASCADE가 기본 꺼져 있어 명시 삭제)"""
    for M in (Measurement, MeasurementMinute, ErrorInterval, Report):
        db.query(M).filter(M.detection_id == det.id).delete(synchronize_session=False)
    db.query(Detection).filter(Detection.id == det.id).delete(synchronize_session=False)
    db.commit()


def storage_stats(db: Session) -> dict:
    return {"raw_rows": db.query(func.count(Measurement.id)).scalar(),
            "minute_rows": db.query(func.count(MeasurementMinute.id)).scalar()}
