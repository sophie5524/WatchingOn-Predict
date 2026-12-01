@echo off
REM Windows에서 실행: agent.py 의 DEFAULT_SERVER 를 배포 주소로 바꾼 뒤 실행
python -m pip install -r requirements.txt
pyinstaller --onefile --noconsole --name WatchingOnAgent agent.py
echo.
echo 완료: dist\WatchingOnAgent.exe  (GitHub Releases에 업로드)
pause
