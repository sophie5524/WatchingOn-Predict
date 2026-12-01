import hashlib
import re
import secrets
import smtplib
from datetime import datetime, timedelta
from email.mime.text import MIMEText

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .models import User, Device

PW_RULE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$")   # 8자 이상, 영문·숫자·특수문자
EMAIL_RULE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_pw(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(12)).decode()


def check_pw(pw: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), h.encode())
    except ValueError:
        return False


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def new_agent_token() -> str:
    return secrets.token_urlsafe(32)


def new_pair_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"          # 헷갈리는 0/O/1/I 제외
    s = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"{s[:4]}-{s[4:]}"


def make_jwt(user_id: int, purpose: str = "login", minutes: int | None = None) -> str:
    exp = datetime.utcnow() + (timedelta(minutes=minutes) if minutes else timedelta(hours=config.JWT_HOURS))
    return jwt.encode({"sub": str(user_id), "p": purpose, "exp": exp}, config.JWT_SECRET, algorithm="HS256")


def read_jwt(token: str, purpose: str = "login") -> int:
    try:
        data = jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "로그인이 필요합니다")
    if data.get("p") != purpose:
        raise HTTPException(401, "잘못된 토큰입니다")
    return int(data["sub"])


def current_user(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "로그인이 필요합니다")
    user = db.get(User, read_jwt(authorization[7:]))
    if not user:
        raise HTTPException(401, "로그인이 필요합니다")
    return user


def current_device(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> Device:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "토큰이 없습니다")
    dev = db.query(Device).filter_by(token_hash=sha256(authorization[7:])).first()
    if not dev:
        raise HTTPException(401, "invalid_token")
    if dev.revoked:
        raise HTTPException(401, "revoked")      # 에이전트가 '연결이 해제되었습니다' 처리
    return dev


def send_mail(to: str, subject: str, body: str):
    if not config.SMTP_HOST:
        print(f"[MAIL-DEV] to={to} subject={subject}\n{body}", flush=True)
        return
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = subject, config.SMTP_FROM, to
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10) as s:
        s.starttls()
        s.login(config.SMTP_USER, config.SMTP_PASSWORD)
        s.send_message(msg)
