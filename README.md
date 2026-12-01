# WatchingOn-Predict

PC에 설치한 에이전트가 10초마다 상태를 보내면, AI(Isolation Forest)가 평소 패턴과 비교해 **오류 위험도(%)** 를 보여주는 웹 서비스.

```
wop/
├─ backend/    FastAPI + SQLAlchemy (SQLite ↔ PostgreSQL), AI, 백그라운드 정리 작업
├─ frontend/   React(Vite) 하늘색 테마 · 다크모드 · 7개 페이지
├─ agent/      Windows 수집 에이전트 (tkinter 창 + 트레이, exe 빌드)
├─ tools/      장애 주입 · 대표오류 실측 · 리드타임 평가
├─ docs/       직접 해야 할 일 체크리스트
├─ Dockerfile  웹+API 한 서비스로 배포
└─ railway.json
```

## 로컬 실행
```bash
# 1) 백엔드 (터미널 1)
cd backend
python -m venv .venv && .venv\Scripts\activate      # mac/linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000           # http://localhost:8000/docs 에서 API 확인

# 2) 프론트엔드 (터미널 2)
cd frontend
npm install
npm run dev                                          # http://localhost:5173

# 3) 에이전트 (터미널 3, 같은 PC)
cd agent
pip install -r requirements.txt
python agent.py --server http://localhost:8000       # 창에 웹에서 발급한 연결 코드 입력
```
- 메일 설정이 없으면 비밀번호 찾기 인증번호는 **백엔드 터미널에 출력**됩니다.
- DB는 `backend/data/wop.db`(SQLite)에 자동 생성됩니다.

## 주요 설계
| 항목 | 내용 |
|---|---|
| 데이터량 | 탐지 중일 때만 저장 → 10초 원본 7일 보관 → 1분 요약 한 달 보관 → 상위 프로세스는 1분 1회(위험 시 매번) |
| 위험도 | 최근 30개(5분) 윈도우 → IF 이상점수 + 정상범위 초과 → 70% 이상 강조. 처음 5분·결측 20% 초과는 '데이터 부족' |
| 개인 모델 | [저장]한 탐지의 정상 구간이 2시간(`PERSONAL_MIN_HOURS`) 넘으면 학습·전환 |
| 임계치 보정 | 오류 커스텀: 삭제(오탐) → 기준 ↑, 등록(놓친 이상) → 기준 ↓ |
| 대표오류 | 4종. [오류보기] 표시 + 탐지 구간 유형 분류 + 리포트 권장조치. 초기값은 '예시 패턴', tools로 실측 교체 |
| 자동 처리 | 24시간 초과/1시간 끊김 → 자동 종료·저장, 결과화면 30분 방치 → 자동 저장, 한 달 지난 탐지 삭제 |

## 명세서와 다르게 구현한 점
- 에이전트 토큰 해시: bcrypt 대신 **SHA-256** (매 요청 토큰으로 PC를 찾아야 해서 결정적 해시 필요. 토큰 자체가 32바이트 난수라 안전)
- 추가 테이블: `measurement_minute`(1분 요약), `error_interval.rep_error_id`(대표오류 유형)
- 개인모델 `임계치`: 정상 점수 분포의 **분위수(0.95~0.999)** 로 저장
