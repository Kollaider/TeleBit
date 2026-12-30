"""Локальный кэш минутных свечей Bybit Linear USDT Perpetual."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable, Awaitable

import aiosqlite
from pybit.unified_trading import HTTP

from app.config import KLINES_DB_PATH, ensure_data_dirs

log = logging.getLogger("telebit")

KLINE_SCHEMA = """
CREATE TABLE IF NOT EXISTS klines_1m (
  symbol TEXT NOT NULL,
  ts INTEGER NOT NULL,
  open REAL NOT NULL,
  high REAL NOT NULL,
  low REAL NOT NULL,
  close REAL NOT NULL,
  volume REAL NOT NULL,
  PRIMARY KEY (symbol, ts)
);
CREATE INDEX IF NOT EXISTS idx_klines_symbol_ts ON klines_1m(symbol, ts);
"""

ProgressCb = Callable[[dict[str, Any]], Awaitable[None]]


def align_minute(ts: int) -> int:
    value = int(ts)
    if value > 10_000_000_000:
        value //= 1000
    return value - (value % 60)


def missing_ranges(existing: set[int], start_ts: int, end_ts: int) -> list[tuple[int, int]]:
    start = align_minute(start_ts)
    end = align_minute(end_ts)
    if end < start:
        return []
    ranges: list[tuple[int, int]] = []
    gap_start: int | None = None
    ts = start
    while ts <= end:
        if ts not in existing:
            if gap_start is None:
                gap_start = ts
        elif gap_start is not None:
            ranges.append((gap_start, ts - 60))
            gap_start = None
        ts += 60
    if gap_start is not None:
        ranges.append((gap_start, end))
    return ranges


class MarketDataStore:
    """Отдельная SQLite-база минутных свечей."""

    def __init__(self) -> None:
        self._db: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()
        self._http: HTTP | None = None
        self.api_calls = 0

    async def connect(self) -> None:
        ensure_data_dirs()
        self._db = await aiosqlite.connect(KLINES_DB_PATH)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode = WAL")
        await self._db.executescript(KLINE_SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("База котировок ещё не открыта")
        return self._db

    def _client(self) -> HTTP:
        if self._http is None:
            self._http = HTTP(testnet=False)
        return self._http

    async def existing_minutes(self, symbol: str, start_ts: int, end_ts: int) -> set[int]:
        cursor = await self.db.execute(
            "SELECT ts FROM klines_1m WHERE symbol = ? AND ts >= ? AND ts <= ?",
            (symbol, align_minute(start_ts), align_minute(end_ts)),
        )
        rows = await cursor.fetchall()
        return {int(row["ts"]) for row in rows}

    async def load_klines(self, symbol: str, start_ts: int, end_ts: int) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            """
            SELECT ts, open, high, low, close, volume
            FROM klines_1m
            WHERE symbol = ? AND ts >= ? AND ts <= ?
            ORDER BY ts ASC
            """,
            (symbol, align_minute(start_ts), align_minute(end_ts)),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def upsert_klines(self, symbol: str, rows: list[tuple[int, float, float, float, float, float]]) -> None:
        if not rows:
            return
        await self.db.executemany(
            """
            INSERT INTO klines_1m(symbol, ts, open, high, low, close, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, ts) DO UPDATE SET
              open = excluded.open,
              high = excluded.high,
              low = excluded.low,
              close = excluded.close,
              volume = excluded.volume
            """,
            [(symbol, ts, o, h, l, c, v) for ts, o, h, l, c, v in rows],
        )
        await self.db.commit()

    async def ensure_klines(
        self,
        symbol: str,
        start_ts: int,
        end_ts: int,
        *,
        progress: ProgressCb | None = None,
    ) -> int:
        """Докачивает недостающие минутные свечи. Возвращает число записанных баров."""
        symbol = (symbol or "").upper()
        start = align_minute(start_ts)
        end = min(align_minute(end_ts), align_minute(int(time.time())))
        if not symbol or end < start:
            return 0
        async with self._lock:
            existing = await self.existing_minutes(symbol, start, end)
            gaps = missing_ranges(existing, start, end)
            written = 0
            total_missing = sum(((b - a) // 60) + 1 for a, b in gaps)
            done_missing = 0
            if progress is not None:
                await progress(
                    {
                        "symbol": symbol,
                        "written": 0,
                        "missing": total_missing,
                        "done": 0 if total_missing else 1,
                    }
                )
            for gap_start, gap_end in gaps:
                cursor_end = gap_end
                while cursor_end >= gap_start:
                    chunk_start = max(gap_start, cursor_end - 999 * 60)
                    bars = await asyncio.to_thread(self._fetch_chunk, symbol, chunk_start, cursor_end)
                    await self.upsert_klines(symbol, bars)
                    written += len(bars)
                    done_missing += ((cursor_end - chunk_start) // 60) + 1
                    if progress is not None:
                        await progress(
                            {
                                "symbol": symbol,
                                "written": written,
                                "missing": total_missing,
                                "done": min(done_missing, total_missing),
                            }
                        )
                    cursor_end = chunk_start - 60
                    await asyncio.sleep(0.12)
            return written

    def _fetch_chunk(self, symbol: str, start_ts: int, end_ts: int) -> list[tuple[int, float, float, float, float, float]]:
        client = self._client()
        last_error = ""
        for attempt in range(5):
            self.api_calls += 1
            response = client.get_kline(
                category="linear",
                symbol=symbol,
                interval=1,
                start=start_ts * 1000,
                end=end_ts * 1000 + 59_000,
                limit=1000,
            )
            ret = int(response.get("retCode", -1))
            if ret == 0:
                rows = []
                for item in (response.get("result") or {}).get("list") or []:
                    if not isinstance(item, (list, tuple)) or len(item) < 6:
                        continue
                    ts = align_minute(int(item[0]))
                    rows.append(
                        (
                            ts,
                            float(item[1]),
                            float(item[2]),
                            float(item[3]),
                            float(item[4]),
                            float(item[5]),
                        )
                    )
                return rows
            last_error = str(response.get("retMsg") or f"retCode={ret}")
            if ret in {10006, 10018}:
                time.sleep(0.6 * (attempt + 1))
                continue
            break
        raise RuntimeError(f"Bybit kline {symbol}: {last_error}")


market_data = MarketDataStore()


async def ensure_klines(
    symbol: str,
    start_ts: int,
    end_ts: int,
    *,
    progress: ProgressCb | None = None,
) -> int:
    return await market_data.ensure_klines(symbol, start_ts, end_ts, progress=progress)
