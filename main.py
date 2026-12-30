"""Точка входа FastAPI: lifespan, REST, WebSocket и статика UI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api_routes import router
from app.config import STATIC_DIR, ensure_data_dirs, host, port
from app.bybit_trader import bybit_trader
from app.database import db
from app.market_data import market_data
from app.telegram_worker import telegram_worker
from app.ws_hub import hub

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
    await hub.emit_log("INFO", "TeleBit запущен.")
    await telegram_worker.restore()
    bybit_trader.start_monitor()
    yield
    await bybit_trader.stop_monitor()
    await telegram_worker.disconnect()
    await market_data.close()
    await db.close()


app = FastAPI(title="TeleBit", lifespan=lifespan)
app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


def run() -> None:
    import uvicorn

    uvicorn.run("main:app", host=host(), port=port(), reload=False)


if __name__ == "__main__":
    run()
