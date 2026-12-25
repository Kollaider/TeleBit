"""Старт и стоп TeleBit: бэкенд FastAPI и фронтенд Vite."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
RUN_DIR = ROOT / "data" / "run"
PID_FILE = RUN_DIR / "telebit.json"
BACKEND_LOG = RUN_DIR / "backend.log"
FRONTEND_LOG = RUN_DIR / "frontend.log"
BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8765
FRONTEND_HOST = "127.0.0.1"
FRONTEND_PORT = 5173


def port_busy(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def pids_on_port(port: int) -> set[int]:
    found: set[int] = set()
    if os.name == "nt":
        output = subprocess.check_output(["netstat", "-ano"], text=True, errors="ignore")
        needle = f":{port}"
        for line in output.splitlines():
            if needle not in line or "LISTENING" not in line.upper():
                continue
            parts = line.split()
            if not parts:
                continue
            try:
                found.add(int(parts[-1]))
            except ValueError:
                continue
        return found
    try:
        output = subprocess.check_output(["lsof", "-ti", f"tcp:{port}"], text=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return found
    for item in output.split():
        try:
            found.add(int(item))
        except ValueError:
            continue
    return found


def kill_pid(pid: int) -> None:
    if pid <= 0:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    try:
        os.kill(pid, 15)
    except OSError:
        pass


def read_state() -> dict:
    if not PID_FILE.is_file():
        return {}
    try:
        return json.loads(PID_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_state(backend_pid: int, frontend_pid: int) -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(
        json.dumps({"backend": backend_pid, "frontend": frontend_pid}, indent=2) + "\n",
        encoding="utf-8",
    )


def clear_state() -> None:
    PID_FILE.unlink(missing_ok=True)


def start() -> int:
    if not (FRONTEND / "package.json").is_file():
        print("Не найден frontend/package.json")
        return 1
    if port_busy(BACKEND_HOST, BACKEND_PORT) or port_busy(FRONTEND_HOST, FRONTEND_PORT):
        print("TeleBit уже запущен. Для перезапуска: make stop && make start")
        print(f"  UI:  http://{FRONTEND_HOST}:{FRONTEND_PORT}")
        print(f"  API: http://{BACKEND_HOST}:{BACKEND_PORT}")
        return 0

    RUN_DIR.mkdir(parents=True, exist_ok=True)
    creationflags = 0
    popen_kwargs: dict = {}
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        popen_kwargs["creationflags"] = creationflags

    backend_log = BACKEND_LOG.open("w", encoding="utf-8")
    frontend_log = FRONTEND_LOG.open("w", encoding="utf-8")
    npm = "npm.cmd" if os.name == "nt" else "npm"
    backend = subprocess.Popen(
        [
            "uv",
            "run",
            "uvicorn",
            "main:app",
            "--host",
            BACKEND_HOST,
            "--port",
            str(BACKEND_PORT),
            "--reload",
        ],
        cwd=ROOT,
        stdout=backend_log,
        stderr=subprocess.STDOUT,
        **popen_kwargs,
    )
    frontend = subprocess.Popen(
        [npm, "run", "dev", "--", "--host", FRONTEND_HOST, "--port", str(FRONTEND_PORT)],
        cwd=FRONTEND,
        stdout=frontend_log,
        stderr=subprocess.STDOUT,
        **popen_kwargs,
    )
    write_state(backend.pid, frontend.pid)

    for _ in range(40):
        if port_busy(BACKEND_HOST, BACKEND_PORT) and port_busy(FRONTEND_HOST, FRONTEND_PORT):
            print("TeleBit запущен")
            print(f"  UI:  http://{FRONTEND_HOST}:{FRONTEND_PORT}")
            print(f"  API: http://{BACKEND_HOST}:{BACKEND_PORT}")
            print("Остановка: make stop")
            return 0
        if backend.poll() is not None or frontend.poll() is not None:
            print("Не удалось запустить TeleBit. Смотрите data/run/*.log")
            stop()
            return 1
        time.sleep(0.25)

    print("Сервисы стартуют дольше обычного. Проверьте data/run/*.log")
    print(f"  UI:  http://{FRONTEND_HOST}:{FRONTEND_PORT}")
    return 0


def stop() -> int:
    state = read_state()
    pids = {int(state[key]) for key in ("backend", "frontend") if state.get(key)}
    pids |= pids_on_port(BACKEND_PORT)
    pids |= pids_on_port(FRONTEND_PORT)
    if not pids:
        clear_state()
        print("TeleBit уже остановлен")
        return 0
    for pid in sorted(pids):
        kill_pid(pid)
    for _ in range(20):
        if not port_busy(BACKEND_HOST, BACKEND_PORT) and not port_busy(FRONTEND_HOST, FRONTEND_PORT):
            break
        time.sleep(0.2)
    clear_state()
    print("TeleBit остановлен")
    return 0


def main() -> int:
    command = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
    if command == "start":
        return start()
    if command == "stop":
        return stop()
    print("Использование: python scripts/ctl.py start|stop")
    return 1


if __name__ == "__main__":
    sys.exit(main())
