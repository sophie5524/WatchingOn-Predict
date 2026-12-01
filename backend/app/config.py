"""환경변수 설정. 배포 시 Railway Variables 에 같은 이름으로 넣는다."""
import os

def _db_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///./data/wop.db")
    # Railway/Heroku 형식 postgres:// → SQLAlchemy 형식으로 보정
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url

DATABASE_URL = _db_url()
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")      # 배포 시 반드시 변경
JWT_HOURS = int(os.getenv("JWT_HOURS", "12"))
DATA_DIR = os.getenv("DATA_DIR", "./data")                          # 모델 파일 저장 위치 (Railway Volume 마운트 경로)
MODEL_DIR = os.path.join(DATA_DIR, "models")

# 메일 (비워 두면 인증번호를 서버 로그에 출력)
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USER)

# 에이전트 exe 배포: 파일 경로 또는 외부 URL(GitHub Releases) 중 하나
AGENT_EXE_PATH = os.getenv("AGENT_EXE_PATH", os.path.join(DATA_DIR, "WatchingOnAgent.exe"))
AGENT_DOWNLOAD_URL = os.getenv("AGENT_DOWNLOAD_URL", "")

CORS_ORIGINS = [o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o]

# ---- 명세서 규칙 ----
INTERVAL_SEC = 10            # 에이전트 전송 주기
WINDOW = 30                  # 슬라이딩 윈도우 (30개 = 5분)
RISK_ALERT = 70              # 위험도 강조 기준 (detect F-01-02)
ONLINE_SEC = 30              # 30초 안에 수신 → 연결됨
PAIR_CODE_MIN = 10           # 연결 코드 유효 10분
RESET_CODE_MIN = 5           # 인증번호 유효 5분
AUTO_END_HOURS = 24          # 24시간 초과 시 자동 종료
AUTO_END_OFFLINE_MIN = 60    # 1시간 이상 끊기면 자동 종료
RESULT_PENDING_MIN = 30      # 결과확인중으로 30분 방치 → 자동저장
RETENTION_DAYS = 30          # 탐지·리포트 한 달 후 삭제
RAW_RETENTION_DAYS = int(os.getenv("RAW_RETENTION_DAYS", "7"))   # 10초 원본 보관 (이후 1분 요약만)
PROC_SAMPLE_SEC = 60         # 상위 프로세스는 1분에 1번만 저장 (위험도 70 이상이면 매번)
PERSONAL_MIN_HOURS = float(os.getenv("PERSONAL_MIN_HOURS", "2"))  # 개인 모델 전환 기준 학습시간
