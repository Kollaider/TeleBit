"""Рассылка событий UI через WebSocket и запись логов."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket

log = logging.getLogger("telebit")


class WsHub:
    """Держит активные сокеты браузера и шлёт JSON-события."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self._log_sink = None

    def set_log_sink(self, sink) -> None:
        self._log_sink = sink

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._clients.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(websocket)

    async def broadcast(self, kind: str, payload: Any) -> None:
        message = {"type": kind, "payload": payload}
        async with self._lock:
            clients = list(self._clients)
        stale: list[WebSocket] = []
        for client in clients:
            try:
                await client.send_json(message)
            except Exception:
                stale.append(client)
        if stale:
            async with self._lock:
                for client in stale:
                    self._clients.discard(client)

    async def emit_log(self, level: str, message: str) -> None:
        stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        row = {"ts": stamp, "level": level, "message": message}
        if self._log_sink is not None:
            try:
                await self._log_sink(stamp, level, message)
            except Exception:
                log.exception("Не удалось записать лог в базу")
        await self.broadcast("log", row)
        getattr(log, level.lower(), log.info)(message)


hub = WsHub()
