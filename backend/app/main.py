"""WatchingOn-Predict API 서버 (FastAPI)
- /api/*        : 웹·에이전트 API
- 그 외 경로    : React 빌드 결과(frontend/dist) 서빙 → 서비스 하나로 배포
"""
import asyncio
import csv
import io
import json
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import ai, config, services
from .db import Base, SessionLocal, engine, get_db
from .models import (Detection, Device, ErrorInterval, Measurement, PairCode, PasswordReset,
                     PersonalModel, RepError, Report, User)
from .security import (EMAIL_RULE, PW_RULE, check_pw, current_device, current_user, hash_pw,
                       make_jwt, new_agent_token, new_pair_code, read_jwt, send_mail, sha256)


def seed():
    with SessionLocal() as db:
        if db.query(RepError).count() == 0:
            path = os.path.join(os.path.dirname(__file__), "seed_rep_errors.json")
            for r in json.load(open(path, encoding="utf-8")):
                db.add(RepError(**r))
            db.commit()


async def housekeeping_loop():
    while True:
        await asyncio.sleep(60)
        try:
            with SessionLocal() as db:
                services.housekeeping(db)
        except Exception as e:                                  # 정리 작업 실패가 서버를 죽이지 않게
            print("[housekeeping]", e, flush=True)


@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    seed()
    ai.default_bundle()                                         # 기본 모델 미리 준비
    task = asyncio.create_task(housekeeping_loop())
    yield
    task.cancel()


app = FastAPI(title="WatchingOn-Predict", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


def utc(t: datetime | None):
    return t.isoformat() + "Z" if t else None


# ======================= 회원 (P-05, P-06) =======================
class EmailIn(BaseModel):
    email: str

class SignupIn(BaseModel):
    email: str
    password: str
    password2: str
    agreed: bool

class LoginIn(BaseModel):
    email: str
    password: str


@app.post("/api/auth/check-email")
def check_email(body: EmailIn, db: Session = Depends(get_db)):
    if not EMAIL_RULE.match(body.email):
        raise HTTPException(400, "올바른 이메일 형식이 아닙니다")
    if db.query(User).filter_by(email=body.email.lower()).first():
        raise HTTPException(409, "이미 등록된 이메일입니다.")
    return {"message": "사용 가능한 이메일입니다."}


@app.post("/api/auth/signup")
def signup(body: SignupIn, db: Session = Depends(get_db)):
    if not EMAIL_RULE.match(body.email):
        raise HTTPException(400, "올바른 이메일 형식이 아닙니다")
    if db.query(User).filter_by(email=body.email.lower()).first():
        raise HTTPException(409, "이미 등록된 이메일입니다.")
    if not PW_RULE.match(body.password):
        raise HTTPException(400, "비밀번호가 올바르지 않습니다")
    if body.password != body.password2:
        raise HTTPException(400, "비밀번호가 일치하지 않습니다")
    if not body.agreed:
        raise HTTPException(400, "이용약관에 동의해야 가입할 수 있습니다")
    db.add(User(email=body.email.lower(), pw_hash=hash_pw(body.password)))
    db.commit()
    return {"message": "회원가입이 완료되었습니다"}


@app.post("/api/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    if not body.email or not body.password:
        raise HTTPException(400, "이메일과 비밀번호를 입력해주세요")
    u = db.query(User).filter_by(email=body.email.lower()).first()
    if not u:
        raise HTTPException(404, "없는 이메일입니다. 회원가입을 해주십시오.")
    if not check_pw(body.password, u.pw_hash):
        raise HTTPException(401, "비밀번호가 다릅니다.")
    return {"token": make_jwt(u.id), "email": u.email}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email}


class VerifyIn(BaseModel):
    email: str
    code: str

class ResetIn(BaseModel):
    reset_token: str
    password: str
    password2: str


@app.post("/api/auth/password/request")
def pw_request(body: EmailIn, db: Session = Depends(get_db)):
    u = db.query(User).filter_by(email=body.email.lower()).first()
    if not u:
        raise HTTPException(404, "없는 이메일입니다")
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(PasswordReset(user_id=u.id, code_hash=hash_pw(code)))
    db.commit()
    send_mail(u.email, "[WatchingOn-Predict] 비밀번호 재설정 인증번호",
              f"인증번호: {code}\n5분 안에 입력해주세요.")
    return {"message": "인증번호를 메일로 보냈습니다"}


@app.post("/api/auth/password/verify")
def pw_verify(body: VerifyIn, db: Session = Depends(get_db)):
    u = db.query(User).filter_by(email=body.email.lower()).first()
    bad = HTTPException(400, "인증번호가 올바르지 않습니다")
    if not u:
        raise bad
    req = db.query(PasswordReset).filter_by(user_id=u.id, used=False).order_by(PasswordReset.id.desc()).first()
    if not req or datetime.utcnow() - req.issued_at > timedelta(minutes=config.RESET_CODE_MIN) \
            or not check_pw(body.code, req.code_hash):
        raise bad
    req.used = True
    db.commit()
    return {"reset_token": make_jwt(u.id, "reset", minutes=10)}


@app.post("/api/auth/password/reset")
def pw_reset(body: ResetIn, db: Session = Depends(get_db)):
    u = db.get(User, read_jwt(body.reset_token, "reset"))
    if not PW_RULE.match(body.password):
        raise HTTPException(400, "비밀번호가 올바르지 않습니다")
    if body.password != body.password2:
        raise HTTPException(400, "비밀번호가 일치하지 않습니다")
    u.pw_hash = hash_pw(body.password)
    db.commit()
    return {"message": "비밀번호가 변경되었습니다"}


# ======================= 에이전트 연결 (P-07, P-08) =======================
def device_out(d: Device):
    online = bool(d.last_seen and (datetime.utcnow() - d.last_seen).total_seconds() <= config.ONLINE_SEC)
    return {"id": d.id, "name": d.name, "os": d.os, "last_seen": utc(d.last_seen),
            "status": "연결됨" if online else "끊김", "paired_at": utc(d.paired_at)}


@app.post("/api/pair-codes")
def issue_code(user: User = Depends(current_user), db: Session = Depends(get_db)):
    code = new_pair_code()
    db.add(PairCode(user_id=user.id, code=code))
    db.commit()
    return {"code": code, "expires_in": config.PAIR_CODE_MIN * 60}


@app.get("/api/devices")
def devices(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [device_out(d) for d in db.query(Device).filter_by(user_id=user.id, revoked=False).order_by(Device.id)]


@app.post("/api/devices/{dev_id}/revoke")
def revoke(dev_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.query(Device).filter_by(id=dev_id, user_id=user.id).first()
    if not d:
        raise HTTPException(404, "PC를 찾을 수 없습니다")
    for det in db.query(Detection).filter_by(device_id=d.id, status="진행중"):
        services.finish(db, det, "자동저장됨")
    d.revoked = True
    db.commit()
    return {"message": "연결이 해제되었습니다"}


@app.get("/api/agent/download")
def download_agent():
    if config.AGENT_DOWNLOAD_URL:
        return RedirectResponse(config.AGENT_DOWNLOAD_URL)
    if os.path.exists(config.AGENT_EXE_PATH):
        return FileResponse(config.AGENT_EXE_PATH, filename="WatchingOnAgent.exe")
    raise HTTPException(404, "에이전트 설치 파일이 아직 등록되지 않았습니다")


class PairIn(BaseModel):
    code: str
    name: str = "내 PC"
    os: str = ""


@app.post("/api/agent/pair")
def agent_pair(body: PairIn, db: Session = Depends(get_db)):
    pc = db.query(PairCode).filter_by(code=body.code.strip().upper(), used=False).first()
    if not pc or datetime.utcnow() - pc.issued_at > timedelta(minutes=config.PAIR_CODE_MIN):
        raise HTTPException(400, "연결 코드가 올바르지 않거나 만료되었습니다")
    pc.used = True
    token = new_agent_token()
    db.add(Device(user_id=pc.user_id, name=body.name[:100], os=body.os[:100], token_hash=sha256(token),
                  last_seen=datetime.utcnow()))
    db.commit()
    return {"token": token, "message": "연결 완료"}


class MetricsIn(BaseModel):
    samples: list[dict]
    name: str | None = None
    os: str | None = None


@app.post("/api/metrics")
def metrics(body: MetricsIn, dev: Device = Depends(current_device), db: Session = Depends(get_db)):
    if body.os:
        dev.os = body.os[:100]
    return services.ingest(db, dev, body.samples[:400])


# ======================= 탐지 (P-03) =======================
def det_out(db: Session, d: Detection):
    dev = db.get(Device, d.device_id)
    return {"id": d.id, "name": d.name, "status": d.status, "started_at": utc(d.started_at),
            "ended_at": utc(d.ended_at), "device": dev.name if dev else "-", "device_id": d.device_id}


def own_det(db: Session, user: User, det_id: int) -> Detection:
    d = db.query(Detection).filter_by(id=det_id, user_id=user.id).first()
    if not d:
        raise HTTPException(404, "탐지를 찾을 수 없습니다")
    return d


class StartIn(BaseModel):
    device_id: int


@app.post("/api/detections/start")
def start(body: StartIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    devs = db.query(Device).filter_by(user_id=user.id, revoked=False).all()
    if not devs:
        raise HTTPException(400, "연결된 PC가 없습니다. 마이페이지에서 에이전트를 연결해주세요")
    if db.query(Detection).filter_by(user_id=user.id, status="진행중").first():
        raise HTTPException(409, "이미 진행 중인 탐지가 있습니다")
    dev = next((d for d in devs if d.id == body.device_id), None)
    if not dev:
        raise HTTPException(404, "PC를 찾을 수 없습니다")
    if not dev.last_seen or (datetime.utcnow() - dev.last_seen).total_seconds() > config.ONLINE_SEC:
        raise HTTPException(400, "시스템 정보를 불러올 수 없습니다. PC에서 에이전트가 실행 중인지 확인해주세요")
    det = Detection(user_id=user.id, device_id=dev.id)
    db.add(det)
    db.commit()
    _, _, personal = services.bundle_for(db, user.id)
    out = det_out(db, det)
    out["notice"] = None if personal else "아직 내 기준이 없어 기본 기준으로 탐지합니다"
    return out


@app.get("/api/detections/active")
def active(user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = (db.query(Detection).filter(Detection.user_id == user.id,
         Detection.status.in_(["진행중", "결과확인중"])).order_by(Detection.id.desc()).first())
    return det_out(db, d) if d else None


@app.get("/api/detections/{det_id}/live")
def live(det_id: int, since: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = own_det(db, user, det_id)
    dev = db.get(Device, d.device_id)
    since_dt = datetime.fromisoformat(since.replace("Z", "")) if since else None
    kind, pts = services.series(db, d, since_dt, limit=360)
    last = db.query(Measurement).filter_by(detection_id=d.id).order_by(Measurement.ts.desc()).first()
    proc = (db.query(Measurement).filter(Measurement.detection_id == d.id, Measurement.top_cpu.isnot(None))
            .order_by(Measurement.ts.desc()).first())
    connected = bool(dev and dev.last_seen and (datetime.utcnow() - dev.last_seen).total_seconds() <= config.ONLINE_SEC)
    return {"points": pts, "risk": last.risk if last else None, "contrib": (last.contrib if last else []) or [],
            "top_cpu": proc.top_cpu if proc else [], "top_mem": proc.top_mem if proc else [],
            "connected": connected, "status": d.status, "count": db.query(Measurement).filter_by(detection_id=d.id).count()}


@app.post("/api/detections/{det_id}/stop")
def stop(det_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = own_det(db, user, det_id)
    if d.status == "진행중":
        services.finish(db, d, "결과확인중")
    return result(det_id, user, db)


class SaveIn(BaseModel):
    name: str = ""


@app.post("/api/detections/{det_id}/save")
def save(det_id: int, body: SaveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = own_det(db, user, det_id)
    if d.status == "진행중":
        services.finish(db, d, "결과확인중")
    d.name = body.name.strip()[:100] or services.auto_name(d)
    d.status = "저장됨"
    db.commit()
    services.train_personal(db, user.id, new_detection=d)
    return det_out(db, d)


@app.delete("/api/detections/{det_id}")
def discard(det_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """[저장하지않음] → 실시간 저장된 정보와 결과 모두 삭제"""
    d = own_det(db, user, det_id)
    services.delete_detection(db, d)
    return {"message": "삭제되었습니다"}


@app.get("/api/detections")
def saved_list(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = (db.query(Detection).filter(Detection.user_id == user.id, Detection.status.in_(["저장됨", "자동저장됨"]))
         .order_by(Detection.started_at.desc()))
    return [det_out(db, d) for d in q]


def err_out(db, e: ErrorInterval):
    rep = db.get(RepError, e.rep_error_id) if e.rep_error_id else None
    return {"id": e.id, "start": utc(e.start), "end": utc(e.end), "source": e.source,
            "type": rep.name if rep else None}


@app.get("/api/detections/{det_id}/result")
def result(det_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = own_det(db, user, det_id)
    kind, pts = services.series(db, d)
    rep = db.query(Report).filter_by(detection_id=d.id).first()
    errs = db.query(ErrorInterval).filter_by(detection_id=d.id, deleted=False).order_by(ErrorInterval.start).all()
    return {"detection": det_out(db, d), "series_kind": kind, "points": pts,
            "errors": [err_out(db, e) for e in errs], "report": rep.content if rep else None,
            "report_method": rep.method if rep else None}


class ErrIn(BaseModel):
    start: str
    end: str


@app.post("/api/detections/{det_id}/errors")
def add_error(det_id: int, body: ErrIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = own_det(db, user, det_id)
    s, e = (datetime.fromisoformat(x.replace("Z", "")) for x in (body.start, body.end))
    if e < s:
        s, e = e, s
    db.add(ErrorInterval(detection_id=d.id, start=s, end=e, source="사용자등록"))
    db.commit()
    services.recalibrate(db, user.id)
    services.make_report(db, d)
    return {"message": "오류로 등록되었습니다"}


@app.delete("/api/errors/{err_id}")
def del_error(err_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    e = db.get(ErrorInterval, err_id)
    if not e:
        raise HTTPException(404, "오류 구간이 없습니다")
    d = own_det(db, user, e.detection_id)
    e.deleted = True                                 # 문서는 남기고 표시만 → 임계치 보정에 사용
    db.commit()
    services.recalibrate(db, user.id)
    services.make_report(db, d)
    return {"message": "오류에서 제외되었습니다"}


@app.get("/api/detections/{det_id}/export.csv")
def export_csv(det_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """대표오류 실측 데이터 만들기(tools/build_rep_errors.py)용 원본 내보내기"""
    d = own_det(db, user, det_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ts_utc", "cpu", "mem", "swap", "disk", "sent_bps", "recv_bps", "risk"])
    for r in db.query(Measurement).filter_by(detection_id=d.id).order_by(Measurement.ts):
        w.writerow([r.ts.isoformat(), r.cpu, r.mem, r.swap, r.disk, r.sent_bps, r.recv_bps, r.risk])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=detection_{d.id}.csv"})


# ======================= 대표오류·모델 =======================
@app.get("/api/rep-errors")
def rep_errors(db: Session = Depends(get_db)):
    return [{"id": r.id, "name": r.name, "metric": r.metric, "analysis": r.analysis, "values": r.values,
             "cause": r.cause, "action": r.action, "source": r.source} for r in db.query(RepError).order_by(RepError.id)]


@app.get("/api/model")
def model_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    pm = db.query(PersonalModel).filter_by(user_id=user.id).first()
    return {"personal": bool(pm and pm.active), "version": pm.version if pm else 0,
            "train_hours": pm.train_hours if pm else 0, "need_hours": config.PERSONAL_MIN_HOURS,
            "threshold_quantile": pm.threshold if pm else 0.99, "trained_at": utc(pm.trained_at) if pm else None}


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {"ok": True, **services.storage_stats(db)}


# ======================= React 정적 파일 =======================
DIST = os.getenv("FRONTEND_DIST", os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))
if os.path.isdir(DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = os.path.join(DIST, path)
        if path and os.path.isfile(f):
            return FileResponse(f)
        return FileResponse(os.path.join(DIST, "index.html"))
