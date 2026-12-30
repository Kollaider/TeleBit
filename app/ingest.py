"""Пайплайн входящего сообщения: шум → разбор → связь → запись и заглушка сделки."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from app.ai_parser import parse_signal
from app.bybit_trader import bybit_trader
from app.channel_profiler import (
    apply_symbol_aliases,
    extract_leverage,
    listed_price_multiplier,
    profile_from_dict,
    scale_parsed_prices,
    symbol_is_tradable,
)
from app.database import db, utc_now
from app.models import ParsedSignal
from app.noise import is_noise, is_signal_candidate, noise_reason, profile_noise_reason
from app.signal_linker import context_text, decide_link, open_signal_from_row
from app.symbols import canonical_instrument
from app.validate import validation_issue
from app.ws_hub import hub

log = logging.getLogger("telebit")


def _snapshot(parsed: ParsedSignal) -> str:
    return json.dumps(
        {
            "action": parsed.action,
            "symbol": parsed.symbol,
            "side": parsed.side,
            "order_kind": parsed.order_kind,
            "entry": parsed.entry,
            "entry_from": parsed.entry_from,
            "entry_to": parsed.entry_to,
            "stop": parsed.stop.value if parsed.stop else None,
            "take_profits": [item.level.value for item in parsed.take_profits],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


async def ingest_message(*, text: str, source: dict[str, Any], event_kind: str = "new") -> None:
    preview = " ".join(text.split())[:180]
    channel_title = str(source.get("channel_title") or source["channel_id"])
    await hub.emit_log("INFO", f"Сообщение из {channel_title}: {preview}")

    async def persist(**fields) -> None:
        await db.record_telegram_message(source=source, text=text, **fields)

    profile = profile_from_dict(await db.get_channel_profile(str(source["channel_id"])))
    profile_noise = profile_noise_reason(text, profile.noise_patterns if profile else None)
    if profile_noise or is_noise(text) or not is_signal_candidate(text):
        await persist(
            parse_status="ignored",
            parser="noise",
            parsed_action="IGNORE",
            skip_reason=profile_noise or noise_reason(text) or "not_candidate",
            parsed_json=_snapshot(ParsedSignal(action="IGNORE", confidence=0.95)),
        )
        await hub.emit_log("INFO", "Сообщение отсеяно: не торговый сигнал.")
        return

    existing_row = await db.signal_row_for_message(str(source["channel_id"]), int(source["telegram_msg_id"]))
    reply_row = None
    reply_id = source.get("reply_to_msg_id")
    if reply_id:
        reply_row = await db.signal_row_for_message(str(source["channel_id"]), int(reply_id))
    open_rows = await db.recent_open_signals(str(source["channel_id"]))
    existing = open_signal_from_row(existing_row, text) if existing_row else None
    reply = None
    if reply_row:
        reply_text = await db.message_text(str(source["channel_id"]), int(reply_id)) or ""
        reply = open_signal_from_row(reply_row, reply_text)
    open_signals = [open_signal_from_row(row) for row in open_rows]
    context = context_text(reply, open_signals)
    if not context and reply_id:
        context = await db.message_text(str(source["channel_id"]), int(reply_id)) or ""

    settings = await db.public_settings()
    llm = await db.active_llm()
    parsed, used_llm = await parse_signal(
        text,
        llm_enabled=bool(settings["llm_enabled"]),
        api_key=llm["api_key"],
        model=llm["model"],
        provider=llm["provider"],
        context=context,
        system_prompt=profile.custom_parsing_prompt if profile else None,
        symbol_aliases=profile.symbol_aliases if profile else None,
    )
    if parsed.symbol:
        raw_symbol = parsed.symbol
        parsed.symbol = apply_symbol_aliases(
            parsed.symbol,
            profile.symbol_aliases if profile else None,
        ) or canonical_instrument(parsed.symbol)
        scale_parsed_prices(parsed, listed_price_multiplier(raw_symbol, parsed.symbol))
    parser_kind = "llm" if used_llm or parsed.parser == "llm" else "regex"
    await hub.emit_log(
        "INFO",
        f"Разбор ({parser_kind}): {parsed.action} {parsed.side} {parsed.symbol} conf={parsed.confidence:.2f}",
    )

    if parsed.ignored or (parsed.parser == "regex" and parsed.confidence < 0.6):
        await persist(
            parse_status="ignored",
            parser=parser_kind,
            parsed_action=parsed.action,
            skip_reason="low_confidence",
            parsed_json=_snapshot(parsed),
        )
        return
    if parsed.action == "NEW_ORDER" and not parsed.is_trade_setup:
        await persist(
            parse_status="ignored",
            parser=parser_kind,
            parsed_action=parsed.action,
            skip_reason="incomplete",
            parsed_json=_snapshot(parsed),
        )
        return

    issue = validation_issue(parsed)
    if issue:
        await persist(
            parse_status="failed",
            parser=parser_kind,
            parsed_action=parsed.action,
            skip_reason=issue,
            parsed_json=_snapshot(parsed),
        )
        await hub.emit_log("WARNING", f"Сигнал отклонён валидатором: {issue}")
        return

    now = datetime.now(timezone.utc)
    linked = decide_link(
        parsed,
        existing=existing,
        reply=reply,
        open_signals=open_signals,
        now=now,
    )
    if linked.skip:
        await persist(
            parse_status="ignored",
            parser=parser_kind,
            parsed_action=parsed.action,
            skip_reason=linked.reason or "skipped",
            parsed_json=_snapshot(parsed),
        )
        await hub.emit_log("INFO", f"Сигнал пропущен: {linked.reason or linked.kind}")
        return

    if parsed.action != "NEW_ORDER" and not linked.signal_id:
        await persist(
            parse_status="ignored",
            parser=parser_kind,
            parsed_action=parsed.action,
            skip_reason="unlinked",
            parsed_json=_snapshot(parsed),
        )
        await hub.emit_log("WARNING", "Управляющая команда без открытого сигнала.")
        return

    signal_id = linked.signal_id or str(uuid.uuid4())
    if not parsed.symbol and linked.symbol_hint:
        parsed.symbol = linked.symbol_hint
    if not parsed.side and linked.side_hint:
        parsed.side = linked.side_hint
    if parsed.action == "NEW_ORDER" and not parsed.symbol:
        await persist(
            parse_status="failed",
            parser=parser_kind,
            parsed_action=parsed.action,
            skip_reason="no_symbol",
            parsed_json=_snapshot(parsed),
        )
        await hub.emit_log("WARNING", "В сигнале нет тикера.")
        return
    if parsed.action == "NEW_ORDER" and not symbol_is_tradable(profile, parsed.symbol):
        await persist(
            parse_status="ignored",
            parser=parser_kind,
            parsed_action=parsed.action,
            skip_reason="unmapped_symbol",
            parsed_json=_snapshot(parsed),
        )
        await hub.emit_log("WARNING", f"Тикер {parsed.symbol} нет на Bybit, сигнал пропущен.")
        return

    status = "recognized"
    await db.upsert_signal(
        {
            "signal_id": signal_id,
            "channel_id": source["channel_id"],
            "telegram_msg_id": source["telegram_msg_id"],
            "reply_to_msg_id": source.get("reply_to_msg_id"),
            "parsed_at": utc_now(),
            "parser": parser_kind,
            "confidence": parsed.confidence,
            "action": parsed.action if parsed.action != "MODIFY_SL_TP" or not existing_row else parsed.action,
            "symbol": parsed.symbol,
            "side": parsed.side,
            "status": status,
            "raw_json": _snapshot(parsed),
            "text": text,
        }
    )
    await persist(
        parse_status="parsed",
        parser=parser_kind,
        parsed_action=parsed.action,
        skip_reason="",
        parsed_json=_snapshot(parsed),
    )
    leverage = extract_leverage(text) or (profile.default_leverage if profile else None)
    trade = await bybit_trader.execute_signal(parsed, signal_id, leverage=leverage)
    stats = await db.dashboard_stats()
    signal_payload = {
        "signal_id": signal_id,
        "channel": channel_title,
        "action": parsed.action,
        "symbol": parsed.symbol,
        "side": parsed.side,
        "status": trade.get("status") or status,
        "parser": parser_kind,
        "text": preview,
        "parsed_at": utc_now(),
    }
    await hub.broadcast("signal", signal_payload)
    await hub.broadcast("stats", stats)
