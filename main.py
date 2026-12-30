"""Точка входа FastAPI: lifespan, REST, WebSocket и статика UI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api_routes import router
from app.config import ensure_data_dirs, host, port, ui_dir
from app.version import APP_NAME, APP_VERSION
from app.database import db
from app.market_data import market_data
from app.ws_hub import hub
from licensing.api import router as license_router
from licensing.gate import license_gate
from licensing.middleware import LicenseMiddleware
from licensing.runtime import start_licensed_workers, stop_licensed_workers
from runtime_paths import is_packaged

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Открывает базу, хаб логов и восстанавливает Telegram-сессию."""
    ensure_data_dirs()
    await db.connect()
    await db.fail_stale_backtest_runs()
    await market_data.connect()
    hub.set_log_sink(db.add_log)
    await hub.emit_log("INFO", f"{APP_NAME} {APP_VERSION} запущен.")
    status = license_gate.refresh()
    if status.active:
        await start_licensed_workers()
    else:
        await hub.emit_log("WARNING", status.detail or "Требуется активация лицензии")
    yield
    await stop_licensed_workers()
    await market_data.close()
    await db.close()


app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)
app.add_middleware(LicenseMiddleware)
app.include_router(license_router)
app.include_router(router)


@app.get("/api/version")
async def api_version():
    return {"name": APP_NAME, "version": APP_VERSION}

UI_ROOT = ui_dir()
ASSETS_DIR = UI_ROOT / "assets"
STATIC_LEGACY_DIR = UI_ROOT
if ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")
elif (UI_ROOT / "app.js").is_file():
    app.mount("/static", StaticFiles(directory=STATIC_LEGACY_DIR), name="static")


@app.get("/")
async def index():
    index_file = ui_dir() / "index.html"
    if not index_file.is_file():
        raise HTTPException(404, "UI не найден")
    return FileResponse(index_file)


@app.get("/{full_path:path}")
async def spa_or_file(full_path: str):
    """Отдаёт файлы собранного UI и index.html для клиентских маршрутов."""
    if full_path.startswith("api/") or full_path == "ws":
        raise HTTPException(404, "Не найдено")
    root = ui_dir().resolve()
    candidate = (root / full_path).resolve()
    if candidate.is_file() and candidate.is_relative_to(root):
        return FileResponse(candidate)
    index_file = root / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    raise HTTPException(404, "UI не найден")


def run() -> None:
    import webbrowser

    import uvicorn

    url = f"http://{host()}:{port()}"
    if is_packaged():
        webbrowser.open(url)
    uvicorn.run(app, host=host(), port=port(), reload=False)


if __name__ == "__main__":
    run()
