"""SQLite: настройки, каналы, история сигналов, сделки и логи."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import aiosqlite

from app.config import (
    DB_PATH,
    DEFAULT_GROK_MODEL,
    DEFAULT_LLM_PROVIDER,
    ensure_data_dirs,
    env_bybit_api_key,
    env_bybit_api_secret,
    env_deepseek_api_key,
    env_telegram_api_hash,
    env_telegram_api_id,
    env_xai_api_key,
)
from app.llm import resolve_model, resolve_provider
from app.crypto_store import decrypt_secret, encrypt_secret, mask_secret

_SECRET_KEYS = {
    "telegram_api_hash",
    "xai_api_key",
    "deepseek_api_key",
    "bybit_api_key",
    "bybit_api_secret",
}

_DEFAULTS: dict[str, str] = {
    "telegram_api_id": "",
    "telegram_api_hash": "",
    "xai_api_key": "",
    "deepseek_api_key": "",
    "llm_provider": DEFAULT_LLM_PROVIDER,
    "grok_model": DEFAULT_GROK_MODEL,
    "llm_enabled": "1",
    "bybit_api_key": "",
    "bybit_api_secret": "",
    "bybit_demo": "1",
    "bybit_testnet": "0",
    "bybit_connected": "0",
    "bybit_balance_usdt": "",
    "risk_mode": "percent",
    "risk_basis": "margin",
    "risk_usdt": "10",
    "risk_percent": "1",
    "leverage": "10",
    "breakeven_enabled": "1",
    "breakeven_trigger": "tp1",
    "breakeven_trigger_percent": "1",
    "breakeven_offset_percent": "0.05",
    "one_trade_per_symbol": "1",
    "active_profile_channel_id": "",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channels (
  channel_id TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '',
  username TEXT,
  kind TEXT NOT NULL DEFAULT 'канал',
  enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
  added_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telegram_messages (
  channel_id TEXT NOT NULL,
  msg_id INTEGER NOT NULL,
  reply_to_msg_id INTEGER,
  received_at TEXT NOT NULL,
  text TEXT NOT NULL,
  parse_status TEXT NOT NULL,
  parser TEXT,
  parsed_action TEXT,
  skip_reason TEXT,
  parsed_json TEXT,
  PRIMARY KEY (channel_id, msg_id)
);

CREATE TABLE IF NOT EXISTS signals (
  signal_id TEXT PRIMARY KEY,
  channel_id TEXT NOT NULL,
  telegram_msg_id INTEGER NOT NULL,
  reply_to_msg_id INTEGER,
  parsed_at TEXT NOT NULL,
  parser TEXT NOT NULL,
  confidence REAL NOT NULL,
  action TEXT NOT NULL,
  symbol TEXT,
  side TEXT,
  status TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  UNIQUE (channel_id, telegram_msg_id)
);

CREATE TABLE IF NOT EXISTS trades (
  trade_id TEXT PRIMARY KEY,
  signal_id TEXT,
  created_at TEXT NOT NULL,
  symbol TEXT,
  side TEXT,
  qty TEXT,
  status TEXT NOT NULL,
  pnl REAL NOT NULL DEFAULT 0,
  details TEXT NOT NULL DEFAULT '{}',
  closed_at TEXT
);

CREATE TABLE IF NOT EXISTS logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  level TEXT NOT NULL,
  message TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_profiles (
  channel_id TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '',
  profile_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_history (
  channel_id TEXT NOT NULL,
  msg_id INTEGER NOT NULL,
  date_unixtime INTEGER NOT NULL,
  reply_to_msg_id INTEGER,
  text TEXT NOT NULL,
  PRIMARY KEY (channel_id, msg_id)
);

CREATE TABLE IF NOT EXISTS backtest_runs (
  run_id TEXT PRIMARY KEY,
  channel_id TEXT NOT NULL,
  status TEXT NOT NULL,
  params_json TEXT NOT NULL,
  result_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _to_utc_stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _period_starts_utc() -> tuple[str, str, str]:
    now = datetime.now().astimezone()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    return _to_utc_stamp(today), _to_utc_stamp(week), _to_utc_stamp(month)


class Database:
    """Одно соединение aiosqlite в режиме WAL."""

    def __init__(self) -> None:
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        ensure_data_dirs()
        self._db = await aiosqlite.connect(DB_PATH)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA foreign_keys = ON")
        await self._db.execute("PRAGMA journal_mode = WAL")
        await self._db.executescript(SCHEMA)
        await self._db.commit()
        await self._ensure_trade_columns()
        await self._seed_defaults()

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("База данных ещё не открыта")
        return self._db

    async def _seed_defaults(self) -> None:
        for key, value in _DEFAULTS.items():
            await self.db.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                (key, value),
            )
        # Подхватываем ключи из .env, если в базе ещё пусто.
        if not await self.get_setting("telegram_api_id") and env_telegram_api_id():
            await self.set_setting("telegram_api_id", env_telegram_api_id())
        if not await self.get_setting("telegram_api_hash") and env_telegram_api_hash():
            await self.set_setting("telegram_api_hash", env_telegram_api_hash(), secret=True)
        if not await self.get_setting("xai_api_key") and env_xai_api_key():
            await self.set_setting("xai_api_key", env_xai_api_key(), secret=True)
        if not await self.get_setting("deepseek_api_key") and env_deepseek_api_key():
            await self.set_setting("deepseek_api_key", env_deepseek_api_key(), secret=True)
        if not await self.get_setting("bybit_api_key") and env_bybit_api_key():
            await self.set_setting("bybit_api_key", env_bybit_api_key(), secret=True)
        if not await self.get_setting("bybit_api_secret") and env_bybit_api_secret():
            await self.set_setting("bybit_api_secret", env_bybit_api_secret(), secret=True)
        # Старый флаг testnet больше не используем: демо-счёт Bybit живёт на api-demo.
        if await self.get_setting("bybit_demo") == "":
            await self.set_setting("bybit_demo", "1")
        if await self.get_setting("risk_mode") == "usdt" and await self.get_setting("risk_mode_migrated") != "1":
            await self.set_setting("risk_mode", "percent")
            await self.set_setting("risk_mode_migrated", "1")
        await self.db.commit()

    async def _ensure_trade_columns(self) -> None:
        cursor = await self.db.execute("PRAGMA table_info(trades)")
        columns = {str(row["name"]) for row in await cursor.fetchall()}
        if "closed_at" not in columns:
            await self.db.execute("ALTER TABLE trades ADD COLUMN closed_at TEXT")
            await self.db.execute(
                """
                UPDATE trades
                SET closed_at = created_at
                WHERE closed_at IS NULL AND status IN ('closed_win', 'closed_loss')
                """
            )
            await self.db.commit()

    async def get_setting(self, key: str, default: str = "") -> str:
        cursor = await self.db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cursor.fetchone()
        if row is None:
            return default
        value = str(row["value"])
        if key in _SECRET_KEYS:
            return decrypt_secret(value)
        return value

    async def set_setting(self, key: str, value: str, *, secret: bool = False) -> None:
        stored = encrypt_secret(value) if secret or key in _SECRET_KEYS else value
        await self.db.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, stored),
        )
        await self.db.commit()

    async def get_settings_map(self) -> dict[str, str]:
        cursor = await self.db.execute("SELECT key, value FROM settings")
        rows = await cursor.fetchall()
        result: dict[str, str] = {}
        for row in rows:
            key = str(row["key"])
            value = str(row["value"])
            result[key] = decrypt_secret(value) if key in _SECRET_KEYS else value
        return result

    async def public_settings(self) -> dict[str, Any]:
        raw = await self.get_settings_map()
        provider = resolve_provider(
            raw.get("llm_provider", DEFAULT_LLM_PROVIDER),
            raw.get("grok_model", DEFAULT_GROK_MODEL),
        )
        model = resolve_model(raw.get("grok_model", DEFAULT_GROK_MODEL), provider)
        active_key = raw.get("deepseek_api_key" if provider == "deepseek" else "xai_api_key", "")
        return {
            "telegram_api_id": raw.get("telegram_api_id", ""),
            "telegram_api_hash_set": bool(raw.get("telegram_api_hash")),
            "telegram_api_hash_mask": mask_secret(raw.get("telegram_api_hash", "")),
            "xai_api_key_set": bool(raw.get("xai_api_key")),
            "xai_api_key_mask": mask_secret(raw.get("xai_api_key", "")),
            "deepseek_api_key_set": bool(raw.get("deepseek_api_key")),
            "deepseek_api_key_mask": mask_secret(raw.get("deepseek_api_key", "")),
            "llm_provider": provider,
            "grok_model": model,
            "llm_api_key_set": bool(active_key),
            "llm_api_key_mask": mask_secret(active_key),
            "llm_enabled": raw.get("llm_enabled", "1") == "1",
            "bybit_api_key_set": bool(raw.get("bybit_api_key")),
            "bybit_api_key_mask": mask_secret(raw.get("bybit_api_key", "")),
            "bybit_demo": raw.get("bybit_demo", "1") != "0",
            "bybit_testnet": False,
            "bybit_connected": raw.get("bybit_connected", "0") == "1",
            "bybit_balance_usdt": raw.get("bybit_balance_usdt", ""),
            "risk_mode": raw.get("risk_mode", "percent"),
            "risk_basis": raw.get("risk_basis", "margin") if raw.get("risk_basis") in {"margin", "stop"} else "margin",
            "risk_usdt": float(raw.get("risk_usdt") or 10),
            "risk_percent": float(raw.get("risk_percent") or 1),
            "leverage": int(float(raw.get("leverage") or 10)),
            "breakeven_enabled": raw.get("breakeven_enabled", "1") == "1",
            "breakeven_trigger": raw.get("breakeven_trigger", "tp1"),
            "breakeven_trigger_percent": float(raw.get("breakeven_trigger_percent") or 1),
            "breakeven_offset_percent": float(raw.get("breakeven_offset_percent") or 0.05),
            "one_trade_per_symbol": raw.get("one_trade_per_symbol", "1") == "1",
        }

    async def active_llm(self) -> dict[str, str]:
        settings = await self.public_settings()
        provider = str(settings["llm_provider"])
        model = str(settings["grok_model"])
        api_key = await self.get_setting(
            "deepseek_api_key" if provider == "deepseek" else "xai_api_key"
        )
        return {"provider": provider, "model": model, "api_key": api_key}

    async def save_channels(self, dialogs: list[dict[str, Any]], enabled_ids: set[str]) -> None:
        now = utc_now()
        for row in dialogs:
            channel_id = str(row["id"])
            enabled = 1 if channel_id in enabled_ids else 0
            await self.db.execute(
                """
                INSERT INTO channels(channel_id, title, username, kind, enabled, added_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                  title = excluded.title,
                  username = excluded.username,
                  kind = excluded.kind,
                  enabled = excluded.enabled
                """,
                (
                    channel_id,
                    str(row.get("title") or channel_id),
                    row.get("username"),
                    str(row.get("kind") or "канал"),
                    enabled,
                    now,
                ),
            )
        await self.db.commit()

    async def upsert_channel(self, row: dict[str, Any], *, enabled: bool = True) -> None:
        await self.db.execute(
            """
            INSERT INTO channels(channel_id, title, username, kind, enabled, added_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
              title = excluded.title,
              username = excluded.username,
              kind = excluded.kind,
              enabled = excluded.enabled
            """,
            (
                str(row["id"]),
                str(row.get("title") or row["id"]),
                row.get("username"),
                str(row.get("kind") or "канал"),
                1 if enabled else 0,
                utc_now(),
            ),
        )
        await self.db.commit()

    async def remove_channel(self, channel_id: str) -> None:
        await self.db.execute("DELETE FROM channels WHERE channel_id = ?", (channel_id,))
        await self.db.commit()

    async def list_channels(self) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            "SELECT channel_id, title, username, kind, enabled FROM channels WHERE enabled = 1 ORDER BY title"
        )
        rows = await cursor.fetchall()
        return [
            {
                "id": row["channel_id"],
                "title": row["title"],
                "username": row["username"],
                "kind": row["kind"],
                "enabled": bool(row["enabled"]),
            }
            for row in rows
        ]

    async def enabled_channel_ids(self) -> list[str]:
        cursor = await self.db.execute("SELECT channel_id FROM channels WHERE enabled = 1")
        rows = await cursor.fetchall()
        return [str(row["channel_id"]) for row in rows]

    async def last_telegram_msg_ids(self) -> dict[str, int]:
        cursor = await self.db.execute(
            "SELECT channel_id, MAX(msg_id) AS max_id FROM telegram_messages GROUP BY channel_id"
        )
        rows = await cursor.fetchall()
        return {str(row["channel_id"]): int(row["max_id"] or 0) for row in rows}

    async def message_text(self, channel_id: str, msg_id: int) -> str | None:
        cursor = await self.db.execute(
            "SELECT text FROM telegram_messages WHERE channel_id = ? AND msg_id = ?",
            (channel_id, msg_id),
        )
        row = await cursor.fetchone()
        return None if row is None else str(row["text"])

    async def record_telegram_message(
        self,
        *,
        source: dict[str, Any],
        text: str,
        parse_status: str,
        parser: str = "",
        parsed_action: str = "",
        skip_reason: str = "",
        parsed_json: str = "",
    ) -> None:
        await self.db.execute(
            """
            INSERT INTO telegram_messages(
              channel_id, msg_id, reply_to_msg_id, received_at, text,
              parse_status, parser, parsed_action, skip_reason, parsed_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id, msg_id) DO UPDATE SET
              text = excluded.text,
              parse_status = excluded.parse_status,
              parser = excluded.parser,
              parsed_action = excluded.parsed_action,
              skip_reason = excluded.skip_reason,
              parsed_json = excluded.parsed_json
            """,
            (
                str(source["channel_id"]),
                int(source["telegram_msg_id"]),
                source.get("reply_to_msg_id"),
                utc_now(),
                text,
                parse_status,
                parser,
                parsed_action,
                skip_reason,
                parsed_json,
            ),
        )
        await self.db.commit()

    async def upsert_signal(self, row: dict[str, Any]) -> None:
        await self.db.execute(
            """
            INSERT INTO signals(
              signal_id, channel_id, telegram_msg_id, reply_to_msg_id, parsed_at,
              parser, confidence, action, symbol, side, status, raw_json, text
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id, telegram_msg_id) DO UPDATE SET
              parser = excluded.parser,
              confidence = excluded.confidence,
              action = excluded.action,
              symbol = excluded.symbol,
              side = excluded.side,
              status = excluded.status,
              raw_json = excluded.raw_json,
              text = excluded.text
            """,
            (
                row["signal_id"],
                row["channel_id"],
                int(row["telegram_msg_id"]),
                row.get("reply_to_msg_id"),
                row.get("parsed_at") or utc_now(),
                row.get("parser") or "regex",
                float(row.get("confidence") or 0),
                row.get("action") or "IGNORE",
                row.get("symbol") or "",
                row.get("side") or "",
                row.get("status") or "recognized",
                row.get("raw_json") or "{}",
                row.get("text") or "",
            ),
        )
        await self.db.commit()

    async def update_signal_status(self, signal_id: str, status: str) -> None:
        await self.db.execute("UPDATE signals SET status = ? WHERE signal_id = ?", (status, signal_id))
        await self.db.commit()

    async def trade_by_signal(self, signal_id: str) -> dict[str, Any] | None:
        cursor = await self.db.execute(
            "SELECT * FROM trades WHERE signal_id = ? ORDER BY created_at DESC LIMIT 1",
            (signal_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        item = dict(row)
        try:
            item["details"] = json.loads(item.get("details") or "{}")
        except json.JSONDecodeError:
            item["details"] = {}
        return item

    def _trade_from_row(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        try:
            item["details"] = json.loads(item.get("details") or "{}")
        except json.JSONDecodeError:
            item["details"] = {}
        return item

    async def list_open_trades(self) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            """
            SELECT * FROM trades
            WHERE status IN ('executed', 'recognized', 'breakeven', 'pending')
            ORDER BY created_at DESC
            """
        )
        rows = await cursor.fetchall()
        return [self._trade_from_row(row) for row in rows]

    async def list_trades(self) -> list[dict[str, Any]]:
        cursor = await self.db.execute("SELECT * FROM trades ORDER BY created_at ASC")
        rows = await cursor.fetchall()
        return [self._trade_from_row(row) for row in rows]

    async def signal_row_for_message(self, channel_id: str, msg_id: int) -> dict[str, Any] | None:
        cursor = await self.db.execute(
            "SELECT * FROM signals WHERE channel_id = ? AND telegram_msg_id = ?",
            (channel_id, msg_id),
        )
        row = await cursor.fetchone()
        return None if row is None else dict(row)

    async def recent_open_signals(self, channel_id: str, limit: int = 20) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            """
            SELECT * FROM signals
            WHERE channel_id = ? AND action = 'NEW_ORDER' AND status IN ('recognized', 'executed', 'breakeven')
            ORDER BY parsed_at DESC
            LIMIT ?
            """,
            (channel_id, limit),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def insert_trade(self, row: dict[str, Any]) -> None:
        await self.db.execute(
            """
            INSERT INTO trades(trade_id, signal_id, created_at, symbol, side, qty, status, pnl, details)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["trade_id"],
                row.get("signal_id"),
                row.get("created_at") or utc_now(),
                row.get("symbol") or "",
                row.get("side") or "",
                str(row.get("qty") or ""),
                row.get("status") or "recognized",
                float(row.get("pnl") or 0),
                json.dumps(row.get("details") or {}, ensure_ascii=False),
            ),
        )
        await self.db.commit()

    async def update_trade_status(self, trade_id: str, status: str, details: dict[str, Any] | None = None) -> None:
        closed_at = utc_now() if status in {"closed_win", "closed_loss"} else None
        if details is None:
            if closed_at:
                await self.db.execute(
                    "UPDATE trades SET status = ?, closed_at = COALESCE(closed_at, ?) WHERE trade_id = ?",
                    (status, closed_at, trade_id),
                )
            else:
                await self.db.execute("UPDATE trades SET status = ? WHERE trade_id = ?", (status, trade_id))
        elif closed_at:
            await self.db.execute(
                "UPDATE trades SET status = ?, details = ?, closed_at = COALESCE(closed_at, ?) WHERE trade_id = ?",
                (status, json.dumps(details, ensure_ascii=False), closed_at, trade_id),
            )
        else:
            await self.db.execute(
                "UPDATE trades SET status = ?, details = ? WHERE trade_id = ?",
                (status, json.dumps(details, ensure_ascii=False), trade_id),
            )
        await self.db.commit()

    async def save_closed_trade(
        self,
        trade_id: str,
        status: str,
        pnl: float,
        details: dict[str, Any],
        closed_at: str | None = None,
    ) -> None:
        stamp = closed_at or utc_now()
        await self.db.execute(
            """
            UPDATE trades
            SET status = ?, pnl = ?, details = ?, closed_at = ?
            WHERE trade_id = ?
            """,
            (status, float(pnl), json.dumps(details, ensure_ascii=False), stamp, trade_id),
        )
        await self.db.commit()

    async def list_recent_signals(self, limit: int = 50) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            """
            SELECT s.*, t.status AS trade_status, t.trade_id, t.pnl, t.closed_at
            FROM signals s
            LEFT JOIN trades t ON t.signal_id = s.signal_id
            ORDER BY s.parsed_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cursor.fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["parsed"] = json.loads(item.get("raw_json") or "{}")
            except json.JSONDecodeError:
                item["parsed"] = {}
            result.append(item)
        return result

    async def dashboard_stats(self) -> dict[str, Any]:
        signals = await self.db.execute("SELECT COUNT(*) AS n FROM signals")
        total_signals = int((await signals.fetchone())["n"])
        opened = await self.db.execute(
            "SELECT COUNT(*) AS n FROM trades WHERE status IN ('executed', 'recognized', 'breakeven')"
        )
        open_positions = int((await opened.fetchone())["n"])
        closed_rows = await self._closed_result_rows()
        pnl = sum(float(row["pnl"] or 0) for row in closed_rows)
        closed_n = len(closed_rows)
        win_n = sum(1 for row in closed_rows if float(row["pnl"] or 0) > 0)
        winrate = round((win_n / closed_n) * 100, 1) if closed_n else 0.0
        today_start, week_start, month_start = _period_starts_utc()
        return {
            "total_signals": total_signals,
            "open_positions": open_positions,
            "pnl_usdt": round(pnl, 4),
            "pnl_today": await self._closed_pnl_since(today_start),
            "pnl_week": await self._closed_pnl_since(week_start),
            "pnl_month": await self._closed_pnl_since(month_start),
            "winrate": winrate,
            "pnl_series": await self.closed_pnl_series(30),
        }

    async def _closed_result_rows(self) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            """
            SELECT t.pnl, COALESCE(t.closed_at, t.created_at) AS closed_at
            FROM trades t
            LEFT JOIN signals s ON s.signal_id = t.signal_id
            WHERE t.status IN ('closed_win', 'closed_loss')
              AND (s.action IS NULL OR s.action = 'NEW_ORDER')
            """
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def _closed_pnl_since(self, since_utc: str) -> float:
        row = await self.db.execute(
            """
            SELECT COALESCE(SUM(t.pnl), 0) AS pnl
            FROM trades t
            LEFT JOIN signals s ON s.signal_id = t.signal_id
            WHERE t.status IN ('closed_win', 'closed_loss')
              AND (s.action IS NULL OR s.action = 'NEW_ORDER')
              AND COALESCE(t.closed_at, t.created_at) >= ?
            """,
            (since_utc,),
        )
        return round(float((await row.fetchone())["pnl"]), 4)

    async def closed_pnl_series(self, days: int = 30) -> list[dict[str, Any]]:
        now = datetime.now().astimezone()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=max(1, days) - 1)
        buckets = {
            (start + timedelta(days=offset)).date().isoformat(): 0.0
            for offset in range(max(1, days))
        }
        for row in await self._closed_result_rows():
            stamp = str(row.get("closed_at") or "")
            if not stamp:
                continue
            try:
                local_day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()
            except ValueError:
                continue
            if local_day in buckets:
                buckets[local_day] += float(row.get("pnl") or 0)
        return [{"date": day, "pnl": round(value, 4)} for day, value in buckets.items()]

    async def add_log(self, ts: str, level: str, message: str) -> None:
        await self.db.execute(
            "INSERT INTO logs(ts, level, message) VALUES (?, ?, ?)",
            (ts, level, message),
        )
        await self.db.execute(
            "DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT 500)"
        )
        await self.db.commit()

    async def recent_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            "SELECT ts, level, message FROM logs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in reversed(rows)]

    async def save_channel_profile(self, channel_id: str, title: str, profile: dict[str, Any]) -> None:
        now = utc_now()
        payload = dict(profile)
        payload["channel_id"] = channel_id
        payload["title"] = title
        payload["updated_at"] = now
        await self.db.execute(
            """
            INSERT INTO channel_profiles(channel_id, title, profile_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
              title = excluded.title,
              profile_json = excluded.profile_json,
              updated_at = excluded.updated_at
            """,
            (channel_id, title, json.dumps(payload, ensure_ascii=False), now),
        )
        await self.set_setting("active_profile_channel_id", channel_id)
        await self.db.commit()

    async def get_channel_profile(self, channel_id: str) -> dict[str, Any] | None:
        cursor = await self.db.execute(
            "SELECT channel_id, title, profile_json, updated_at FROM channel_profiles WHERE channel_id = ?",
            (channel_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return self._profile_from_row(row)

    async def get_active_channel_profile(self) -> dict[str, Any] | None:
        channel_id = await self.get_setting("active_profile_channel_id")
        if channel_id:
            found = await self.get_channel_profile(channel_id)
            if found:
                return found
        cursor = await self.db.execute(
            "SELECT channel_id, title, profile_json, updated_at FROM channel_profiles ORDER BY updated_at DESC LIMIT 1"
        )
        row = await cursor.fetchone()
        return None if row is None else self._profile_from_row(row)

    async def list_channel_profiles(self) -> list[dict[str, Any]]:
        cursor = await self.db.execute(
            "SELECT channel_id, title, profile_json, updated_at FROM channel_profiles ORDER BY updated_at DESC"
        )
        rows = await cursor.fetchall()
        return [self._profile_from_row(row) for row in rows]

    def _profile_from_row(self, row: aiosqlite.Row) -> dict[str, Any]:
        try:
            payload = json.loads(str(row["profile_json"] or "{}"))
        except json.JSONDecodeError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        payload["channel_id"] = str(row["channel_id"])
        payload["title"] = str(row["title"] or payload.get("title") or "")
        payload["updated_at"] = str(row["updated_at"] or "")
        return payload

    async def replace_channel_history(self, channel_id: str, messages: list[dict[str, Any]]) -> None:
        await self.db.execute("DELETE FROM channel_history WHERE channel_id = ?", (channel_id,))
        await self.db.executemany(
            """
            INSERT INTO channel_history(channel_id, msg_id, date_unixtime, reply_to_msg_id, text)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    channel_id,
                    int(item["msg_id"]),
                    int(item["date_unixtime"]),
                    item.get("reply_to_msg_id"),
                    str(item["text"]),
                )
                for item in messages
            ],
        )
        await self.db.commit()

    async def list_channel_history(
        self,
        channel_id: str,
        limit: int = 0,
        since_ts: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["channel_id = ?"]
        params: list[Any] = [channel_id]
        if since_ts and since_ts > 0:
            clauses.append("date_unixtime >= ?")
            params.append(int(since_ts))
        sql = f"""
            SELECT msg_id, date_unixtime, reply_to_msg_id, text
            FROM channel_history
            WHERE {' AND '.join(clauses)}
            ORDER BY date_unixtime ASC, msg_id ASC
        """
        if limit and limit > 0:
            sql += " LIMIT ?"
            params.append(int(limit))
        cursor = await self.db.execute(sql, params)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def channel_history_latest_ts(self, channel_id: str) -> int:
        cursor = await self.db.execute(
            "SELECT MAX(date_unixtime) AS ts FROM channel_history WHERE channel_id = ?",
            (channel_id,),
        )
        row = await cursor.fetchone()
        return int(row["ts"] or 0) if row else 0

    async def channel_history_count(self, channel_id: str) -> int:
        cursor = await self.db.execute(
            "SELECT COUNT(*) AS n FROM channel_history WHERE channel_id = ?",
            (channel_id,),
        )
        row = await cursor.fetchone()
        return int(row["n"] if row else 0)

    async def create_backtest_run(self, run_id: str, channel_id: str, params: dict[str, Any]) -> None:
        now = utc_now()
        await self.db.execute(
            """
            INSERT INTO backtest_runs(run_id, channel_id, status, params_json, result_json, error, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (run_id, channel_id, "queued", json.dumps(params, ensure_ascii=False), None, None, now, now),
        )
        await self.db.commit()

    async def update_backtest_run(
        self,
        run_id: str,
        *,
        status: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        await self.db.execute(
            """
            UPDATE backtest_runs
            SET status = ?, result_json = ?, error = ?, updated_at = ?
            WHERE run_id = ?
            """,
            (
                status,
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                error,
                utc_now(),
                run_id,
            ),
        )
        await self.db.commit()

    async def fail_stale_backtest_runs(self) -> None:
        await self.db.execute(
            """
            UPDATE backtest_runs
            SET status = 'error', error = ?, updated_at = ?
            WHERE status IN ('queued', 'running')
            """,
            ("Прогон прерван перезапуском сервера", utc_now()),
        )
        await self.db.commit()

    async def get_backtest_run(self, run_id: str) -> dict[str, Any] | None:
        cursor = await self.db.execute("SELECT * FROM backtest_runs WHERE run_id = ?", (run_id,))
        row = await cursor.fetchone()
        if row is None:
            return None
        item = dict(row)
        try:
            item["params"] = json.loads(item.get("params_json") or "{}")
        except json.JSONDecodeError:
            item["params"] = {}
        try:
            item["result"] = json.loads(item["result_json"]) if item.get("result_json") else None
        except json.JSONDecodeError:
            item["result"] = None
        return item


db = Database()
