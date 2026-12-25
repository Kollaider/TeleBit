"""Запуск бэкенда FastAPI и фронтенда Vite одной командой."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8765
FRONTEND_HOST = "127.0.0.1"
FRONTEND_PORT = 5173


def port_busy(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def stop_process(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def main() -> int:
    if not (FRONTEND / "package.json").is_file():
        print("Не найден frontend/package.json")
        return 1
    if port_busy(BACKEND_HOST, BACKEND_PORT):
        print(f"Порт {BACKEND_PORT} уже занят. Остановите старый бэкенд и повторите make.")
        return 1
    if port_busy(FRONTEND_HOST, FRONTEND_PORT):
        print(f"Порт {FRONTEND_PORT} уже занят. Остановите старый фронтенд и повторите make.")
        return 1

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
    )
    frontend = subprocess.Popen(
        [npm, "run", "dev", "--", "--host", FRONTEND_HOST, "--port", str(FRONTEND_PORT)],
        cwd=FRONTEND,
    )

    print("TeleBit запущен")
    print(f"  UI:  http://{FRONTEND_HOST}:{FRONTEND_PORT}")
    print(f"  API: http://{BACKEND_HOST}:{BACKEND_PORT}")
    print("Остановка: Ctrl+C")

    try:
        while True:
            backend_code = backend.poll()
            frontend_code = frontend.poll()
            if backend_code is not None:
                print(f"Бэкенд остановился с кодом {backend_code}")
                return backend_code or 1
            if frontend_code is not None:
                print(f"Фронтенд остановился с кодом {frontend_code}")
                return frontend_code or 1
            time.sleep(0.4)
    except KeyboardInterrupt:
        print("\nОстанавливаю TeleBit...")
        return 0
    finally:
        stop_process(frontend)
        stop_process(backend)


if __name__ == "__main__":
    sys.exit(main())
