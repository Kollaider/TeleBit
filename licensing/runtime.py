"""Запуск и остановка рабочих воркеров после проверки лицензии."""

from __future__ import annotations

from app.bybit_trader import bybit_trader
from app.telegram_worker import telegram_worker
from app.ws_hub import hub
from licensing.gate import license_gate


async def start_licensed_workers() -> None:
    """Поднимает Telegram и монитор Bybit один раз за процесс."""
    if license_gate.workers_started:
        return
    status = license_gate.status()
    watermark = status.watermark or status.license_id or "unknown"
    await hub.emit_log("INFO", f"Лицензия {watermark}")
    await telegram_worker.restore()
    bybit_trader.start_monitor()
    license_gate.mark_workers_started()


async def stop_licensed_workers() -> None:
    if not license_gate.workers_started:
        return
    await bybit_trader.stop_monitor()
    await telegram_worker.disconnect()
    license_gate.mark_workers_stopped()
