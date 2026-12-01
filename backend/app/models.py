"""DB명세서(김채원 11.17) 컬렉션 → 테이블 매핑.
추가된 것: measurement_minute(1분 요약), error_interval.rep_error_id(유형 분류), detection.rolled_until(요약 진행 위치)
"""
from datetime import datetime
from sqlalchemy import (String, Integer, Float, Boolean, DateTime, ForeignKey, JSON, Text, Index)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base


def now():
    return datetime.utcnow()


class User(Base):                       # 회원
    __tablename__ = "user"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    pw_hash: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)   # 가입일 = 약관 동의 시각


class PasswordReset(Base):              # 비밀번호 찾기 요청
    __tablename__ = "password_reset"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    code_hash: Mapped[str] = mapped_column(String(100))
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class PairCode(Base):                   # 연결코드
    __tablename__ = "pair_code"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(20), index=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class Device(Base):                     # 연결PC
    __tablename__ = "device"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    os: Mapped[str] = mapped_column(String(100), default="")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # SHA-256 (조회용이라 bcrypt 대신)
    paired_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class Detection(Base):                  # 탐지
    __tablename__ = "detection"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("device.id"))
    name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="진행중")  # 진행중/결과확인중/저장됨/자동저장됨
    rolled_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    measurements = relationship("Measurement", cascade="all, delete-orphan", passive_deletes=True)
    minutes = relationship("MeasurementMinute", cascade="all, delete-orphan", passive_deletes=True)
    errors = relationship("ErrorInterval", cascade="all, delete-orphan", passive_deletes=True)
    report = relationship("Report", cascade="all, delete-orphan", passive_deletes=True, uselist=False)


class Measurement(Base):                # 측정데이터 (10초 원본)
    __tablename__ = "measurement"
    id: Mapped[int] = mapped_column(primary_key=True)
    detection_id: Mapped[int] = mapped_column(ForeignKey("detection.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    cpu: Mapped[float] = mapped_column(Float)
    mem: Mapped[float] = mapped_column(Float)
    swap: Mapped[float] = mapped_column(Float)
    disk: Mapped[float] = mapped_column(Float)
    sent_bps: Mapped[float] = mapped_column(Float)
    recv_bps: Mapped[float] = mapped_column(Float)
    uptime: Mapped[int] = mapped_column(Integer)
    proc_count: Mapped[int] = mapped_column(Integer)
    top_cpu: Mapped[list | None] = mapped_column(JSON, nullable=True)   # 1분 1회 또는 위험 시에만
    top_mem: Mapped[list | None] = mapped_column(JSON, nullable=True)
    risk: Mapped[float | None] = mapped_column(Float, nullable=True)    # 데이터 부족이면 NULL
    contrib: Mapped[list | None] = mapped_column(JSON, nullable=True)
    __table_args__ = (Index("ix_meas_det_ts", "detection_id", "ts"),)


class MeasurementMinute(Base):          # [추가] 1분 요약 — 한 달 보관, 원본은 7일
    __tablename__ = "measurement_minute"
    id: Mapped[int] = mapped_column(primary_key=True)
    detection_id: Mapped[int] = mapped_column(ForeignKey("detection.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    cpu_avg: Mapped[float] = mapped_column(Float)
    cpu_max: Mapped[float] = mapped_column(Float)
    mem_avg: Mapped[float] = mapped_column(Float)
    mem_max: Mapped[float] = mapped_column(Float)
    disk_avg: Mapped[float] = mapped_column(Float)
    sent_avg: Mapped[float] = mapped_column(Float)
    recv_avg: Mapped[float] = mapped_column(Float)
    risk_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    n: Mapped[int] = mapped_column(Integer)
    __table_args__ = (Index("ix_min_det_ts", "detection_id", "ts", unique=True),)


class ErrorInterval(Base):              # 오류구간
    __tablename__ = "error_interval"
    id: Mapped[int] = mapped_column(primary_key=True)
    detection_id: Mapped[int] = mapped_column(ForeignKey("detection.id", ondelete="CASCADE"), index=True)
    start: Mapped[datetime] = mapped_column(DateTime)
    end: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(10))          # AI탐지 / 사용자등록
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    rep_error_id: Mapped[int | None] = mapped_column(ForeignKey("rep_error.id"), nullable=True)  # [추가] 대표오류 유형


class Report(Base):                     # 분석리포트
    __tablename__ = "report"
    id: Mapped[int] = mapped_column(primary_key=True)
    detection_id: Mapped[int] = mapped_column(ForeignKey("detection.id", ondelete="CASCADE"), unique=True)
    content: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(10), default="템플릿")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PersonalModel(Base):              # 개인모델 (원본 삭제 후에도 남음)
    __tablename__ = "personal_model"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), unique=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    trained_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    train_hours: Mapped[float] = mapped_column(Float, default=0)
    threshold: Mapped[float] = mapped_column(Float, default=0.99)   # 정상 점수 분포의 분위수(0~1)
    normal_dist: Mapped[list | None] = mapped_column(JSON, nullable=True)
    model_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=False)   # 기준 시간 넘어 개인 모델로 전환됐는지


class RepError(Base):                   # 대표오류 (모든 사용자 공통)
    __tablename__ = "rep_error"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    metric: Mapped[str] = mapped_column(String(10))
    analysis: Mapped[str] = mapped_column(Text)
    values: Mapped[list] = mapped_column(JSON)
    cause: Mapped[str] = mapped_column(Text, default="")      # [추가] 흔한 원인
    action: Mapped[str] = mapped_column(Text, default="")     # [추가] 대응 방법
    source: Mapped[str] = mapped_column(String(20), default="합성예시")  # 합성예시 / 실측
