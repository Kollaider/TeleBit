"""Бэктест сигналов канала по локальным минутным свечам Bybit."""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from app.ai_parser import parse_signal
from app.bybit_trader import bybit_trader, margin_usdt, position_margin_usdt
from app.channel_profiler import (
    apply_symbol_aliases,
    listed_price_multiplier,
    load_linear_symbols,
    map_to_listed_symbol,
    match_noise_pattern,
    profile_from_dict,
    scale_parsed_prices,
    symbol_is_tradable,
)
from app.database import db
from app.market_data import align_minute, ensure_klines, market_data
from app.models import ParsedSignal
from app.ws_hub import hub

log = logging.getLogger("telebit")

TAKER_FEE = 0.00055
MAKER_FEE = 0.0002
_jobs: dict[str, asyncio.Task] = {}
_progress_state: dict[str, dict[str, Any]] = {}


def get_run_progress(run_id: str) -> dict[str, Any] | None:
    return _progress_state.get(run_id)


async def load_trade_klines(run_id: str, msg_id: int) -> dict[str, Any]:
    row = await db.get_backtest_run(run_id)
    if row is None:
        raise ValueError("Прогон не найден")
    result = row.get("result") or {}
    trade = next((item for item in (result.get("trades") or []) if int(item.get("msg_id") or 0) == msg_id), None)
    if trade is None:
        raise ValueError("Сделка не найдена")
    start = int(trade.get("signal_ts") or 0)
    end = int(trade.get("exit_ts") or start)
    if end < start:
        end = start
    pad = 15 * 60
    candles = await market_data.load_klines(str(trade.get("symbol") or ""), start - pad, end + pad)
    return {
        "run_id": run_id,
        "msg_id": msg_id,
        "symbol": trade.get("symbol"),
        "candles": candles,
    }


def _set_run_progress(run_id: str, payload: dict[str, Any]) -> None:
    if run_id:
        _progress_state[run_id] = payload


def zone_fill_price(side: str, entry_from: float, entry_to: float, mode: str) -> float:
    low = min(entry_from, entry_to)
    high = max(entry_from, entry_to)
    if mode == "edge":
        return high if side == "BUY" else low
    return (low + high) / 2.0


def candle_touches_zone(candle: dict[str, Any], entry_from: float, entry_to: float) -> bool:
    low = min(entry_from, entry_to)
    high = max(entry_from, entry_to)
    return float(candle["low"]) <= high and float(candle["high"]) >= low


def candle_trades_price(candle: dict[str, Any], price: float) -> bool:
    return float(candle["low"]) <= float(price) <= float(candle["high"])


def simulate_trade(
    *,
    side: str,
    candles: list[dict[str, Any]],
    signal_ts: int,
    entry_mode: str,
    entry: float | None,
    entry_from: float | None,
    entry_to: float | None,
    stop: float | None,
    take_profits: list[float],
    zone_ttl_minutes: int,
    zone_fill: str,
    leverage: int,
    breakeven_enabled: bool,
    breakeven_trigger: str,
    breakeven_trigger_percent: float,
    breakeven_offset_percent: float,
    hold_hours: int,
) -> dict[str, Any]:
    """Симуляция одной сделки по M1. Возвращает статус, цены и net pnl %."""
    if not candles:
        return _empty_trade("no_klines")
    start = align_minute(signal_ts)
    by_ts = {int(item["ts"]): item for item in candles}
    ordered = [item for item in candles if int(item["ts"]) >= start]
    if not ordered:
        return _empty_trade("no_klines")

    fill_ts = None
    fill_price = None
    fee_entry = TAKER_FEE
    use_zone = entry_from is not None and entry_to is not None and entry_mode != "market"

    events: list[dict[str, Any]] = [_event("signal", start, None, "Сигнал канала")]

    if use_zone:
        deadline = start + zone_ttl_minutes * 60
        target = zone_fill_price(side, float(entry_from), float(entry_to), zone_fill)
        events.append(_event("wait_zone", start, None, "Ожидание входа в зону"))
        for candle in ordered:
            ts = int(candle["ts"])
            if ts > deadline:
                break
            if candle_touches_zone(candle, float(entry_from), float(entry_to)) and candle_trades_price(candle, target):
                fill_ts = ts
                fill_price = target
                fee_entry = MAKER_FEE
                break
        if fill_ts is None or fill_price is None:
            expired = {
                **_empty_trade("expired"),
                "entry_mode": "zone",
                "events": events + [_event("expired", deadline, None, "Зона не достигнута за TTL")],
            }
            return expired
    else:
        candle = by_ts.get(start) or ordered[0]
        fill_ts = int(candle["ts"])
        fill_price = float(candle["close"])
        fee_entry = TAKER_FEE

    if fill_price <= 0:
        return _empty_trade("bad_entry")

    events.append(_event("fill", fill_ts, fill_price, "maker" if use_zone else "taker"))

    sl = float(stop) if stop is not None else None
    original_tps = [float(value) for value in take_profits if value]
    tps = list(original_tps)
    remaining = 1.0
    realized = 0.0
    fees = fee_entry
    hits: list[str] = []
    be_armed = False
    hold_deadline = fill_ts + hold_hours * 3600
    exit_reason = "timeout"
    exit_price = fill_price
    exit_ts = fill_ts
    path = [item for item in ordered if int(item["ts"]) >= fill_ts]

    for candle in path:
        ts = int(candle["ts"])
        high = float(candle["high"])
        low = float(candle["low"])
        close = float(candle["close"])
        exit_ts = ts
        exit_price = close

        sl_hit = sl is not None and _hit_sl(side, high, low, sl)
        hit_tps = [
            index
            for index, tp in enumerate(original_tps)
            if f"TP{index + 1}" not in hits and _hit_tp(side, high, low, tp)
        ]

        # В одной свече SL и TP: консервативно считаем стоп.
        if sl_hit:
            portion = remaining
            realized += _leg_pnl(side, fill_price, sl, portion)
            fees += TAKER_FEE * portion
            remaining = 0.0
            hits.append("SL")
            events.append(_event("sl", ts, sl, "Стоп-лосс"))
            exit_reason = "sl"
            exit_price = sl
            break

        if hit_tps:
            n = max(1, len(original_tps))
            share = 1.0 / n
            for index in hit_tps:
                if remaining <= 1e-12:
                    break
                tp = original_tps[index]
                label = f"TP{index + 1}"
                if label in hits:
                    continue
                portion = remaining if index == n - 1 else min(remaining, share)
                realized += _leg_pnl(side, fill_price, tp, portion)
                fees += TAKER_FEE * portion
                remaining -= portion
                hits.append(label)
                events.append(_event(label.lower(), ts, tp, f"Тейк-профит {index + 1}"))
                exit_price = tp
                if (
                    breakeven_enabled
                    and not be_armed
                    and sl is not None
                    and breakeven_trigger == "tp1"
                    and index == 0
                ):
                    sl = _be_stop(side, fill_price, breakeven_offset_percent)
                    be_armed = True
                    hits.append("BE")
                    events.append(_event("be", ts, sl, "Стоп перенесён в безубыток"))
            tps = [tp for i, tp in enumerate(original_tps) if f"TP{i + 1}" not in hits]
            if remaining <= 1e-12:
                exit_reason = "tp"
                remaining = 0.0
                break

        if breakeven_enabled and not be_armed and sl is not None and breakeven_trigger == "percent":
            move = ((high - fill_price) / fill_price) if side == "BUY" else ((fill_price - low) / fill_price)
            if move * 100 >= breakeven_trigger_percent:
                sl = _be_stop(side, fill_price, breakeven_offset_percent)
                be_armed = True
                hits.append("BE")
                events.append(_event("be", ts, sl, "Стоп перенесён в безубыток"))

        if ts >= hold_deadline:
            break

    if remaining > 1e-12:
        realized += _leg_pnl(side, fill_price, exit_price, remaining)
        fees += TAKER_FEE * remaining
        remaining = 0.0
        if exit_reason == "timeout":
            hits.append("TIMEOUT")
            events.append(_event("timeout", exit_ts, exit_price, "Закрытие по таймауту"))

    net = (realized - fees) * max(1, leverage) * 100.0
    status = "closed_win" if net > 0 else "closed_loss"
    if exit_reason == "expired":
        status = "expired"
    return {
        "status": status,
        "entry_mode": "zone" if use_zone else "market",
        "entry_ts": fill_ts,
        "exit_ts": exit_ts,
        "entry_price": round(fill_price, 10),
        "exit_price": round(exit_price, 10),
        "exit_reason": exit_reason,
        "exit_label": format_exit_label(hits=hits, exit_reason=exit_reason, status=status),
        "hits": hits,
        "leverage": leverage,
        "fees_pct": round(fees * 100.0, 6),
        "pnl_pct": round(net, 6),
        "pnl_usdt": 0.0,
        "pnl_account_pct": 0.0,
        "margin_usdt": 0.0,
        "be_armed": be_armed,
        "events": events,
        "stop": stop,
        "take_profits": original_tps,
    }


def _empty_trade(reason: str) -> dict[str, Any]:
    return {
        "status": reason,
        "entry_mode": "",
        "entry_ts": None,
        "exit_ts": None,
        "entry_price": None,
        "exit_price": None,
        "exit_reason": reason,
        "exit_label": format_exit_label(hits=[], exit_reason=reason, status=reason),
        "hits": [],
        "leverage": 1,
        "fees_pct": 0.0,
        "pnl_pct": 0.0,
        "pnl_usdt": 0.0,
        "pnl_account_pct": 0.0,
        "margin_usdt": 0.0,
        "be_armed": False,
        "events": [],
        "stop": None,
        "take_profits": [],
    }


def _event(kind: str, ts: int | None, price: float | None, note: str) -> dict[str, Any]:
    return {"kind": kind, "ts": ts, "price": price, "note": note}


def format_exit_label(*, hits: list[str], exit_reason: str, status: str = "") -> str:
    if status == "skipped" or exit_reason in {"skipped", "duplicate_symbol"}:
        return "Пропуск: тикер уже в сделке"
    if status == "expired" or exit_reason == "expired":
        return "Зона не достигнута"
    if status in {"no_klines", "bad_entry"} or exit_reason in {"no_klines", "bad_entry"}:
        return "Нет данных"
    tps = [str(hit) for hit in hits if str(hit).startswith("TP")]
    highest = tps[-1] if tps else ""
    if exit_reason == "timeout":
        return f"{highest} → таймаут" if highest else "Таймаут"
    if exit_reason == "sl":
        if highest and "BE" in hits:
            return f"{highest} → SL в БУ"
        if highest:
            return f"{highest} → SL"
        return "SL"
    if exit_reason == "tp":
        return highest or "TP"
    return highest or exit_reason or status or "—"


def classify_channel_update(text: str) -> str:
    upper = (text or "").upper()
    if "СТОП" in upper or "STOP" in upper:
        return "sl"
    if "БЕЗУБЫТ" in upper or "BREAKEVEN" in upper:
        return "be"
    if "ТЕЙК" in upper or "TAKE" in upper or "TP" in upper:
        return "tp"
    return "other"


def compare_channel_result(updates: list[dict[str, Any]], exit_reason: str, hits: list[str]) -> str:
    kinds = {classify_channel_update(str(item.get("text") or "")) for item in updates}
    kinds.discard("other")
    if not kinds:
        return "unknown"
    backtest_tp = exit_reason == "tp" or any(str(hit).startswith("TP") for hit in hits)
    backtest_sl = exit_reason == "sl" or "SL" in hits
    if "tp" in kinds and backtest_sl and not backtest_tp:
        return "mismatch"
    if "sl" in kinds and backtest_tp and not backtest_sl:
        return "mismatch"
    if "tp" in kinds and backtest_tp:
        return "match"
    if "sl" in kinds and backtest_sl:
        return "match"
    return "unknown"


def collect_channel_updates(
    messages: list[dict[str, Any]],
    *,
    msg_id: int,
    symbol: str,
    start_ts: int,
    end_ts: int,
) -> list[dict[str, Any]]:
    base = (symbol or "").upper().replace("USDT", "")
    updates: list[dict[str, Any]] = []
    for item in messages:
        item_id = int(item["msg_id"])
        if item_id == msg_id:
            continue
        ts = int(item["date_unixtime"])
        text = str(item["text"])
        reply = item.get("reply_to_msg_id")
        same_reply = reply is not None and int(reply) == msg_id
        in_window = start_ts <= ts <= max(end_ts, start_ts)
        mentions = bool(base) and (base in text.upper() or (symbol or "").upper() in text.upper())
        kind = classify_channel_update(text)
        if same_reply or (in_window and mentions and kind != "other"):
            updates.append({"msg_id": item_id, "ts": ts, "text": text, "kind": kind})
    return updates


def _hit_sl(side: str, high: float, low: float, stop: float) -> bool:
    return low <= stop if side == "BUY" else high >= stop


def _hit_tp(side: str, high: float, low: float, tp: float) -> bool:
    return high >= tp if side == "BUY" else low <= tp


def _leg_pnl(side: str, entry: float, exit_price: float, portion: float) -> float:
    if entry <= 0:
        return 0.0
    raw = (exit_price - entry) / entry if side == "BUY" else (entry - exit_price) / entry
    return raw * portion


def _be_stop(side: str, entry: float, offset_percent: float) -> float:
    offset = entry * (offset_percent / 100.0)
    return entry + offset if side == "BUY" else entry - offset


def strategy_snapshot(settings: dict[str, Any], start_balance: float) -> dict[str, Any]:
    return {
        "risk_mode": str(settings.get("risk_mode") or "percent"),
        "risk_basis": str(settings.get("risk_basis") or "margin"),
        "risk_usdt": float(settings.get("risk_usdt") or 10),
        "risk_percent": float(settings.get("risk_percent") or 1),
        "leverage": int(settings.get("leverage") or 10),
        "breakeven_enabled": bool(settings.get("breakeven_enabled")),
        "breakeven_trigger": str(settings.get("breakeven_trigger") or "tp1"),
        "breakeven_trigger_percent": float(settings.get("breakeven_trigger_percent") or 1),
        "breakeven_offset_percent": float(settings.get("breakeven_offset_percent") or 0.05),
        "one_trade_per_symbol": bool(settings.get("one_trade_per_symbol", True)),
        "start_balance_usdt": round(float(start_balance), 8),
    }


def trade_margin_usdt(
    settings: dict[str, Any],
    equity: float,
    *,
    leverage: int | None = None,
    entry: float | None = None,
    stop: float | None = None,
) -> float:
    sized = dict(settings)
    sized["bybit_balance_usdt"] = equity
    lev = max(1, int(leverage or settings.get("leverage") or 1))
    margin = position_margin_usdt(sized, lev, entry, stop)
    if equity > 0:
        return max(0.0, min(margin, equity))
    return max(0.0, margin)


def trade_pnl_usdt(margin: float, pnl_pct: float) -> float:
    return float(margin) * float(pnl_pct) / 100.0


def apply_risk_to_trades(
    trades: list[dict[str, Any]],
    settings: dict[str, Any],
    start_balance: float,
) -> float:
    equity = float(start_balance)
    reserved = 0.0
    pending: list[dict[str, Any]] = []

    def realize_until(ts: int) -> None:
        nonlocal equity, reserved
        still: list[dict[str, Any]] = []
        pending.sort(key=lambda item: int(item.get("exit_ts") or item.get("entry_ts") or 0))
        for item in pending:
            exit_ts = int(item.get("exit_ts") or item.get("entry_ts") or 0)
            if exit_ts <= ts and item.get("status") in {"closed_win", "closed_loss"}:
                equity += float(item.get("pnl_usdt") or 0)
                reserved = max(0.0, reserved - float(item.get("margin_usdt") or 0))
            else:
                still.append(item)
        pending[:] = still

    ordered = sorted(
        trades,
        key=lambda item: (
            int(item.get("entry_ts") or item.get("signal_ts") or 0),
            int(item.get("msg_id") or 0),
        ),
    )
    for item in ordered:
        entry_ts = int(item.get("entry_ts") or item.get("signal_ts") or 0)
        realize_until(entry_ts)
        if item.get("status") not in {"closed_win", "closed_loss"}:
            item["margin_usdt"] = 0.0
            item["pnl_usdt"] = 0.0
            item["pnl_account_pct"] = 0.0
            continue
        wanted = trade_margin_usdt(
            settings,
            equity if equity > 0 else start_balance,
            leverage=int(item.get("leverage") or settings.get("leverage") or 1),
            entry=float(item["entry_price"]) if item.get("entry_price") is not None else None,
            stop=float(item["stop"]) if item.get("stop") is not None else None,
        )
        if equity > 0:
            margin = min(wanted, max(0.0, equity - reserved))
        else:
            margin = wanted
        pnl = trade_pnl_usdt(margin, float(item.get("pnl_pct") or 0))
        item["margin_usdt"] = round(margin, 8)
        item["pnl_usdt"] = round(pnl, 8)
        item["pnl_account_pct"] = round((pnl / equity) * 100.0, 6) if equity else 0.0
        reserved += margin
        pending.append(item)
    realize_until(10**18)
    return equity


def summarize_trades(trades: list[dict[str, Any]], start_balance: float = 0.0) -> dict[str, Any]:
    closed = [item for item in trades if item.get("status") in {"closed_win", "closed_loss"}]
    closed.sort(key=lambda item: int(item.get("exit_ts") or item.get("signal_ts") or 0))
    wins = [item for item in closed if float(item.get("pnl_usdt") or item.get("pnl_pct") or 0) > 0]
    start = float(start_balance)
    equity_usdt = start
    peak_usdt = start
    max_dd_usdt = 0.0
    equity_pct_legacy = 0.0
    peak_pct_legacy = 0.0
    max_dd_pct_legacy = 0.0
    curve = []
    for item in closed:
        pnl_pct = float(item.get("pnl_pct") or 0)
        pnl_usdt = float(item.get("pnl_usdt") or 0)
        equity_usdt += pnl_usdt
        peak_usdt = max(peak_usdt, equity_usdt)
        max_dd_usdt = max(max_dd_usdt, peak_usdt - equity_usdt)
        equity_pct_legacy += pnl_pct
        peak_pct_legacy = max(peak_pct_legacy, equity_pct_legacy)
        max_dd_pct_legacy = min(max_dd_pct_legacy, equity_pct_legacy - peak_pct_legacy)
        account_pct = ((equity_usdt - start) / start * 100.0) if start > 0 else equity_pct_legacy
        curve.append(
            {
                "ts": item.get("exit_ts") or item.get("signal_ts"),
                "equity": round(account_pct, 6),
                "equity_usdt": round(equity_usdt, 6),
                "pnl_pct": item.get("pnl_account_pct") if start > 0 else item.get("pnl_pct"),
                "pnl_usdt": item.get("pnl_usdt"),
                "symbol": item.get("symbol"),
            }
        )
    winrate = round((len(wins) / len(closed)) * 100.0, 2) if closed else 0.0
    net_pnl_usdt = round(sum(float(item.get("pnl_usdt") or 0) for item in closed), 4)
    if start > 0:
        net_pnl_pct = round((net_pnl_usdt / start) * 100.0, 4)
        max_drawdown_pct = round((max_dd_usdt / peak_usdt) * 100.0, 4) if peak_usdt > 0 else 0.0
    else:
        net_pnl_pct = round(sum(float(item.get("pnl_pct") or 0) for item in closed), 4)
        max_drawdown_pct = round(abs(max_dd_pct_legacy), 4)
    return {
        "trades_total": len(trades),
        "trades_closed": len(closed),
        "trades_expired": sum(1 for item in trades if item.get("status") == "expired"),
        "trades_skipped": sum(1 for item in trades if item.get("status") == "skipped"),
        "winrate": winrate,
        "net_pnl_pct": net_pnl_pct,
        "net_pnl_usdt": net_pnl_usdt,
        "max_drawdown_pct": max_drawdown_pct,
        "max_drawdown_usdt": round(max_dd_usdt, 4),
        "start_balance_usdt": round(start, 4),
        "end_balance_usdt": round(start + net_pnl_usdt, 4) if start > 0 else round(net_pnl_usdt, 4),
        "equity_curve": curve,
    }


async def start_backtest_run(params: dict[str, Any]) -> str:
    run_id = str(uuid.uuid4())
    channel_id = str(params.get("channel_id") or "")
    await db.create_backtest_run(run_id, channel_id, params)
    task = asyncio.create_task(_run_backtest_job(run_id, params))
    _jobs[run_id] = task
    return run_id


async def _run_backtest_job(run_id: str, params: dict[str, Any]) -> None:
    try:
        await db.update_backtest_run(run_id, status="running")
        await hub.broadcast("backtest_progress", {"run_id": run_id, "stage": "parse", "pct": 2})
        result = await run_backtest(params, run_id=run_id)
        await db.update_backtest_run(run_id, status="done", result=result)
        done_state = {"run_id": run_id, "stage": "done", "pct": 100}
        _set_run_progress(run_id, done_state)
        await hub.broadcast("backtest_progress", done_state)
        await hub.broadcast("backtest_done", {"run_id": run_id, "result": result})
    except Exception as exc:
        log.exception("Бэктест %s завершился ошибкой", run_id)
        await db.update_backtest_run(run_id, status="error", error=str(exc))
        err_state = {"run_id": run_id, "stage": "error", "pct": 100, "error": str(exc)}
        _set_run_progress(run_id, err_state)
        await hub.broadcast("backtest_progress", err_state)
        await hub.emit_log("ERROR", f"Бэктест: {exc}")
    finally:
        _jobs.pop(run_id, None)


async def run_backtest(params: dict[str, Any], *, run_id: str = "") -> dict[str, Any]:
    profile_row = None
    channel_id = str(params.get("channel_id") or "")
    if channel_id:
        profile_row = await db.get_channel_profile(channel_id)
    if profile_row is None:
        profile_row = await db.get_active_channel_profile()
    profile = profile_from_dict(profile_row)
    if profile is None:
        raise ValueError("Сначала выполните калибровку канала")
    channel_id = profile.channel_id
    history_limit = int(params.get("history_limit") or 0)
    history_days = int(params.get("history_days") or 0)
    since_ts = 0
    if history_days > 0:
        latest_ts = await db.channel_history_latest_ts(channel_id)
        if latest_ts:
            since_ts = latest_ts - history_days * 24 * 3600
    messages = await db.list_channel_history(channel_id, history_limit, since_ts)
    if not messages:
        raise ValueError("Нет сохранённой истории канала для бэктеста")

    settings = await db.public_settings()
    if settings.get("bybit_connected"):
        try:
            await bybit_trader.assets()
            settings = await db.public_settings()
        except Exception as exc:
            log.warning("Бэктест: не удалось обновить баланс Bybit: %s", exc)
    start_balance = float(settings.get("bybit_balance_usdt") or 0)
    strategy = strategy_snapshot(settings, start_balance)
    leverage = int(strategy["leverage"] or 1)
    llm = await db.active_llm()
    instruments = await load_linear_symbols()
    parsed_signals: list[dict[str, Any]] = []
    noise_rows: list[dict[str, Any]] = []

    total = len(messages)
    for index, item in enumerate(messages, start=1):
        text = str(item["text"])
        noise_hit = match_noise_pattern(text, profile.noise_patterns)
        if noise_hit:
            noise_rows.append(
                {
                    "msg_id": item["msg_id"],
                    "reason": "profile_noise",
                    "pattern": noise_hit,
                    "text": text[:240],
                }
            )
            continue
        parsed, used_llm = await parse_signal(
            text,
            llm_enabled=bool(settings["llm_enabled"]),
            api_key=llm["api_key"],
            model=llm["model"],
            provider=llm["provider"],
            system_prompt=profile.custom_parsing_prompt or None,
            symbol_aliases=profile.symbol_aliases,
        )
        if parsed.symbol:
            raw_symbol = parsed.symbol
            parsed.symbol = apply_symbol_aliases(parsed.symbol, profile.symbol_aliases)
            listed, listed_status = map_to_listed_symbol(parsed.symbol, instruments)
            if listed_status != "unmapped":
                parsed.symbol = listed
            scale_parsed_prices(parsed, listed_price_multiplier(raw_symbol, parsed.symbol))
        if parsed.ignored or parsed.action != "NEW_ORDER" or not parsed.side or not parsed.symbol:
            noise_rows.append(
                {
                    "msg_id": item["msg_id"],
                    "reason": "not_signal",
                    "text": text[:240],
                }
            )
            continue
        if parsed.symbol not in instruments or not symbol_is_tradable(profile, parsed.symbol):
            noise_rows.append(
                {
                    "msg_id": item["msg_id"],
                    "reason": "unmapped_symbol",
                    "symbol": parsed.symbol,
                    "text": text[:240],
                }
            )
            continue
        if parsed.stop is None or not parsed.take_profits:
            noise_rows.append(
                {
                    "msg_id": item["msg_id"],
                    "reason": "incomplete",
                    "text": text[:240],
                }
            )
            continue
        parsed_signals.append(
            {
                "msg_id": item["msg_id"],
                "date_unixtime": int(item["date_unixtime"]),
                "text": text,
                "parsed": parsed,
                "parser": "llm" if used_llm else parsed.parser,
                "leverage": leverage,
            }
        )
        if run_id and index % 25 == 0:
            payload = {"run_id": run_id, "stage": "parse", "pct": min(35, 5 + int(index / total * 30))}
            _set_run_progress(run_id, payload)
            await hub.broadcast("backtest_progress", payload)

    windows: dict[str, list[tuple[int, int]]] = {}
    hold_hours = int(params.get("hold_hours") or 168)
    ttl = int(params.get("zone_ttl_minutes") or 240)
    for item in parsed_signals:
        parsed: ParsedSignal = item["parsed"]
        start = int(item["date_unixtime"])
        end = start + ttl * 60 + hold_hours * 3600
        windows.setdefault(parsed.symbol, []).append((start, end))

    symbols = sorted(windows)
    for idx, symbol in enumerate(symbols, start=1):
        start = min(pair[0] for pair in windows[symbol])
        end = max(pair[1] for pair in windows[symbol])

        async def _progress(payload: dict[str, Any], current=symbol, current_idx=idx) -> None:
            missing = float(payload.get("missing") or 0)
            done = float(payload.get("done") or 0)
            frac = 1.0 if missing <= 0 else min(1.0, done / missing)
            pct = 35 + int(((current_idx - 1) + frac) / max(1, len(symbols)) * 40)
            state = {
                "run_id": run_id,
                "stage": "klines",
                "pct": pct,
                "symbol": current,
                "index": current_idx,
                "total": len(symbols),
                "missing": int(missing),
                "done": int(done),
            }
            _set_run_progress(run_id, state)
            await hub.broadcast("klines_progress", {**state, **payload, "pct": pct})
            await hub.broadcast("backtest_progress", state)

        if run_id:
            await _progress({"missing": 1, "done": 0})
        try:
            await ensure_klines(symbol, start, end, progress=_progress if run_id else None)
        except Exception as exc:
            log.warning("Котировки %s недоступны: %s", symbol, exc)
            await hub.emit_log("WARNING", f"Бэктест: котировки {symbol} недоступны, пара пропущена")

    trades: list[dict[str, Any]] = []
    zone_fill = str(params.get("zone_fill") or "mid")
    busy_until: dict[str, int] = {}
    one_trade_per_symbol = bool(strategy["one_trade_per_symbol"])
    for idx, item in enumerate(parsed_signals, start=1):
        parsed = item["parsed"]
        start = int(item["date_unixtime"])
        end = start + ttl * 60 + hold_hours * 3600
        if one_trade_per_symbol:
            until = busy_until.get(parsed.symbol)
            if until is not None and start < until:
                skipped = {
                    **_empty_trade("skipped"),
                    "exit_reason": "duplicate_symbol",
                    "exit_label": format_exit_label(
                        hits=[],
                        exit_reason="duplicate_symbol",
                        status="skipped",
                    ),
                    "events": [_event("skipped", start, None, "Повторная сделка по инструменту пропущена")],
                }
                trades.append(
                    {
                        "msg_id": item["msg_id"],
                        "signal_ts": start,
                        "symbol": parsed.symbol,
                        "side": parsed.side,
                        "parser": item["parser"],
                        "text": item["text"],
                        "entry_from": parsed.entry_from,
                        "entry_to": parsed.entry_to,
                        "channel_updates": [],
                        "compare": "unknown",
                        **skipped,
                    }
                )
                continue
        candles = await market_data.load_klines(parsed.symbol, start, end)
        entry_mode = "zone" if parsed.entry_from is not None and parsed.entry_to is not None and not parsed.open_at_market else "market"
        sim = simulate_trade(
            side=parsed.side,
            candles=candles,
            signal_ts=start,
            entry_mode=entry_mode,
            entry=parsed.entry,
            entry_from=parsed.entry_from,
            entry_to=parsed.entry_to,
            stop=parsed.stop.value if parsed.stop and parsed.stop.kind == "price" else None,
            take_profits=[tp.level.value for tp in parsed.take_profits if tp.level.kind == "price"],
            zone_ttl_minutes=ttl,
            zone_fill=zone_fill,
            leverage=leverage,
            breakeven_enabled=bool(settings["breakeven_enabled"]),
            breakeven_trigger=str(settings["breakeven_trigger"]),
            breakeven_trigger_percent=float(settings["breakeven_trigger_percent"]),
            breakeven_offset_percent=float(settings["breakeven_offset_percent"]),
            hold_hours=hold_hours,
        )
        updates = collect_channel_updates(
            messages,
            msg_id=int(item["msg_id"]),
            symbol=parsed.symbol,
            start_ts=start,
            end_ts=int(sim.get("exit_ts") or end),
        )
        trades.append(
            {
                "msg_id": item["msg_id"],
                "signal_ts": start,
                "symbol": parsed.symbol,
                "side": parsed.side,
                "parser": item["parser"],
                "text": item["text"],
                "entry_from": parsed.entry_from,
                "entry_to": parsed.entry_to,
                "channel_updates": updates,
                "compare": compare_channel_result(updates, str(sim.get("exit_reason") or ""), list(sim.get("hits") or [])),
                **sim,
            }
        )
        if one_trade_per_symbol:
            busy_until[parsed.symbol] = int(sim.get("exit_ts") or end)
        if run_id and idx % 10 == 0:
            await hub.broadcast(
                "backtest_progress",
                {"run_id": run_id, "stage": "simulate", "pct": min(98, 75 + int(idx / max(1, len(parsed_signals)) * 23))},
            )

    apply_risk_to_trades(trades, settings, start_balance)
    stats = summarize_trades(trades, start_balance)
    return {
        "channel_id": channel_id,
        "title": profile.title,
        "messages": total,
        "signals": len(parsed_signals),
        "noise": noise_rows[:400],
        "noise_count": len(noise_rows),
        "trades": trades,
        **stats,
        "params": {
            "zone_ttl_minutes": ttl,
            "zone_fill": zone_fill,
            "history_limit": history_limit,
            "history_days": history_days,
            "hold_hours": hold_hours,
            **strategy,
        },
    }
