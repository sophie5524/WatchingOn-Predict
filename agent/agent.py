"""WatchingOn-Predict 수집 에이전트 (Windows)

- PC agent F-01: 첫 실행 시 연결 코드 입력 창 → 토큰을 %APPDATA%\\WatchingOnPredict\\config.json 에 저장
- PC agent F-02: 10초마다 CPU·메모리·디스크(C:)·네트워크·가동시간·상위 프로세스 수집 후 전송
                 실패분은 최대 360개(1시간) 보관 → 복구 시 한꺼번에 전송. 중복 실행 방지
- PC agent F-03: 트레이 메뉴에서 Windows 로그인 시 자동 실행 켜기/끄기
- 연결 해제(agent F-04): 서버가 revoked 를 주면 토큰 삭제 + 기록 남기고 연결 코드 입력 창 다시 표시

실행: python agent.py            (GUI + 트레이)
      python agent.py --console  (창 없이 콘솔 로그, 디버깅용)
빌드: build.bat → dist\\WatchingOnAgent.exe
"""
import json
import os
import platform
import socket
import sys
import threading
import time
from collections import deque
from datetime import datetime

import psutil
import requests

APP = "WatchingOnPredict"
DEFAULT_SERVER = "https://back-production-c59ef9c6.up.railway.app"     # ← 배포 주소로 바꾼 뒤 빌드
INTERVAL = 10
MAX_BUFFER = 360
TOP_N = 5

BASE_DIR = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), APP)
CONFIG = os.path.join(BASE_DIR, "config.json")
BUFFER_FILE = os.path.join(BASE_DIR, "buffer.json")
LOG_FILE = os.path.join(BASE_DIR, "agent.log")
os.makedirs(BASE_DIR, exist_ok=True)


# ---------------- 공통 ----------------
def log(msg: str):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if os.path.getsize(LOG_FILE) > 1_000_000:                 # 1MB 넘으면 비움
            open(LOG_FILE, "w").close()
    except OSError:
        pass


def load_config() -> dict:
    try:
        with open(CONFIG, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    cfg.setdefault("server", DEFAULT_SERVER)
    return cfg


def save_config(cfg: dict):
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def os_name() -> str:
    if platform.system() == "Windows":
        build = sys.getwindowsversion().build if hasattr(sys, "getwindowsversion") else 0
        return f"Windows {'11' if build >= 22000 else platform.release()}"
    return f"{platform.system()} {platform.release()}"


# ---------------- 중복 실행 방지 ----------------
_mutex = None


def single_instance() -> bool:
    global _mutex
    if platform.system() == "Windows":
        import ctypes
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, f"Global\\{APP}Agent")
        return ctypes.windll.kernel32.GetLastError() != 183      # ERROR_ALREADY_EXISTS
    lock = os.path.join(BASE_DIR, "agent.lock")                  # 개발용(리눅스/맥)
    try:
        import fcntl
        _mutex = open(lock, "w")
        fcntl.flock(_mutex, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


# ---------------- 자동 실행 (HKCU\...\Run) ----------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _exe_cmd() -> str:
    if getattr(sys, "frozen", False):                            # PyInstaller exe
        return f'"{sys.executable}"'
    return f'"{sys.executable.replace("python.exe", "pythonw.exe")}" "{os.path.abspath(__file__)}"'


def autostart_enabled() -> bool:
    if platform.system() != "Windows":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP)
            return True
    except OSError:
        return False


def set_autostart(on: bool):
    if platform.system() != "Windows":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, _exe_cmd())
        else:
            try:
                winreg.DeleteValue(k, APP)
            except OSError:
                pass
    log(f"자동 실행 {'설정' if on else '해제'}")


# ---------------- 수집 ----------------
class Collector:
    def __init__(self):
        self.prev_net = psutil.net_io_counters()
        self.prev_t = time.time()
        self.disk_path = "C:\\" if platform.system() == "Windows" else "/"
        psutil.cpu_percent(None)
        for p in psutil.process_iter():
            try:
                p.cpu_percent(None)                                  # 첫 호출은 기준값
            except psutil.Error:
                pass

    def sample(self) -> dict | None:
        now = time.time()
        net = psutil.net_io_counters()
        dt = max(now - self.prev_t, 1e-6)
        sent = (net.bytes_sent - self.prev_net.bytes_sent) / dt
        recv = (net.bytes_recv - self.prev_net.bytes_recv) / dt
        self.prev_net, self.prev_t = net, now

        procs = []
        ncpu = psutil.cpu_count() or 1
        for p in psutil.process_iter(["pid", "name"]):               # 실행 인자(cmdline)는 수집하지 않음
            try:
                procs.append({"pid": p.info["pid"], "name": p.info["name"] or "?",
                              "cpu": round(p.cpu_percent(None) / ncpu, 1),
                              "mem": round(p.memory_percent(), 1)})
            except psutil.Error:
                pass
        procs = [p for p in procs if p["pid"] != 0]                  # System Idle Process 제외
        s = {
            "host_id": socket.gethostname(),
            "ts": now,
            "uptime_sec": int(now - psutil.boot_time()),
            "cpu_percent": psutil.cpu_percent(None),
            "mem_percent": psutil.virtual_memory().percent,
            "swap_percent": psutil.swap_memory().percent,
            "disk_percent": psutil.disk_usage(self.disk_path).percent,
            "net_sent_bps": round(max(sent, 0), 1),
            "net_recv_bps": round(max(recv, 0), 1),
            "processes": {
                "count": len(procs),
                "top_cpu": sorted(procs, key=lambda p: -p["cpu"])[:TOP_N],
                "top_mem": sorted(procs, key=lambda p: -p["mem"])[:TOP_N],
            },
        }
        if any(not (0 <= s[k] <= 100) for k in ("cpu_percent", "mem_percent", "swap_percent", "disk_percent")):
            log("센서 값 범위 오류 → 샘플 폐기")
            return None
        return s


# ---------------- 서버 통신 ----------------
class PairError(Exception):
    pass


def pair(server: str, code: str) -> str:
    try:
        r = requests.post(f"{server}/api/agent/pair", timeout=10,
                          json={"code": code.strip().upper(), "name": socket.gethostname(), "os": os_name()})
    except requests.RequestException:
        raise PairError("서버에 연결할 수 없습니다")
    if r.status_code != 200:
        raise PairError("연결 코드가 올바르지 않거나 만료되었습니다")
    return r.json()["token"]


class Agent:
    def __init__(self, on_status=None, on_revoked=None):
        self.cfg = load_config()
        self.buffer = deque(self._load_buffer(), maxlen=MAX_BUFFER)
        self.on_status = on_status or (lambda s: None)
        self.on_revoked = on_revoked or (lambda: None)
        self.stop_evt = threading.Event()
        self.thread = None
        self.status = "대기"

    def _load_buffer(self):
        try:
            with open(BUFFER_FILE, encoding="utf-8") as f:
                return json.load(f)[-MAX_BUFFER:]
        except (OSError, ValueError):
            return []

    def _save_buffer(self):
        try:
            with open(BUFFER_FILE, "w", encoding="utf-8") as f:
                json.dump(list(self.buffer), f)
        except OSError:
            pass

    @property
    def paired(self):
        return bool(self.cfg.get("token"))

    def set_status(self, s):
        self.status = s
        self.on_status(s)

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_evt.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_evt.set()
        self._save_buffer()

    def _loop(self):
        col = Collector()
        self.stop_evt.wait(1)
        while not self.stop_evt.is_set():
            t0 = time.time()
            try:
                s = col.sample()
                if s:
                    self.buffer.append(s)
                self._flush()
            except Exception as e:                                    # 수집 루프는 죽지 않게
                log(f"오류: {e}")
            self.stop_evt.wait(max(0, INTERVAL - (time.time() - t0)))

    def _flush(self):
        if not self.buffer:
            return
        batch = list(self.buffer)
        try:
            r = requests.post(f"{self.cfg['server']}/api/metrics", timeout=10,
                              headers={"Authorization": f"Bearer {self.cfg['token']}"},
                              json={"samples": batch, "os": os_name()})
        except requests.RequestException:
            self.set_status(f"서버 연결 실패 · 보관 {len(self.buffer)}/{MAX_BUFFER}")
            self._save_buffer()
            return
        if r.status_code == 401:
            detail = (r.json() or {}).get("detail", "") if r.headers.get("content-type", "").startswith("application/json") else ""
            log("연결이 해제되었습니다. 다시 연결하려면 새 연결 코드를 입력하세요" if detail == "revoked"
                else f"인증 실패({detail}) — 다시 연결이 필요합니다")
            self.cfg.pop("token", None)
            save_config(self.cfg)
            self.buffer.clear(); self._save_buffer()
            self.stop_evt.set()
            self.set_status("연결 해제됨")
            self.on_revoked()
            return
        if r.ok:
            for _ in range(len(batch)):
                self.buffer.popleft()
            self._save_buffer()
            info = r.json()
            self.set_status(("탐지 중" if info.get("detecting") else "연결됨 (탐지 대기)") + f" · {datetime.now():%H:%M:%S}")
        else:
            self.set_status(f"서버 오류 {r.status_code} · 보관 {len(self.buffer)}")


# ---------------- GUI (tkinter + 트레이) ----------------
def run_gui():
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("WatchingOn-Predict 에이전트")
    root.geometry("380x260")
    root.resizable(False, False)
    root.configure(bg="#f0f9ff")
    SKY, DARK = "#0ea5e9", "#0c4a6e"

    agent = Agent(on_status=lambda s: root.after(0, lambda: status_var.set(s)),
                  on_revoked=lambda: root.after(0, show_pair))

    status_var = tk.StringVar(value="대기")
    frame = tk.Frame(root, bg="#f0f9ff", padx=20, pady=16)
    frame.pack(fill="both", expand=True)

    def clear():
        for w in frame.winfo_children():
            w.destroy()

    def show_pair():
        clear()
        root.deiconify()
        tk.Label(frame, text="WatchingOn-Predict", fg=SKY, bg="#f0f9ff", font=("Malgun Gothic", 15, "bold")).pack(anchor="w")
        tk.Label(frame, text="웹 마이페이지 > 에이전트에서 발급한\n연결 코드를 입력하세요 (10분 유효)", fg=DARK, bg="#f0f9ff",
                 justify="left", font=("Malgun Gothic", 10)).pack(anchor="w", pady=(6, 8))
        e = tk.Entry(frame, font=("Consolas", 16), justify="center")
        e.pack(fill="x", ipady=4)
        e.focus()
        msg = tk.Label(frame, text="", fg="#ef4444", bg="#f0f9ff", font=("Malgun Gothic", 9))
        msg.pack(anchor="w", pady=4)

        def do_pair(_=None):
            try:
                token = pair(agent.cfg["server"], e.get())
            except PairError as err:
                msg.config(text=str(err)); return
            agent.cfg["token"] = token
            save_config(agent.cfg)
            log("연결 완료")
            messagebox.showinfo("WatchingOn-Predict", "연결 완료")
            show_running()
            agent.start()
        e.bind("<Return>", do_pair)
        tk.Button(frame, text="연결", bg=SKY, fg="white", relief="flat", font=("Malgun Gothic", 11, "bold"),
                  command=do_pair).pack(fill="x", ipady=4)
        tk.Label(frame, text=f"서버: {agent.cfg['server']}", fg="#5b7f99", bg="#f0f9ff", font=("Malgun Gothic", 8)).pack(anchor="w", pady=(8, 0))

    def show_running():
        clear()
        tk.Label(frame, text="● 수집 중", fg="#22c55e", bg="#f0f9ff", font=("Malgun Gothic", 15, "bold")).pack(anchor="w")
        tk.Label(frame, textvariable=status_var, fg=DARK, bg="#f0f9ff", font=("Malgun Gothic", 10)).pack(anchor="w", pady=6)
        auto = tk.BooleanVar(value=autostart_enabled())
        tk.Checkbutton(frame, text="Windows 로그인 시 자동 실행", variable=auto, bg="#f0f9ff",
                       command=lambda: set_autostart(auto.get())).pack(anchor="w")
        tk.Label(frame, text="창을 닫아도 트레이에서 계속 수집합니다.", fg="#5b7f99", bg="#f0f9ff",
                 font=("Malgun Gothic", 9)).pack(anchor="w", pady=(10, 0))
        tk.Button(frame, text="창 숨기기", bg=SKY, fg="white", relief="flat", command=root.withdraw).pack(fill="x", pady=8)

    # 트레이 아이콘 (pystray 없으면 창 닫기 = 최소화)
    def quit_all(*_):
        agent.stop()
        try:
            icon.stop()
        except Exception:
            pass
        root.after(0, root.destroy)

    icon = None
    try:
        import pystray
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((2, 2, 62, 62), fill=(14, 165, 233))
        d.line((14, 36, 26, 22, 36, 42, 50, 26), fill="white", width=6)
        icon = pystray.Icon(APP, img, "WatchingOn-Predict", menu=pystray.Menu(
            pystray.MenuItem("열기", lambda *_: root.after(0, root.deiconify), default=True),
            pystray.MenuItem("자동 실행", lambda *_: set_autostart(not autostart_enabled()),
                             checked=lambda *_: autostart_enabled()),
            pystray.MenuItem("로그 폴더 열기", lambda *_: os.startfile(BASE_DIR) if hasattr(os, "startfile") else None),
            pystray.MenuItem("종료", quit_all)))
        threading.Thread(target=icon.run, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", root.withdraw)
    except ImportError:
        root.protocol("WM_DELETE_WINDOW", root.iconify)

    if agent.paired:
        show_running()
        agent.start()
        if "--minimized" in sys.argv or autostart_enabled():
            root.withdraw()
    else:
        show_pair()
    root.mainloop()


def run_console():
    cfg = load_config()
    if not cfg.get("token"):
        code = input("연결 코드: ")
        try:
            cfg["token"] = pair(cfg["server"], code)
        except PairError as e:
            print(e); return
        save_config(cfg)
        print("연결 완료")
    a = Agent(on_status=log)
    a.start()
    try:
        while a.thread.is_alive():
            time.sleep(1)
    except KeyboardInterrupt:
        a.stop()


if __name__ == "__main__":
    if "--server" in sys.argv:                                       # 서버 주소 변경: --server https://...
        c = load_config(); c["server"] = sys.argv[sys.argv.index("--server") + 1].rstrip("/"); save_config(c)
    if not single_instance():
        log("이미 실행 중입니다")
        sys.exit(0)
    run_console() if "--console" in sys.argv else run_gui()
