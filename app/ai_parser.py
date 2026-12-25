"""Разбор текста сигнала через Grok (xAI) и запасной regex."""

from __future__ import annotations

import json
import logging
from typing import Any

from openai import AsyncOpenAI

from app.config import DEFAULT_GROK_MODEL, GROK_MODELS, XAI_BASE_URL
from app.models import Level, ParsedSignal, TakeProfit
from app.regex_parser import parse_regex
from app.symbols import canonical_instrument
from app.validate import validation_issue

log = logging.getLogger("telebit")

# Системный промпт TeleBridge: одна торговая инструкция, строгий JSON.
_SYSTEM = (
    "You extract one trading instruction from a Telegram message. "
    "Reply with one JSON object and no other text. Use this shape: "
    '{"action":"NEW_ORDER|MODIFY_SL_TP|CLOSE_PARTIAL|CLOSE_ALL|BREAKEVEN|IGNORE",'
    '"symbol":"","side":"BUY|SELL","order_kind":"MARKET|LIMIT|STOP|AUTO_PENDING",'
    '"entry":null,"entry_from":null,"entry_to":null,'
    '"stop":null,"take_profits":[],"close_percent":null,"tp_index":null,'
    '"offset_points":0,"also_breakeven":false}. '
    "stop and take_profits items are {\"kind\":\"price|pips\",\"value\":number}. "
    "Prices are absolute and must be positive. Pips stay pips; if prices are in pips, kind must be pips. "
    "For BUY, SL must be below entry (or below the zone midpoint). For SELL, SL must be above entry. "
    "Entry like 3618/3616 or 3685-3688 is a zone: set entry_from and entry_to. "
    "BUY NOW / SELL NOW is MARKET even without SL/TP. tp open / no sl keeps stop null and take_profits []. "
    "Move SL to entry / SL to BE / SL в БУ is BREAKEVEN. Close half / фиксируем половину is CLOSE_PARTIAL "
    "close_percent=50; if the rest goes to BE, also_breakeven=true. Close gold / cancel limit is CLOSE_ALL. "
    "If Channel context is an open NEW_ORDER without SL/TP and the current text adds SL/TP for the same "
    "symbol and side, use MODIFY_SL_TP, not a second NEW_ORDER. "
    "TP HIT, target reached, pips profit, тейк достигнут, закрыли в плюс, результат дня, ads and results "
    "are IGNORE, not NEW_ORDER. Use IGNORE when the text is not a trade instruction. "
    "NEW, UPDATE and UPDATED are labels, not symbols. "
    "Crypto tickers like BTC, ETH, SOL mean USDT perpetual: return BTCUSDT, ETHUSDT, SOLUSDT."
)


def resolve_model(name: str) -> str:
    value = (name or "").strip()
    if value in GROK_MODELS:
        return value
    return DEFAULT_GROK_MODEL


def _map_symbol(symbol: str, aliases: dict[str, str] | None) -> str:
    if not symbol:
        return ""
    if aliases:
        from app.channel_profiler import apply_symbol_aliases

        return apply_symbol_aliases(symbol, aliases)
    return canonical_instrument(symbol)


async def parse_signal(
    text: str,
    *,
    llm_enabled: bool,
    api_key: str,
    model: str,
    context: str = "",
    system_prompt: str | None = None,
    symbol_aliases: dict[str, str] | None = None,
) -> tuple[ParsedSignal, bool]:
    """Сначала regex, при необходимости Grok. Возвращает (сигнал, использован_llm)."""
    regex = parse_regex(text)
    can_llm = llm_enabled and bool((api_key or "").strip())
    complete = (
        regex.action == "NEW_ORDER"
        and bool(regex.side)
        and regex.stop is not None
        and bool(regex.take_profits)
    )
    if regex.ignored and regex.confidence >= 0.9:
        regex.symbol = _map_symbol(regex.symbol, symbol_aliases) if regex.symbol else ""
        return regex, False
    if complete:
        regex.symbol = _map_symbol(regex.symbol, symbol_aliases) if regex.symbol else ""
        return regex, False
    if not can_llm:
        regex.symbol = _map_symbol(regex.symbol, symbol_aliases) if regex.symbol else regex.symbol
        return regex, False
    try:
        parsed = await parse_llm(
            text,
            api_key=api_key,
            model=model,
            context=context,
            system_prompt=system_prompt,
        )
        parsed = overlay_regex_entry(parsed, regex)
        parsed.symbol = _map_symbol(parsed.symbol, symbol_aliases) if parsed.symbol else parsed.symbol
        return parsed, True
    except Exception as exc:
        log.warning("Grok не разобрал сообщение: %s", exc)
        regex.symbol = _map_symbol(regex.symbol, symbol_aliases) if regex.symbol else regex.symbol
        return regex, False


async def parse_llm(
    text: str,
    *,
    api_key: str,
    model: str,
    context: str = "",
    system_prompt: str | None = None,
) -> ParsedSignal:
    raw = await _complete(api_key, resolve_model(model), text, context, system_prompt=system_prompt)
    return _from_json(raw)


async def probe_llm(api_key: str, model: str) -> str:
    if not api_key.strip():
        raise ValueError("Не задан ключ XAI_API_KEY")
    raw = await _complete(api_key, resolve_model(model), "ping", "")
    if not raw.strip():
        raise RuntimeError("Grok вернул пустой ответ")
    return f"Grok подключён, модель {resolve_model(model)}"


def overlay_regex_entry(parsed: ParsedSignal, regex: ParsedSignal) -> ParsedSignal:
    if not parsed.symbol and regex.symbol:
        parsed.symbol = regex.symbol
    if parsed.symbol:
        parsed.symbol = canonical_instrument(parsed.symbol)
    if parsed.action != "NEW_ORDER" or regex.action != "NEW_ORDER":
        return parsed
    if parsed.entry is None and regex.entry is not None:
        parsed.entry = regex.entry
        if parsed.order_kind == "MARKET":
            parsed.order_kind = "AUTO_PENDING"
    if parsed.entry_from is None and regex.entry_from is not None:
        parsed.entry_from = regex.entry_from
        parsed.entry_to = regex.entry_to
        if not parsed.open_at_market and parsed.order_kind == "MARKET":
            parsed.order_kind = "AUTO_PENDING"
    return parsed


def _user_content(text: str, context: str = "") -> str:
    if not (context or "").strip():
        return text
    return (
        "Channel context (parent message or last active signal):\n"
        f"{context.strip()}\n\n"
        "Current message:\n"
        f"{text}"
    )


async def _complete(
    api_key: str,
    model: str,
    text: str,
    context: str,
    system_prompt: str | None = None,
) -> str:
    client = AsyncOpenAI(api_key=api_key, base_url=XAI_BASE_URL, timeout=20.0)
    response = await client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": (system_prompt or "").strip() or _SYSTEM},
            {"role": "user", "content": _user_content(text, context)},
        ],
    )
    content = response.choices[0].message.content or ""
    return str(content)


def _from_json(raw: str) -> ParsedSignal:
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Ответ модели не содержит JSON")
    data = json.loads(raw[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Ответ модели не является объектом")
    action = str(data.get("action") or "IGNORE")
    if action not in {"NEW_ORDER", "MODIFY_SL_TP", "CLOSE_PARTIAL", "CLOSE_ALL", "BREAKEVEN", "IGNORE"}:
        action = "IGNORE"
    takes = []
    for index, item in enumerate(data.get("take_profits") or [], start=1):
        level = _json_level(item)
        if level is not None:
            takes.append(TakeProfit(index=index, level=level))
    close_percent = data.get("close_percent")
    tp_index = data.get("tp_index")
    close_mode = None
    close_value = None
    if tp_index is not None and str(tp_index) != "":
        close_mode = "TP_INDEX"
        close_value = _optional_float(tp_index)
    elif close_percent is not None:
        close_mode = "PERCENT"
        close_value = _optional_float(close_percent)
    parsed = ParsedSignal(
        action=action,
        confidence=0.8 if action != "IGNORE" else 0.2,
        symbol=canonical_instrument(str(data.get("symbol") or "")),
        side=str(data.get("side") or ""),
        order_kind=str(data.get("order_kind") or "MARKET"),
        entry=_optional_float(data.get("entry")),
        entry_from=_optional_float(data.get("entry_from")),
        entry_to=_optional_float(data.get("entry_to")),
        stop=_json_level(data.get("stop")),
        take_profits=takes,
        close_mode=close_mode,
        close_value=close_value,
        offset_points=int(data.get("offset_points") or 0),
        also_breakeven=bool(data.get("also_breakeven")),
        parser="llm",
    )
    if validation_issue(parsed):
        parsed.action = "IGNORE"
        parsed.confidence = 0.2
    return parsed


def _json_level(value: Any) -> Level | None:
    if not isinstance(value, dict) or "value" not in value:
        return None
    kind = "pips" if value.get("kind") == "pips" else "price"
    return Level(kind=kind, value=float(value["value"]))


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return float(value)
