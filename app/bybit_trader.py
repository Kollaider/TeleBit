"""Исполнение сигналов на Bybit Unified: демо или mainnet."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any

from pybit.unified_trading import HTTP

from app.database import db, utc_now
from app.models import ParsedSignal
from app.validate import entry_anchor
from app.ws_hub import hub

log = logging.getLogger("telebit")

_OPEN_STATUSES = {"executed", "recognized", "breakeven", "pending"}
_CLOSED_STATUSES = {"closed_win", "closed_loss"}
_QTY_MATCH_RATIO = 0.99


def round_step(value: float, step: str | float, *, down: bool = True) -> str:
    step_d = Decimal(str(step or "0.001"))
    if step_d <= 0:
        step_d = Decimal("0.001")
    value_d = Decimal(str(value))
    units = (value_d / step_d).to_integral_value(rounding=ROUND_DOWN if down else ROUND_HALF_UP)
    return format(units * step_d, "f")


def margin_usdt(settings: dict[str, Any]) -> float:
    if settings.get("risk_mode", "percent") == "percent":
        balance = float(settings.get("bybit_balance_usdt") or 0)
        percent = float(settings.get("risk_percent") or 1)
        return max(0.0, balance * percent / 100.0)
    return max(0.0, float(settings.get("risk_usdt") or 10))


def stop_distance_ratio(entry: float | None, stop: float | None) -> float | None:
    if entry is None or stop is None:
        return None
    price = float(entry)
    level = float(stop)
    if price <= 0 or level <= 0:
        return None
    distance = abs(price - level) / price
    return distance if distance > 0 else None


def position_notional_usdt(
    settings: dict[str, Any],
    leverage: int,
    entry: float | None = None,
    stop: float | None = None,
) -> float:
    budget = margin_usdt(settings)
    lev = max(1, int(leverage or 1))
    if str(settings.get("risk_basis") or "margin") == "stop":
        distance = stop_distance_ratio(entry, stop)
        if distance:
            notional = budget / distance
        else:
            notional = budget * lev
    else:
        notional = budget * lev
    balance = float(settings.get("bybit_balance_usdt") or 0)
    if balance > 0:
        notional = min(notional, balance * lev)
    return max(0.0, notional)


def position_margin_usdt(
    settings: dict[str, Any],
    leverage: int,
    entry: float | None = None,
    stop: float | None = None,
) -> float:
    lev = max(1, int(leverage or 1))
    return position_notional_usdt(settings, lev, entry, stop) / lev


def split_tp_quantities(qty: str, count: int, step: str | float) -> list[str]:
    if count <= 0:
        return []
    total = Decimal(str(qty or "0"))
    step_d = Decimal(str(step or "0.001"))
    if step_d <= 0:
        step_d = Decimal("0.001")
    if total <= 0:
        return []
    share = (total / Decimal(count)).quantize(step_d, rounding=ROUND_DOWN)
    parts: list[str] = []
    remaining = total
    for index in range(count):
        if index == count - 1:
            parts.append(format(remaining, "f"))
            break
        use = share if share > 0 else remaining
        if use > remaining:
            use = remaining
        parts.append(format(use, "f"))
        remaining -= use
        if remaining <= 0:
            break
    return [part for part in parts if Decimal(part) > 0]


def symbol_has_exposure(
    symbol: str,
    *,
    positions: list[dict[str, Any]],
    trades: list[dict[str, Any]],
    orders: list[dict[str, Any]] | None = None,
) -> bool:
    wanted = (symbol or "").strip().upper()
    if not wanted:
        return False
    for item in positions:
        if str(item.get("symbol") or "").upper() == wanted and float(item.get("size") or 0) > 0:
            return True
    for trade in trades:
        if str(trade.get("symbol") or "").upper() != wanted:
            continue
        if str(trade.get("status") or "") in _OPEN_STATUSES:
            return True
    for order in orders or []:
        order_symbol = str(order.get("symbol") or wanted).upper()
        if order_symbol == wanted:
            return True
    return False


def stamp_to_ms(stamp: str | None) -> int:
    if not stamp:
        return 0
    text = str(stamp).replace("Z", "+00:00")
    try:
        return int(datetime.fromisoformat(text).timestamp() * 1000)
    except ValueError:
        return 0


def ms_to_stamp(value: int) -> str:
    return (
        datetime.fromtimestamp(max(0, int(value)) / 1000, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def closed_pnl_close_ms(row: dict[str, Any]) -> int:
    created = int(row.get("createdTime") or 0)
    updated = int(row.get("updatedTime") or 0)
    return max(created, updated)


def match_closed_pnl(
    rows: list[dict[str, Any]],
    *,
    since_ms: int,
    until_ms: int | None = None,
    qty: float | None = None,
    used_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    """Собрать realized PnL сделки из записей Bybit closed PnL."""
    taken = used_ids or set()
    selected: list[dict[str, Any]] = []
    closed_size = 0.0
    target = float(qty or 0)
    ordered = sorted(rows, key=closed_pnl_close_ms)
    for row in ordered:
        order_id = str(row.get("orderId") or "")
        if order_id and order_id in taken:
            continue
        close_ms = closed_pnl_close_ms(row)
        if close_ms <= 0 or close_ms < since_ms:
            continue
        if until_ms is not None and close_ms >= until_ms:
            continue
        selected.append(row)
        closed_size += float(row.get("closedSize") or row.get("qty") or 0)
        if target > 0 and closed_size + 1e-12 >= target * _QTY_MATCH_RATIO:
            break
    if not selected:
        return None
    if target > 0 and closed_size + 1e-12 < target * _QTY_MATCH_RATIO:
        return None
    pnl = sum(float(row.get("closedPnl") or 0) for row in selected)
    close_ms = max(closed_pnl_close_ms(row) for row in selected)
    ids = [str(row.get("orderId") or "") for row in selected if row.get("orderId")]
    return {"pnl": pnl, "closed_at": ms_to_stamp(close_ms), "ids": ids, "closed_size": closed_size}


def closed_trade_status(pnl: float) -> str:
    return "closed_win" if float(pnl) > 0 else "closed_loss"


class BybitTrader:
    """Проверка ключей, выставление ордеров и сопровождение позиций."""

    def __init__(self) -> None:
        self._monitor_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._last_reconcile_at = 0.0
        self._pnl_wait_logged: set[str] = set()

    def _client(self, api_key: str, api_secret: str, demo: bool) -> HTTP:
        return HTTP(testnet=False, demo=demo, api_key=api_key, api_secret=api_secret)

    async def _creds(self) -> tuple[str, str, bool]:
        settings = await db.public_settings()
        key = await db.get_setting("bybit_api_key")
        secret = await db.get_setting("bybit_api_secret")
        if not settings["bybit_connected"] or not key or not secret:
            raise RuntimeError("Bybit не подключён")
        return key, secret, bool(settings["bybit_demo"])

    def _ok(self, response: dict[str, Any], action: str) -> dict[str, Any]:
        if int(response.get("retCode", -1)) != 0:
            raise RuntimeError(f"{action}: {response.get('retMsg') or response}")
        return response.get("result") or {}

    async def check_and_save(self, api_key: str, api_secret: str, demo: bool) -> dict[str, Any]:
        key = api_key.strip()
        secret = api_secret.strip()
        if not key or not secret:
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
            coins.append({"coin": name, "wallet": wallet, "equity": equity, "usd": usd})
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

    def _fetch_positions(self, api_key: str, api_secret: str, demo: bool) -> list[dict[str, Any]]:
        client = self._client(api_key, api_secret, demo)
        response = client.get_positions(category="linear", settleCoin="USDT")
        result = self._ok(response, "Позиции")
        rows = []
        for item in result.get("list") or []:
            size = float(item.get("size") or 0)
            if size <= 0:
                continue
            rows.append(
                {
                    "symbol": str(item.get("symbol") or ""),
                    "side": str(item.get("side") or ""),
                    "size": size,
                    "avg_price": float(item.get("avgPrice") or 0),
                    "mark_price": float(item.get("markPrice") or 0),
                    "leverage": str(item.get("leverage") or ""),
                    "unrealised_pnl": float(item.get("unrealisedPnl") or 0),
                    "stop_loss": item.get("stopLoss") or "",
                    "take_profit": item.get("takeProfit") or "",
                }
            )
        return rows

    def _fetch_open_orders(
        self, api_key: str, api_secret: str, demo: bool, symbol: str
    ) -> list[dict[str, Any]]:
        client = self._client(api_key, api_secret, demo)
        response = client.get_open_orders(category="linear", symbol=symbol)
        result = self._ok(response, "Открытые ордера")
        return list(result.get("list") or [])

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

    async def positions(self) -> list[dict[str, Any]]:
        loaded = await self._load_positions()
        return loaded or []

    async def _load_positions(self) -> list[dict[str, Any]] | None:
        settings = await db.public_settings()
        if not settings["bybit_connected"]:
            return []
        key = await db.get_setting("bybit_api_key")
        secret = await db.get_setting("bybit_api_secret")
        if not key or not secret:
            return []
        try:
            return await asyncio.to_thread(self._fetch_positions, key, secret, bool(settings["bybit_demo"]))
        except Exception as exc:
            log.warning("Не удалось получить позиции Bybit: %s", exc)
            return None

    async def status(self) -> dict[str, Any]:
        settings = await db.public_settings()
        assets = await self.assets()
        positions = await self.positions()
        return {
            "connected": settings["bybit_connected"],
            "demo": settings["bybit_demo"],
            "testnet": False,
            "balance_usdt": settings["bybit_balance_usdt"] or str(assets.get("usdt") or ""),
            "api_key_mask": settings["bybit_api_key_mask"],
            "api_key_set": settings["bybit_api_key_set"],
            "assets": assets,
            "positions": positions,
        }

    def start_monitor(self) -> None:
        if self._monitor_task is None or self._monitor_task.done():
            self._monitor_task = asyncio.create_task(self._monitor_loop())

    async def stop_monitor(self) -> None:
        if self._monitor_task is not None:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
            self._monitor_task = None

    async def execute_signal(
        self,
        parsed: ParsedSignal,
        signal_id: str,
        *,
        leverage: int | None = None,
    ) -> dict[str, Any]:
        settings = await db.public_settings()
        trade_id = str(uuid.uuid4())
        lev = int(leverage or settings["leverage"] or 10)
        details: dict[str, Any] = {
            "stub": False,
            "action": parsed.action,
            "order_kind": parsed.order_kind,
            "entry": parsed.entry,
            "entry_from": parsed.entry_from,
            "entry_to": parsed.entry_to,
            "stop": None if parsed.stop is None else parsed.stop.value,
            "take_profits": [item.level.value for item in parsed.take_profits],
            "leverage": lev,
            "risk_mode": settings["risk_mode"],
        }
        try:
            if parsed.action == "NEW_ORDER":
                async with self._lock:
                    if settings.get("one_trade_per_symbol") and await self._instrument_busy(parsed.symbol):
                        status = "skipped"
                        details["skip_reason"] = "duplicate_symbol"
                        await hub.emit_log(
                            "WARNING",
                            f"Bybit: {parsed.symbol} уже открыт или в ожидании, повторная сделка пропущена.",
                        )
                    else:
                        result = await self._open_position(parsed, trade_id, lev, settings)
                        details.update(result)
                        status = "executed" if result.get("filled") else "pending"
                        await hub.emit_log(
                            "INFO",
                            f"Bybit: {parsed.side} {parsed.symbol} qty={result.get('qty')} "
                            f"{'исполнен' if result.get('filled') else 'лимит выставлен'}, плечо {lev}.",
                        )
            elif parsed.action == "CLOSE_ALL":
                open_trade = next(
                    (
                        item
                        for item in await db.list_open_trades()
                        if str(item.get("symbol") or "") == str(parsed.symbol or "")
                    ),
                    None,
                )
                result = await self._close_position(parsed.symbol, parsed.side, 100)
                realized = await self._await_closed_match(
                    open_trade
                    or {
                        "symbol": parsed.symbol,
                        "qty": result.get("qty"),
                        "created_at": utc_now(),
                    }
                )
                if realized is not None:
                    result["pnl"] = realized["pnl"]
                    details["pnl_source"] = "bybit_closed"
                    details["closed_pnl_ids"] = realized["ids"]
                details.update(result)
                status = closed_trade_status(float(result.get("pnl") or 0))
                await hub.emit_log("INFO", f"Bybit: закрытие {parsed.symbol}.")
            elif parsed.action == "CLOSE_PARTIAL":
                percent = float(parsed.close_value or 50)
                result = await self._close_position(parsed.symbol, parsed.side, percent)
                details.update(result)
                status = "executed"
                await hub.emit_log("INFO", f"Bybit: частичное закрытие {percent}% {parsed.symbol}.")
            elif parsed.action in {"BREAKEVEN", "MODIFY_SL_TP"}:
                result = await self._modify_stops(parsed, settings)
                details.update(result)
                status = "breakeven" if parsed.action == "BREAKEVEN" else "executed"
                await hub.emit_log("INFO", f"Bybit: обновлены SL/TP по {parsed.symbol}.")
            else:
                status = "recognized"
        except Exception as exc:
            status = "error"
            details["error"] = str(exc)
            await hub.emit_log("ERROR", f"Bybit: {exc}")
            log.exception("Исполнение сигнала %s не удалось", signal_id)

        await db.insert_trade(
            {
                "trade_id": trade_id,
                "signal_id": signal_id,
                "created_at": utc_now(),
                "symbol": parsed.symbol,
                "side": parsed.side,
                "qty": str(details.get("qty") or ""),
                "status": status,
                "pnl": float(details.get("pnl") or 0),
                "details": details,
            }
        )
        if status in {"executed", "pending", "breakeven", "closed_win", "closed_loss", "error", "skipped"}:
            await db.update_signal_status(signal_id, status if status != "pending" else "recognized")
        payload = {
            "trade_id": trade_id,
            "signal_id": signal_id,
            "symbol": parsed.symbol,
            "side": parsed.side,
            "status": status,
            "action": parsed.action,
        }
        await hub.broadcast("trade", payload)
        return payload

    async def _instrument_busy(self, symbol: str) -> bool:
        loaded = await self._load_positions()
        if loaded is None:
            return True
        positions = loaded
        trades = await db.list_open_trades()
        orders: list[dict[str, Any]] = []
        settings = await db.public_settings()
        if settings["bybit_connected"]:
            key = await db.get_setting("bybit_api_key")
            secret = await db.get_setting("bybit_api_secret")
            if key and secret:
                try:
                    orders = await asyncio.to_thread(
                        self._fetch_open_orders,
                        key,
                        secret,
                        bool(settings["bybit_demo"]),
                        symbol,
                    )
                except Exception as exc:
                    log.warning("Не удалось получить открытые ордера %s: %s", symbol, exc)
        return symbol_has_exposure(symbol, positions=positions, trades=trades, orders=orders)

    async def _open_position(
        self,
        parsed: ParsedSignal,
        trade_id: str,
        leverage: int,
        settings: dict[str, Any],
    ) -> dict[str, Any]:
        key, secret, demo = await self._creds()
        return await asyncio.to_thread(self._open_position_sync, key, secret, demo, parsed, trade_id, leverage, settings)

    def _open_position_sync(
        self,
        key: str,
        secret: str,
        demo: bool,
        parsed: ParsedSignal,
        trade_id: str,
        leverage: int,
        settings: dict[str, Any],
    ) -> dict[str, Any]:
        client = self._client(key, secret, demo)
        symbol = parsed.symbol
        spec = self._instrument(client, symbol)
        last = self._last_price(client, symbol)
        entry = entry_anchor(parsed) or last
        market = bool(parsed.open_at_market or parsed.order_kind == "MARKET" or entry_anchor(parsed) is None)
        price = last if market else float(entry)
        stop = parsed.stop.value if parsed.stop and parsed.stop.kind == "price" else None
        qty = self._qty(settings, leverage, price, spec, stop)
        self._ensure_leverage(client, symbol, leverage)
        tps = [item.level.value for item in parsed.take_profits if item.level.kind == "price"]
        tick = spec["tick"]
        order_kwargs: dict[str, Any] = {
            "category": "linear",
            "symbol": symbol,
            "side": "Buy" if parsed.side == "BUY" else "Sell",
            "orderType": "Market" if market else "Limit",
            "qty": qty,
            "orderLinkId": trade_id[:36],
            "positionIdx": 0,
        }
        if not market:
            order_kwargs["price"] = round_step(price, tick, down=parsed.side == "BUY")
            order_kwargs["timeInForce"] = "GTC"
        if stop is not None:
            order_kwargs["stopLoss"] = round_step(stop, tick, down=parsed.side == "SELL")
        multi_tp = len(tps) > 1
        if tps and not multi_tp:
            order_kwargs["takeProfit"] = round_step(tps[0], tick, down=parsed.side == "BUY")
        if stop is not None or (tps and not multi_tp):
            order_kwargs["tpslMode"] = "Full"
        placed = self._ok(client.place_order(**order_kwargs), "Ордер")
        filled = market
        extra_ids: list[str] = []
        tps_placed = bool(tps) and not multi_tp
        if filled and multi_tp:
            extra_ids = self._place_partial_tps(client, parsed.symbol, parsed.side, qty, tps, spec)
            tps_placed = True
        return {
            "qty": qty,
            "price": price,
            "order_id": placed.get("orderId"),
            "filled": filled,
            "tp_order_ids": extra_ids,
            "tp1": tps[0] if tps else None,
            "tps_placed": tps_placed,
            "be_armed": False,
        }

    def _place_partial_tps(
        self,
        client: HTTP,
        symbol: str,
        side: str,
        qty: str,
        tps: list[float],
        spec: dict[str, Any],
    ) -> list[str]:
        ids: list[str] = []
        close_side = "Sell" if side == "BUY" else "Buy"
        quantities = split_tp_quantities(qty, len(tps), spec["qty_step"])
        for tp, part_qty in zip(tps, quantities, strict=False):
            if Decimal(part_qty) <= 0:
                continue
            placed = self._ok(
                client.place_order(
                    category="linear",
                    symbol=symbol,
                    side=close_side,
                    orderType="Limit",
                    qty=part_qty,
                    price=round_step(tp, spec["tick"], down=side == "BUY"),
                    timeInForce="GTC",
                    reduceOnly=True,
                    positionIdx=0,
                ),
                "Тейк-профит",
            )
            ids.append(str(placed.get("orderId") or ""))
        return ids

    async def _ensure_trade_take_profits(self, trade: dict[str, Any], pos: dict[str, Any]) -> dict[str, Any]:
        details = dict(trade.get("details") or {})
        tps = [float(value) for value in (details.get("take_profits") or []) if value]
        if len(tps) <= 1 or details.get("tps_placed"):
            return details
        key, secret, demo = await self._creds()
        qty = str(pos.get("size") or details.get("qty") or trade.get("qty") or "")
        side = "BUY" if str(pos.get("side") or trade.get("side") or "") in {"Buy", "BUY"} else "SELL"
        symbol = str(pos.get("symbol") or trade.get("symbol") or "")

        def _place() -> list[str]:
            client = self._client(key, secret, demo)
            spec = self._instrument(client, symbol)
            return self._place_partial_tps(client, symbol, side, qty, tps, spec)

        details["tp_order_ids"] = await asyncio.to_thread(_place)
        details["tps_placed"] = True
        await hub.emit_log("INFO", f"Bybit: выставлены {len(tps)} TP по {symbol}.")
        return details

    async def close_symbol(self, symbol: str) -> dict[str, Any]:
        result = await self._close_position(symbol, "", 100)
        trades = await db.list_open_trades()
        for trade in trades:
            if str(trade.get("symbol") or "") != symbol:
                continue
            details = dict(trade.get("details") or {})
            details["closed_manually"] = True
            realized = await self._await_closed_match(trade)
            if realized is not None:
                pnl = float(realized["pnl"])
                details["pnl_source"] = "bybit_closed"
                details["closed_pnl_ids"] = realized["ids"]
                closed_at = realized["closed_at"]
            else:
                pnl = float(result.get("pnl") or 0)
                details["pnl_source"] = "unrealised_fallback"
                closed_at = utc_now()
            status = closed_trade_status(pnl)
            details["pnl"] = pnl
            await db.save_closed_trade(trade["trade_id"], status, pnl, details, closed_at)
            if trade.get("signal_id"):
                await db.update_signal_status(str(trade["signal_id"]), status)
        await hub.emit_log("INFO", f"Bybit: позиция {symbol} закрыта вручную.")
        await hub.broadcast("stats", await db.dashboard_stats())
        await hub.broadcast("bybit", await self.status())
        return result

    async def _close_position(self, symbol: str, side: str, percent: float) -> dict[str, Any]:
        key, secret, demo = await self._creds()
        return await asyncio.to_thread(self._close_position_sync, key, secret, demo, symbol, side, percent)

    def _close_position_sync(
        self,
        key: str,
        secret: str,
        demo: bool,
        symbol: str,
        side: str,
        percent: float,
    ) -> dict[str, Any]:
        client = self._client(key, secret, demo)
        positions = self._fetch_positions(key, secret, demo)
        wanted = (symbol or "").upper()
        pos = next((item for item in positions if item["symbol"] == wanted), None)
        if pos is None and wanted:
            pos = next((item for item in positions if item["symbol"] == wanted), None)
        if pos is None and len(positions) == 1 and not wanted:
            pos = positions[0]
        if pos is None:
            raise RuntimeError(f"Нет открытой позиции {symbol or ''}".strip())
        spec = self._instrument(client, pos["symbol"])
        close_qty = float(pos["size"]) * max(1.0, min(100.0, percent)) / 100.0
        qty = round_step(close_qty, spec["qty_step"], down=True)
        if Decimal(qty) <= 0:
            qty = round_step(float(pos["size"]), spec["qty_step"], down=True)
        close_side = "Sell" if pos["side"] == "Buy" else "Buy"
        self._ok(
            client.place_order(
                category="linear",
                symbol=pos["symbol"],
                side=close_side,
                orderType="Market",
                qty=qty,
                reduceOnly=True,
                positionIdx=0,
            ),
            "Закрытие",
        )
        pnl = float(pos.get("unrealised_pnl") or 0)
        return {"qty": qty, "pnl": pnl, "closed_symbol": pos["symbol"]}

    async def _modify_stops(self, parsed: ParsedSignal, settings: dict[str, Any]) -> dict[str, Any]:
        key, secret, demo = await self._creds()
        return await asyncio.to_thread(self._modify_stops_sync, key, secret, demo, parsed, settings)

    def _modify_stops_sync(
        self,
        key: str,
        secret: str,
        demo: bool,
        parsed: ParsedSignal,
        settings: dict[str, Any],
    ) -> dict[str, Any]:
        client = self._client(key, secret, demo)
        positions = self._fetch_positions(key, secret, demo)
        pos = next((item for item in positions if item["symbol"] == parsed.symbol), None)
        if pos is None:
            raise RuntimeError(f"Нет открытой позиции {parsed.symbol}")
        spec = self._instrument(client, parsed.symbol)
        stop = parsed.stop.value if parsed.stop and parsed.stop.kind == "price" else None
        if parsed.action == "BREAKEVEN" or stop is None:
            offset = float(settings.get("breakeven_offset_percent") or 0) / 100.0
            entry = float(pos["avg_price"])
            stop = entry * (1 + offset) if pos["side"] == "Buy" else entry * (1 - offset)
        tp = parsed.take_profits[0].level.value if parsed.take_profits else None
        payload: dict[str, Any] = {
            "category": "linear",
            "symbol": parsed.symbol,
            "positionIdx": 0,
            "tpslMode": "Full",
            "stopLoss": round_step(stop, spec["tick"], down=pos["side"] == "Sell"),
        }
        if tp is not None:
            payload["takeProfit"] = round_step(tp, spec["tick"], down=pos["side"] == "Buy")
        self._ok(client.set_trading_stop(**payload), "SL/TP")
        return {"stop": stop, "take_profit": tp}

    def _instrument(self, client: HTTP, symbol: str) -> dict[str, Any]:
        result = self._ok(client.get_instruments_info(category="linear", symbol=symbol), "Инструмент")
        item = (result.get("list") or [{}])[0]
        lot = item.get("lotSizeFilter") or {}
        price = item.get("priceFilter") or {}
        lev = item.get("leverageFilter") or {}
        return {
            "qty_step": str(lot.get("qtyStep") or "0.001"),
            "min_qty": float(lot.get("minOrderQty") or 0),
            "min_notional": float(lot.get("minNotionalValue") or 0),
            "tick": str(price.get("tickSize") or "0.01"),
            "max_leverage": float(lev.get("maxLeverage") or 100),
        }

    def _last_price(self, client: HTTP, symbol: str) -> float:
        result = self._ok(client.get_tickers(category="linear", symbol=symbol), "Тикер")
        item = (result.get("list") or [{}])[0]
        price = float(item.get("lastPrice") or item.get("markPrice") or 0)
        if price <= 0:
            raise RuntimeError(f"Нет цены {symbol}")
        return price

    def _qty(
        self,
        settings: dict[str, Any],
        leverage: int,
        price: float,
        spec: dict[str, Any],
        stop: float | None = None,
    ) -> str:
        notional = position_notional_usdt(settings, leverage, price, stop)
        if spec["min_notional"] and notional < spec["min_notional"]:
            notional = spec["min_notional"]
        raw = notional / price if price else 0
        qty = round_step(raw, spec["qty_step"], down=True)
        if float(qty) < spec["min_qty"]:
            qty = round_step(spec["min_qty"], spec["qty_step"], down=False)
        if float(qty) <= 0:
            raise RuntimeError("Не удалось рассчитать объём ордера")
        return qty

    def _ensure_leverage(self, client: HTTP, symbol: str, leverage: int) -> None:
        try:
            response = client.set_leverage(
                category="linear",
                symbol=symbol,
                buyLeverage=str(leverage),
                sellLeverage=str(leverage),
            )
            code = int(response.get("retCode", -1))
            if code not in {0, 110043}:
                raise RuntimeError(response.get("retMsg") or "Не удалось выставить плечо")
        except Exception as exc:
            if "leverage not modified" in str(exc).lower() or "110043" in str(exc):
                return
            raise

    async def _monitor_loop(self) -> None:
        while True:
            try:
                await self.sync_and_manage()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Монитор позиций: %s", exc)
            await asyncio.sleep(3)

    async def sync_and_manage(self) -> None:
        settings = await db.public_settings()
        if not settings["bybit_connected"]:
            return
        async with self._lock:
            loaded = await self._load_positions()
            if loaded is None:
                return
            if await self._reconcile_closed_trades():
                stats = await db.dashboard_stats()
                stats["open_positions"] = len(loaded)
                await hub.broadcast("stats", stats)
            positions = {item["symbol"]: item for item in loaded}
            trades = await db.list_open_trades()
            changed = False
            for trade in trades:
                if trade.get("status") not in _OPEN_STATUSES or (trade.get("details") or {}).get("stub"):
                    continue
                symbol = str(trade.get("symbol") or "")
                pos = positions.get(symbol)
                details = dict(trade.get("details") or {})
                if trade.get("status") == "pending" and pos:
                    details = await self._ensure_trade_take_profits(trade, pos)
                    await db.update_trade_status(trade["trade_id"], "executed", details)
                    if trade.get("signal_id"):
                        await db.update_signal_status(str(trade["signal_id"]), "executed")
                    changed = True
                    continue
                if trade.get("status") == "pending" and pos is None:
                    if await self._pending_order_still_open(symbol):
                        continue
                    closed = await self._finalize_closed_trade(trade, details)
                    if closed:
                        changed = True
                    continue
                if (
                    trade.get("status") in {"executed", "breakeven"}
                    and pos
                    and len(details.get("take_profits") or []) > 1
                    and not details.get("tps_placed")
                ):
                    details = await self._ensure_trade_take_profits(trade, pos)
                    await db.update_trade_status(trade["trade_id"], str(trade.get("status")), details)
                    changed = True
                    continue
                if trade.get("status") in {"executed", "breakeven"} and pos is None:
                    closed = await self._finalize_closed_trade(trade, details)
                    if closed:
                        changed = True
                    continue
                if (
                    settings["breakeven_enabled"]
                    and pos
                    and trade.get("status") == "executed"
                    and not details.get("be_armed")
                    and self._should_arm_be(pos, details, settings)
                ):
                    await self._arm_breakeven(pos, settings)
                    details["be_armed"] = True
                    await db.update_trade_status(trade["trade_id"], "breakeven", details)
                    if trade.get("signal_id"):
                        await db.update_signal_status(str(trade["signal_id"]), "breakeven")
                    await hub.emit_log("INFO", f"Bybit: {symbol} переведён в безубыток.")
                    changed = True
            if changed:
                stats = await db.dashboard_stats()
                positions = await self.positions()
                stats["open_positions"] = len(positions)
                await hub.broadcast("stats", stats)
                await hub.broadcast("bybit", await self.status())

    def _should_arm_be(self, pos: dict[str, Any], details: dict[str, Any], settings: dict[str, Any]) -> bool:
        entry = float(pos.get("avg_price") or 0)
        mark = float(pos.get("mark_price") or 0)
        if entry <= 0 or mark <= 0:
            return False
        trigger = settings.get("breakeven_trigger") or "tp1"
        if trigger == "percent":
            move = ((mark - entry) / entry) if pos.get("side") == "Buy" else ((entry - mark) / entry)
            return move * 100 >= float(settings.get("breakeven_trigger_percent") or 1)
        tp1 = details.get("tp1")
        if tp1 is None:
            return False
        return mark >= float(tp1) if pos.get("side") == "Buy" else mark <= float(tp1)

    async def _arm_breakeven(self, pos: dict[str, Any], settings: dict[str, Any]) -> None:
        parsed = ParsedSignal(
            action="BREAKEVEN",
            symbol=str(pos["symbol"]),
            side="BUY" if pos.get("side") == "Buy" else "SELL",
        )
        await self._modify_stops(parsed, settings)

    async def _pending_order_still_open(self, symbol: str) -> bool:
        try:
            key, secret, demo = await self._creds()
            orders = await asyncio.to_thread(self._fetch_open_orders, key, secret, demo, symbol)
        except Exception as exc:
            log.warning("Не удалось проверить лимит %s: %s", symbol, exc)
            return True
        return bool(orders)

    async def _finalize_closed_trade(self, trade: dict[str, Any], details: dict[str, Any]) -> bool:
        matched = await self._match_trade_closed_pnl(trade)
        symbol = str(trade.get("symbol") or "")
        trade_id = str(trade.get("trade_id") or "")
        if matched is None:
            if trade_id and trade_id not in self._pnl_wait_logged:
                self._pnl_wait_logged.add(trade_id)
                await hub.emit_log(
                    "INFO",
                    f"Bybit: позиция {symbol} закрыта на бирже, ждём итоговый PnL.",
                )
            return False
        self._pnl_wait_logged.discard(trade_id)
        pnl = float(matched["pnl"])
        status = closed_trade_status(pnl)
        details["pnl"] = pnl
        details["pnl_source"] = "bybit_closed"
        details["closed_pnl_ids"] = matched["ids"]
        await db.save_closed_trade(trade_id, status, pnl, details, matched["closed_at"])
        if trade.get("signal_id"):
            await db.update_signal_status(str(trade["signal_id"]), status)
        await hub.emit_log("INFO", f"Bybit: позиция {symbol} закрыта, PnL {pnl:.4f} USDT.")
        return True

    async def _reconcile_closed_trades(self) -> bool:
        now = time.monotonic()
        if self._last_reconcile_at and now - self._last_reconcile_at < 30:
            return False
        self._last_reconcile_at = now
        trades = await db.list_trades()
        by_symbol: dict[str, list[dict[str, Any]]] = {}
        for trade in trades:
            if (trade.get("details") or {}).get("stub"):
                continue
            symbol = str(trade.get("symbol") or "")
            if not symbol:
                continue
            by_symbol.setdefault(symbol, []).append(trade)
        changed = False
        for symbol, items in by_symbol.items():
            items.sort(key=lambda item: str(item.get("created_at") or ""))
            try:
                rows = await self._closed_pnl_rows(symbol)
            except Exception as exc:
                log.warning("Не удалось сверить PnL %s: %s", symbol, exc)
                continue
            used: set[str] = set()
            for index, trade in enumerate(items):
                if str(trade.get("status") or "") not in _CLOSED_STATUSES:
                    continue
                details = dict(trade.get("details") or {})
                until_ms = None
                if index + 1 < len(items):
                    until_ms = stamp_to_ms(str(items[index + 1].get("created_at") or "")) or None
                matched = match_closed_pnl(
                    rows,
                    since_ms=max(0, stamp_to_ms(str(trade.get("created_at") or "")) - 5_000),
                    until_ms=until_ms,
                    qty=float(trade.get("qty") or 0) or None,
                    used_ids=used,
                )
                if matched is None:
                    continue
                used.update(matched["ids"])
                pnl = float(matched["pnl"])
                status = closed_trade_status(pnl)
                already = (
                    details.get("pnl_source") == "bybit_closed"
                    and abs(float(trade.get("pnl") or 0) - pnl) < 1e-8
                    and str(trade.get("status") or "") == status
                    and str(trade.get("closed_at") or "") == str(matched["closed_at"])
                )
                if already:
                    continue
                details["pnl"] = pnl
                details["pnl_source"] = "bybit_closed"
                details["closed_pnl_ids"] = matched["ids"]
                await db.save_closed_trade(trade["trade_id"], status, pnl, details, matched["closed_at"])
                if trade.get("signal_id"):
                    await db.update_signal_status(str(trade["signal_id"]), status)
                changed = True
        if changed:
            await hub.emit_log("INFO", "Bybit: сверка закрытых сделок обновила PnL.")
        return changed

    async def _await_closed_match(self, trade: dict[str, Any], attempts: int = 8) -> dict[str, Any] | None:
        for _ in range(max(1, attempts)):
            matched = await self._match_trade_closed_pnl(trade)
            if matched is not None:
                return matched
            await asyncio.sleep(0.35)
        return None

    async def _match_trade_closed_pnl(self, trade: dict[str, Any]) -> dict[str, Any] | None:
        symbol = str(trade.get("symbol") or "")
        if not symbol:
            return None
        try:
            rows = await self._closed_pnl_rows(symbol, stamp_to_ms(str(trade.get("created_at") or "")) - 5_000)
        except Exception as exc:
            log.warning("Не удалось получить closed PnL %s: %s", symbol, exc)
            return None
        used: set[str] = set()
        for item in await db.list_trades():
            if str(item.get("trade_id") or "") == str(trade.get("trade_id") or ""):
                continue
            if str(item.get("symbol") or "") != symbol:
                continue
            for order_id in (item.get("details") or {}).get("closed_pnl_ids") or []:
                if order_id:
                    used.add(str(order_id))
        return match_closed_pnl(
            rows,
            since_ms=max(0, stamp_to_ms(str(trade.get("created_at") or "")) - 5_000),
            qty=float(trade.get("qty") or 0) or None,
            used_ids=used,
        )

    async def _closed_pnl_rows(self, symbol: str, start_ms: int | None = None) -> list[dict[str, Any]]:
        key, secret, demo = await self._creds()
        return await asyncio.to_thread(self._closed_pnl_rows_sync, key, secret, demo, symbol, start_ms)

    def _closed_pnl_rows_sync(
        self,
        key: str,
        secret: str,
        demo: bool,
        symbol: str,
        start_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        client = self._client(key, secret, demo)
        params: dict[str, Any] = {"category": "linear", "symbol": symbol, "limit": 100}
        if start_ms and start_ms > 0:
            params["startTime"] = int(start_ms)
        response = client.get_closed_pnl(**params)
        result = self._ok(response, "Closed PnL")
        return list(result.get("list") or [])


bybit_trader = BybitTrader()
