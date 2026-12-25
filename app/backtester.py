"""Бэктест сигналов канала по локальным минутным свечам Bybit."""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from app.ai_parser import parse_signal
from app.channel_profiler import (
    apply_symbol_aliases,
    extract_leverage,
    match_noise_pattern,
    profile_from_dict,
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

    if use_zone:
        deadline = start + zone_ttl_minutes * 60
        for candle in ordered:
            ts = int(candle["ts"])
            if ts > deadline:
                break
            if candle_touches_zone(candle, float(entry_from), float(entry_to)):
                fill_ts = ts
                fill_price = zone_fill_price(side, float(entry_from), float(entry_to), zone_fill)
                fee_entry = MAKER_FEE
                break
        if fill_ts is None or fill_price is None:
            return {
                **_empty_trade("expired"),
                "entry_mode": "zone",
            }
    else:
        candle = by_ts.get(start) or ordered[0]
        fill_ts = int(candle["ts"])
        fill_price = float(candle["close"])
        fee_entry = TAKER_FEE

    if fill_price <= 0:
        return _empty_trade("bad_entry")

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

        if ts >= hold_deadline:
            break

    if remaining > 1e-12:
        realized += _leg_pnl(side, fill_price, exit_price, remaining)
        fees += TAKER_FEE * remaining
        remaining = 0.0
        if exit_reason == "timeout":
            hits.append("TIMEOUT")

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
        "hits": hits,
        "leverage": leverage,
        "fees_pct": round(fees * 100.0, 6),
        "pnl_pct": round(net, 6),
        "be_armed": be_armed,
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
        "hits": [],
        "leverage": 1,
        "fees_pct": 0.0,
        "pnl_pct": 0.0,
        "be_armed": False,
    }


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


def summarize_trades(trades: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [item for item in trades if item.get("status") in {"closed_win", "closed_loss"}]
    wins = [item for item in closed if float(item.get("pnl_pct") or 0) > 0]
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    curve = []
    for item in closed:
        equity += float(item.get("pnl_pct") or 0)
        peak = max(peak, equity)
        max_dd = min(max_dd, equity - peak)
        curve.append(
            {
                "ts": item.get("exit_ts") or item.get("signal_ts"),
                "equity": round(equity, 6),
                "pnl_pct": item.get("pnl_pct"),
                "symbol": item.get("symbol"),
            }
        )
    winrate = round((len(wins) / len(closed)) * 100.0, 2) if closed else 0.0
    return {
        "trades_total": len(trades),
        "trades_closed": len(closed),
        "trades_expired": sum(1 for item in trades if item.get("status") == "expired"),
        "winrate": winrate,
        "net_pnl_pct": round(sum(float(item.get("pnl_pct") or 0) for item in closed), 4),
        "max_drawdown_pct": round(abs(max_dd), 4),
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
        await hub.broadcast("backtest_progress", {"run_id": run_id, "stage": "done", "pct": 100})
        await hub.broadcast("backtest_done", {"run_id": run_id, "result": result})
    except Exception as exc:
        log.exception("Бэктест %s завершился ошибкой", run_id)
        await db.update_backtest_run(run_id, status="error", error=str(exc))
        await hub.broadcast("backtest_progress", {"run_id": run_id, "stage": "error", "pct": 100, "error": str(exc)})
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
    messages = await db.list_channel_history(channel_id, history_limit)
    if not messages:
        raise ValueError("Нет сохранённой истории канала для бэктеста")

    settings = await db.public_settings()
    api_key = await db.get_setting("xai_api_key")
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
            api_key=api_key,
            model=str(settings["grok_model"]),
            system_prompt=profile.custom_parsing_prompt or None,
            symbol_aliases=profile.symbol_aliases,
        )
        if parsed.symbol:
            parsed.symbol = apply_symbol_aliases(parsed.symbol, profile.symbol_aliases)
        if parsed.ignored or parsed.action != "NEW_ORDER" or not parsed.side or not parsed.symbol:
            noise_rows.append(
                {
                    "msg_id": item["msg_id"],
                    "reason": "not_signal",
                    "text": text[:240],
                }
            )
            continue
        if not symbol_is_tradable(profile, parsed.symbol):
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
                "leverage": extract_leverage(text) or profile.default_leverage or int(settings["leverage"]),
            }
        )
        if run_id and index % 25 == 0:
            await hub.broadcast(
                "backtest_progress",
                {"run_id": run_id, "stage": "parse", "pct": min(35, 5 + int(index / total * 30))},
            )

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
            pct = 35 + int(current_idx / max(1, len(symbols)) * 40)
            await hub.broadcast(
                "klines_progress",
                {
                    "run_id": run_id,
                    "symbol": current,
                    "index": current_idx,
                    "total": len(symbols),
                    "pct": pct,
                    **payload,
                },
            )
            await hub.broadcast(
                "backtest_progress",
                {"run_id": run_id, "stage": "klines", "pct": pct, "symbol": current},
            )

        await ensure_klines(symbol, start, end, progress=_progress if run_id else None)

    trades: list[dict[str, Any]] = []
    zone_fill = str(params.get("zone_fill") or "mid")
    for idx, item in enumerate(parsed_signals, start=1):
        parsed = item["parsed"]
        start = int(item["date_unixtime"])
        end = start + ttl * 60 + hold_hours * 3600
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
            leverage=int(item["leverage"] or 1),
            breakeven_enabled=bool(settings["breakeven_enabled"]),
            breakeven_trigger=str(settings["breakeven_trigger"]),
            breakeven_trigger_percent=float(settings["breakeven_trigger_percent"]),
            breakeven_offset_percent=float(settings["breakeven_offset_percent"]),
            hold_hours=hold_hours,
        )
        trades.append(
            {
                "msg_id": item["msg_id"],
                "signal_ts": start,
                "symbol": parsed.symbol,
                "side": parsed.side,
                "parser": item["parser"],
                "text": item["text"][:240],
                **sim,
            }
        )
        if run_id and idx % 10 == 0:
            await hub.broadcast(
                "backtest_progress",
                {"run_id": run_id, "stage": "simulate", "pct": min(98, 75 + int(idx / max(1, len(parsed_signals)) * 23))},
            )

    stats = summarize_trades(trades)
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
            "hold_hours": hold_hours,
        },
    }
