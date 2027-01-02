"""Сборка поставки TeleBit: React UI + TeleBit.exe через PyInstaller."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
DIST_ROOT = ROOT / "dist"
APP_DIST = DIST_ROOT / "TeleBit"
BUILD_DIR = ROOT / "build"
PUBLIC_KEY = ROOT / "licensing" / "keys" / "public.pem"
FRONTEND_DIST = FRONTEND / "dist"
PACKAGING = ROOT / "packaging"
ZIP_PATH = DIST_ROOT / "TeleBit.zip"
PROGRAM_ITEMS = (
    "TeleBit.exe",
    "_internal",
    "ui",
    "licensing",
    "README.txt",
    "update.bat",
    "update.ps1",
)


def app_version() -> str:
    text = (ROOT / "app" / "version.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("APP_VERSION"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return "0.0.0"


def run(command: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd or ROOT, check=True)


def npm() -> str:
    return "npm.cmd" if os.name == "nt" else "npm"


def reset_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def build_ui() -> None:
    if not (FRONTEND / "package.json").is_file():
        raise SystemExit("Не найден frontend/package.json")
    run([npm(), "install"], cwd=FRONTEND)
    run([npm(), "run", "build"], cwd=FRONTEND)
    if not (FRONTEND_DIST / "index.html").is_file():
        raise SystemExit("Сборка UI не создала frontend/dist/index.html")


def copy_ui(target: Path) -> None:
    ui_dir = target / "ui"
    if ui_dir.exists():
        shutil.rmtree(ui_dir)
    shutil.copytree(FRONTEND_DIST, ui_dir)


def copy_public_key(target: Path) -> None:
    if not PUBLIC_KEY.is_file():
        raise SystemExit("Не найден licensing/keys/public.pem. Сначала generate_keys.py")
    dest = target / "licensing" / "keys" / "public.pem"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PUBLIC_KEY, dest)


def write_readme(target: Path) -> None:
    version = app_version()
    text = f"""TeleBit {version}

Запуск: TeleBit.exe
После старта откроется http://127.0.0.1:8765

Если лицензии нет, скопируйте отпечаток компьютера и передайте владельцу.
Полученный файл лицензии вставьте на экране активации.

Ключи Telegram, Bybit и LLM (Grok или DeepSeek) вводятся в интерфейсе после активации.
Данные хранятся в папке data рядом с TeleBit.exe.

Первая установка:
1. Распакуйте архив.
2. Запустите TeleBit.exe.

Обновление без потери сессий и базы:
1. Остановите TeleBit.exe.
2. Распакуйте новый архив в отдельную папку, не поверх рабочей.
3. Запустите update.bat и укажите путь к рабочей папке TeleBit.
Скрипт заменит только программные файлы. Папка data не копируется и не удаляется.
"""
    (target / "README.txt").write_text(text, encoding="utf-8")


def copy_update_scripts(target: Path) -> None:
    for name in ("update.bat", "update.ps1"):
        src = PACKAGING / name
        if not src.is_file():
            raise SystemExit(f"Не найден {src}")
        shutil.copy2(src, target / name)


def make_zip(source: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in source.rglob("*"):
            if not item.is_file():
                continue
            relative = item.relative_to(source)
            if relative.parts and relative.parts[0].lower() == "data":
                continue
            archive.write(item, Path("TeleBit") / relative)
    print(f"Архив готов: {zip_path}", flush=True)


def package_pyinstaller() -> Path:
    out_dir = BUILD_DIR / "pyinstaller"
    reset_dir(out_dir)
    dist_dir = out_dir / "dist"
    work_dir = out_dir / "work"
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "TeleBit",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(out_dir),
        "--paths",
        str(ROOT),
        "--hidden-import",
        "runtime_paths",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--collect-all",
        "telethon",
        "--collect-all",
        "pybit",
        "--collect-submodules",
        "uvicorn",
        "--collect-submodules",
        "app",
        "--collect-submodules",
        "licensing",
        "--exclude-module",
        "licensing.issuer",
        "--exclude-module",
        "licensing.tests",
        "--add-data",
        f"{PUBLIC_KEY}{os.pathsep}licensing/keys",
        str(ROOT / "main.py"),
    ]
    run(command)
    built = dist_dir / "TeleBit"
    if not (built / "TeleBit.exe").is_file():
        raise SystemExit("PyInstaller не создал TeleBit.exe")
    return built


def assemble(built_backend: Path) -> None:
    reset_dir(APP_DIST)
    for item in built_backend.iterdir():
        dest = APP_DIST / item.name
        if item.is_dir():
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)
    exe = APP_DIST / "TeleBit.exe"
    if not exe.is_file():
        raise SystemExit("В поставке нет TeleBit.exe")
    copy_ui(APP_DIST)
    copy_public_key(APP_DIST)
    copy_update_scripts(APP_DIST)
    write_readme(APP_DIST)
    forbidden = [
        APP_DIST / "licensing" / "keys" / "private.pem",
        APP_DIST / "licensing" / "issuer",
        APP_DIST / ".env",
        APP_DIST / "data",
    ]
    data_dir = APP_DIST / "data"
    if data_dir.exists():
        shutil.rmtree(data_dir)
    for path in forbidden:
        if path.exists():
            raise SystemExit(f"В поставку попал запрещённый путь: {path}")
    make_zip(APP_DIST, ZIP_PATH)
    print(f"Поставка готова: {APP_DIST}", flush=True)
    print(f"Запуск: {APP_DIST / 'TeleBit.exe'}", flush=True)


def main() -> int:
    if not PUBLIC_KEY.is_file():
        print("Не найден licensing/keys/public.pem")
        return 1
    build_ui()
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_ROOT.mkdir(parents=True, exist_ok=True)
    built = package_pyinstaller()
    assemble(built)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
