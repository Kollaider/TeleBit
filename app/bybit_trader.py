"""Обёртка над pybit: проверка ключей и заглушки торговых действий."""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from pybit.unified_trading import HTTP

from app.database import db, utc_now
from app.models import ParsedSignal
from app.ws_hub import hub

log = logging.getLogger("telebit")


class BybitTrader:
    """Реальная проверка баланса и каркас исполнения сделок."""

    def _client(self, api_key: str, api_secret: str, demo: bool) -> HTTP:
        # Демо-счёт Bybit создаётся на основном сайте и ходит на api-demo.bybit.com.
        return HTTP(testnet=False, demo=demo, api_key=api_key, api_secret=api_secret)

    async def check_and_save(self, api_key: str, api_secret: str, demo: bool) -> dict[str, Any]:
        """Сохраняет ключи и делает тестовый get_wallet_balance."""
        key = api_key.strip()
        secret = api_secret.strip()
        if not key or not secret:
            # Пустые поля: берём уже сохранённые ключи.
            key = key or await db.get_setting("bybit_api_key")
            secret = secret or await db.get_setting("bybit_api_secret")
        if not key or not secret:
            raise ValueError("Укажите API Key и API Secret Bybit.")
        assets = await asyncio.to_thread(self._fetch_assets, key, secret, demo)
        balance = float(assets.get("usdt") or 0)
        await db.set_setting("bybit_api_key", key, secret=True)
        await db.set_setting("bybit_api_secret", secret, secret=True)
        await db.set_setting("bybit_demo", "1" if demo else "0")
        await db.set_setting("bybit_testnet", "0")
        await db.set_setting("bybit_connected", "1")
        await db.set_setting("bybit_balance_usdt", str(balance))
        mode = "Demo" if demo else "Mainnet"
        await hub.emit_log("INFO", f"Bybit {mode}: баланс USDT {balance}.")
        return {
            "connected": True,
            "demo": demo,
            "balance_usdt": balance,
            "mode": mode,
            "assets": assets,
        }

    def _fetch_usdt_balance(self, api_key: str, api_secret: str, demo: bool) -> float:
        return float(self._fetch_assets(api_key, api_secret, demo).get("usdt") or 0)

    def _fetch_assets(self, api_key: str, api_secret: str, demo: bool) -> dict[str, Any]:
        client = self._client(api_key, api_secret, demo)
        response = client.get_wallet_balance(accountType="UNIFIED")
        if int(response.get("retCode", -1)) != 0:
            raise RuntimeError(response.get("retMsg") or "Bybit отклонил запрос баланса")
        account = ((response.get("result") or {}).get("list") or [{}])[0]
        coins: list[dict[str, Any]] = []
        usdt = 0.0
        for coin in account.get("coin") or []:
            name = str(coin.get("coin") or "").upper()
            wallet = float(coin.get("walletBalance") or 0)
            equity = float(coin.get("equity") or wallet or 0)
            usd = float(coin.get("usdValue") or 0)
            if wallet == 0 and equity == 0:
                continue
            if name == "USDT":
                usdt = wallet
            coins.append(
                {
                    "coin": name,
                    "wallet": wallet,
                    "equity": equity,
                    "usd": usd,
                }
            )
        if usdt == 0 and account.get("totalWalletBalance") not in (None, ""):
            usdt = float(account.get("totalWalletBalance") or 0)
        coins.sort(key=lambda row: float(row.get("usd") or 0), reverse=True)
        return {
            "total_equity": float(account.get("totalEquity") or 0),
            "total_wallet": float(account.get("totalWalletBalance") or 0),
            "available": float(account.get("totalAvailableBalance") or 0),
            "usdt": usdt,
            "coins": coins,
        }

    async def assets(self) -> dict[str, Any]:
        settings = await db.public_settings()
        empty = {
            "total_equity": 0.0,
            "total_wallet": 0.0,
            "available": 0.0,
            "usdt": float(settings.get("bybit_balance_usdt") or 0),
            "coins": [],
        }
        if not settings["bybit_connected"]:
            return empty
        key = await db.get_setting("bybit_api_key")
        secret = await db.get_setting("bybit_api_secret")
        if not key or not secret:
            return empty
        try:
            data = await asyncio.to_thread(self._fetch_assets, key, secret, bool(settings["bybit_demo"]))
        except Exception as exc:
            log.warning("Не удалось получить assets Bybit: %s", exc)
            return empty
        await db.set_setting("bybit_balance_usdt", str(data.get("usdt") or 0))
        return data

    async def status(self) -> dict[str, Any]:
        settings = await db.public_settings()
        assets = await self.assets()
        return {
            "connected": settings["bybit_connected"],
            "demo": settings["bybit_demo"],
            "testnet": False,
            "balance_usdt": settings["bybit_balance_usdt"] or str(assets.get("usdt") or ""),
            "api_key_mask": settings["bybit_api_key_mask"],
            "api_key_set": settings["bybit_api_key_set"],
            "assets": assets,
        }

    async def execute_signal(self, parsed: ParsedSignal, signal_id: str) -> dict[str, Any]:
        """Заглушка исполнения: пишет сделку в базу и лог, ордер на биржу не отправляет."""
        settings = await db.public_settings()
        trade_id = str(uuid.uuid4())
        qty = self._planned_qty(settings)
        details = {
            "stub": True,
            "action": parsed.action,
            "order_kind": parsed.order_kind,
            "entry": parsed.entry,
            "stop": None if parsed.stop is None else parsed.stop.value,
            "take_profits": [item.level.value for item in parsed.take_profits],
            "leverage": settings["leverage"],
            "risk_mode": settings["risk_mode"],
        }
        status = "recognized"
        if parsed.action == "NEW_ORDER":
            await hub.emit_log(
                "INFO",
                f"Заглушка: открытие {parsed.side} {parsed.symbol} qty≈{qty} USDT, плечо {settings['leverage']}.",
            )
            status = "recognized"
        elif parsed.action == "MODIFY_SL_TP":
            await hub.emit_log("INFO", f"Заглушка: изменение SL/TP по сигналу {signal_id}.")
        elif parsed.action == "CLOSE_PARTIAL":
            await hub.emit_log("INFO", f"Заглушка: частичное закрытие {parsed.close_value}% по {signal_id}.")
        elif parsed.action == "CLOSE_ALL":
            await hub.emit_log("INFO", f"Заглушка: полное закрытие сигнала {signal_id}.")
        elif parsed.action == "BREAKEVEN":
            await hub.emit_log("INFO", f"Заглушка: перевод в безубыток сигнала {signal_id}.")
            status = "breakeven"
        await db.insert_trade(
            {
                "trade_id": trade_id,
                "signal_id": signal_id,
                "created_at": utc_now(),
                "symbol": parsed.symbol,
                "side": parsed.side,
                "qty": qty,
                "status": status,
                "details": details,
            }
        )
        payload = {
            "trade_id": trade_id,
            "signal_id": signal_id,
            "symbol": parsed.symbol,
            "side": parsed.side,
            "status": status,
            "action": parsed.action,
        }
        await hub.broadcast("trade", payload)
        if settings["breakeven_enabled"] and parsed.action == "NEW_ORDER":
            await self.arm_breakeven_stub(signal_id, parsed, settings)
        return payload

    async def arm_breakeven_stub(self, signal_id: str, parsed: ParsedSignal, settings: dict[str, Any]) -> None:
        """Заглушка мониторинга безубытка: только фиксирует намерение в логе."""
        trigger = settings.get("breakeven_trigger") or "tp1"
        offset = settings.get("breakeven_offset_percent") or 0
        if trigger == "tp1":
            text = f"Заглушка BE: сигнал {signal_id} будет переведён в безубыток после TP1, отступ {offset}%."
        else:
            pct = settings.get("breakeven_trigger_percent") or 0
            text = f"Заглушка BE: сигнал {signal_id} после +{pct}% движения, отступ {offset}%."
        await hub.emit_log("INFO", text)

    def _planned_qty(self, settings: dict[str, Any]) -> str:
        if settings.get("risk_mode") == "percent":
            balance = float(settings.get("bybit_balance_usdt") or 0 or 0)
            percent = float(settings.get("risk_percent") or 1)
            value = balance * percent / 100 if balance else percent
            return f"{value:.4f}"
        return f"{float(settings.get('risk_usdt') or 10):.4f}"


bybit_trader = BybitTrader()
