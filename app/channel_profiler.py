"""Автокалибровка профиля Telegram-канала по истории сообщений."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pybit.unified_trading import HTTP

from app.ai_parser import resolve_model
from app.database import db
from app.llm import complete_json, llm_label, resolve_provider
from app.models import ChannelProfile, DetectedSymbol, ParsedSignal
from app.regex_parser import parse_regex
from app.symbols import canonical_instrument
from app.tg_export import HistoryMessage

log = logging.getLogger("telebit")

_PROFILE_SYSTEM = (
    "You analyze a Telegram crypto-signal channel and return one JSON object, no other text. "
    "Shape: {"
    '"signal_keywords":["..."],'
    '"noise_patterns":["..."],'
    '"custom_parsing_prompt":"...",'
    '"default_leverage":null,'
    '"symbol_aliases":{"ASTER":"ASTERUSDT"}'
    "}. "
    "signal_keywords: short phrases that mark a new trade setup. "
    "noise_patterns: Python regular expressions that match ONLY updates and junk "
    "(TP hit, stop-loss hit, daily results, ads) so a bot can drop them without an LLM. "
    "Never match a new setup that contains Entry Zone or Entry Target. "
    "Do not use bare ✅, Long, or Short as alternatives. Group alternatives with parentheses. "
    "custom_parsing_prompt: a complete English system prompt that extracts one trading instruction "
    "from THIS channel's message format. It must require a JSON reply with keys "
    "action, symbol, side, order_kind, entry, entry_from, entry_to, stop, take_profits. "
    "Cover Entry Zone vs Entry as market, Leverage like Cross (5X) with fallback to default leverage, "
    "and hashtags like #ASTER mapped to ASTERUSDT. "
    "default_leverage: integer if the channel usually states leverage, else null. "
    "symbol_aliases: map raw tickers and hashtags to Bybit USDT perpetual symbols."
)

_FALLBACK_NOISE = [
    r"достигнут(?:ы)?\s+(?:все\s+)?тейк",
    r"сработал\s+стоп",
    r"чистое\s+движение",
    r"tp\s*\d*\s*(?:hit|reached|done)",
    r"stop(?:\s*loss)?\s*(?:hit|reached)",
]

_TICKER_PATTERNS = (
    re.compile(r"#([A-Za-z0-9]{2,20})\b"),
    re.compile(r"\b([A-Za-z0-9]{2,20})\s*/\s*USDT\b", re.IGNORECASE),
    re.compile(r"\b([A-Za-z0-9]{2,20}USDT)\b", re.IGNORECASE),
)

_LEVERAGE = re.compile(r"(?:leverage|плечо)\s*[:=]?\s*(?:cross|isolated)?\s*\(?\s*(\d+)\s*x", re.IGNORECASE)

_instruments_cache: set[str] | None = None


def extract_leverage(text: str) -> int | None:
    match = _LEVERAGE.search(text or "")
    if not match:
        return None
    value = int(match.group(1))
    return value if 1 <= value <= 100 else None


def collect_raw_tickers(messages: list[HistoryMessage]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for item in messages:
        for pattern in _TICKER_PATTERNS:
            for match in pattern.finditer(item.text):
                raw = match.group(1).upper()
                if raw in seen or not any(ch.isalpha() for ch in raw):
                    continue
                seen.add(raw)
                found.append(raw)
    return found


def representative_sample(messages: list[HistoryMessage], limit: int = 64) -> list[HistoryMessage]:
    """Смешивает сигналы, апдейты и прочий текст для калибровки."""
    signals: list[HistoryMessage] = []
    updates: list[HistoryMessage] = []
    other: list[HistoryMessage] = []
    for item in messages:
        upper = item.text.upper()
        if "ENTRY ZONE" in upper or "ENTRY AS MARKET" in upper or "ENTRY TARGET" in upper:
            signals.append(item)
        elif any(token in upper for token in ("ТЕЙК", "СТОП-ЛОСС", "TAKE PROFIT", "STOP LOSS", "Чистое".upper())):
            updates.append(item)
        else:
            other.append(item)
    picked: list[HistoryMessage] = []
    for bucket, quota in ((signals, 28), (updates, 20), (other, 16)):
        if not bucket:
            continue
        step = max(1, len(bucket) // quota)
        picked.extend(bucket[::step][:quota])
    if len(picked) < min(limit, len(messages)):
        for item in messages:
            if item not in picked:
                picked.append(item)
            if len(picked) >= limit:
                break
    return picked[:limit]


_UPDATE_MARKERS = (
    "СРАБОТАЛ СТОП",
    "ДОСТИГНУТ ТЕЙК",
    "ДОСТИГНУТЫ ВСЕ ТЕЙК",
    "ЧИСТОЕ ДВИЖЕНИЕ",
    "ЗАКРЫТО В БЕЗУБЫТОК",
    "STOP LOSS HIT",
    "TAKE PROFIT HIT",
)


def is_new_setup(text: str) -> bool:
    folded = text or ""
    upper = folded.upper()
    if any(marker in upper for marker in _UPDATE_MARKERS):
        return False
    if "ENTRY ZONE" in upper or "ENTRY TARGET" in upper or "ENTRY AS MARKET" in upper:
        return True
    parsed = parse_regex(folded)
    return (
        parsed.action == "NEW_ORDER"
        and bool(parsed.side)
        and (parsed.entry is not None or parsed.entry_from is not None)
        and (parsed.stop is not None or bool(parsed.take_profits))
    )


def _pattern_matches(text: str, pattern: str) -> bool:
    raw = (pattern or "").strip()
    if not raw:
        return False
    try:
        return re.search(raw, text or "", flags=re.IGNORECASE | re.MULTILINE) is not None
    except re.error:
        return raw.lower() in (text or "").lower()


def match_noise_pattern(text: str, patterns: list[str]) -> str | None:
    if is_new_setup(text):
        return None
    folded = text or ""
    for pattern in patterns:
        raw = (pattern or "").strip()
        if raw and _pattern_matches(folded, raw):
            return raw
    return None


def sanitize_noise_patterns(patterns: list[str], texts: list[str]) -> list[str]:
    """Убирает regex, которые цепляют новые сетапы канала."""
    setups = [text for text in texts if is_new_setup(text)]
    kept: list[str] = []
    for pattern in patterns:
        raw = (pattern or "").strip()
        if not raw:
            continue
        if any(_pattern_matches(text, raw) for text in setups):
            log.warning("Шумовой паттерн отброшен, потому что совпадает с сигналом: %s", raw)
            continue
        kept.append(raw)
    return kept


def apply_symbol_aliases(symbol: str, aliases: dict[str, str] | None) -> str:
    token = (symbol or "").strip().upper().lstrip("#")
    if not token:
        return ""
    mapping = aliases or {}
    if token in mapping:
        return canonical_instrument(mapping[token])
    stripped = token[:-4] if token.endswith("USDT") and len(token) > 4 else token
    if stripped in mapping:
        return canonical_instrument(mapping[stripped])
    return canonical_instrument(token)


def profile_from_dict(data: dict[str, Any] | None) -> ChannelProfile | None:
    if not data:
        return None
    symbols = []
    for item in data.get("detected_symbols") or []:
        if isinstance(item, dict):
            symbols.append(DetectedSymbol.model_validate(item))
    leverage = data.get("default_leverage")
    try:
        leverage_i = int(leverage) if leverage not in (None, "") else None
    except (TypeError, ValueError):
        leverage_i = None
    aliases = data.get("symbol_aliases") or {}
    if not isinstance(aliases, dict):
        aliases = {}
    return ChannelProfile(
        channel_id=str(data.get("channel_id") or ""),
        title=str(data.get("title") or ""),
        signal_keywords=[str(x) for x in (data.get("signal_keywords") or []) if str(x).strip()],
        noise_patterns=[str(x) for x in (data.get("noise_patterns") or []) if str(x).strip()],
        custom_parsing_prompt=str(data.get("custom_parsing_prompt") or ""),
        default_leverage=leverage_i,
        symbol_aliases={str(k).upper(): str(v).upper() for k, v in aliases.items()},
        detected_symbols=symbols,
        history_count=int(data.get("history_count") or 0),
        updated_at=str(data.get("updated_at") or ""),
    )


def symbol_is_tradable(profile: ChannelProfile | None, symbol: str) -> bool:
    if not profile or not symbol:
        return True
    wanted = canonical_instrument(symbol)
    if not profile.detected_symbols:
        return True
    for item in profile.detected_symbols:
        mapped = item.bybit_symbol or item.symbol
        if canonical_instrument(mapped) == wanted or canonical_instrument(item.symbol) == wanted:
            return item.status in {"available", "mapped"}
    return True


async def analyze_channel_history(
    *,
    channel_id: str,
    title: str,
    messages: list[HistoryMessage],
    api_key: str,
    model: str,
    provider: str = "",
) -> ChannelProfile:
    if not messages:
        raise ValueError("В истории нет текстовых сообщений для калибровки")
    sample = representative_sample(messages)
    local_tickers = collect_raw_tickers(messages)
    grok = await _ask_grok_profile(
        sample, api_key=api_key, model=model, title=title, provider=provider
    )
    keywords = _string_list(grok.get("signal_keywords")) or ["Entry Zone", "Entry Target", "Long", "Short"]
    noise = sanitize_noise_patterns(
        _merge_patterns(_string_list(grok.get("noise_patterns")), _FALLBACK_NOISE),
        [item.text for item in messages],
    )
    prompt = _ensure_parser_schema(str(grok.get("custom_parsing_prompt") or "").strip() or _default_prompt())
    aliases = _alias_map(grok.get("symbol_aliases"), local_tickers)
    leverage = grok.get("default_leverage")
    try:
        default_leverage = int(leverage) if leverage not in (None, "") else _guess_leverage(messages)
    except (TypeError, ValueError):
        default_leverage = _guess_leverage(messages)
    detected = await resolve_detected_symbols(local_tickers, aliases)
    profile = ChannelProfile(
        channel_id=channel_id,
        title=title,
        signal_keywords=keywords,
        noise_patterns=noise,
        custom_parsing_prompt=prompt,
        default_leverage=default_leverage,
        symbol_aliases=aliases,
        detected_symbols=detected,
        history_count=len(messages),
    )
    await db.replace_channel_history(
        channel_id,
        [
            {
                "msg_id": item.msg_id,
                "date_unixtime": item.date_unixtime,
                "reply_to_msg_id": item.reply_to_message_id,
                "text": item.text,
            }
            for item in messages
        ],
    )
    await db.save_channel_profile(channel_id, title, profile.model_dump())
    stored = await db.get_channel_profile(channel_id)
    return profile_from_dict(stored) or profile


def map_to_listed_symbol(symbol: str, instruments: set[str]) -> tuple[str, str]:
    """Ищет USDT-перп, включая префиксы 1000PEPE / 1000BONK."""
    wanted = canonical_instrument(symbol)
    if wanted in instruments:
        return wanted, "available"
    base = wanted[:-4] if wanted.endswith("USDT") else wanted
    for prefix in ("1000", "10000", "1000000"):
        candidate = f"{prefix}{base}USDT"
        if candidate in instruments:
            return candidate, "mapped"
    return wanted, "unmapped"


def listed_price_multiplier(raw_symbol: str, listed_symbol: str) -> float:
    raw = canonical_instrument(raw_symbol)
    listed = canonical_instrument(listed_symbol)
    if not raw or not listed or raw == listed:
        return 1.0
    raw_base = raw[:-4] if raw.endswith("USDT") else raw
    listed_base = listed[:-4] if listed.endswith("USDT") else listed
    for prefix in ("1000000", "10000", "1000"):
        if listed_base == f"{prefix}{raw_base}":
            return float(prefix)
    return 1.0


def scale_parsed_prices(parsed: ParsedSignal, multiplier: float) -> None:
    if multiplier == 1.0:
        return
    if parsed.entry is not None:
        parsed.entry *= multiplier
    if parsed.entry_from is not None:
        parsed.entry_from *= multiplier
    if parsed.entry_to is not None:
        parsed.entry_to *= multiplier
    if parsed.stop is not None and parsed.stop.kind == "price":
        parsed.stop.value *= multiplier
    for item in parsed.take_profits:
        if item.level.kind == "price":
            item.level.value *= multiplier
    parsed.entries = [value * multiplier for value in parsed.entries]


async def resolve_detected_symbols(raw_tickers: list[str], aliases: dict[str, str]) -> list[DetectedSymbol]:
    instruments = await load_linear_symbols()
    result: list[DetectedSymbol] = []
    seen: set[str] = set()
    for raw in raw_tickers:
        mapped = apply_symbol_aliases(aliases.get(raw, raw), aliases)
        listed, status = map_to_listed_symbol(mapped, instruments)
        key = listed or mapped
        if not key or key in seen:
            continue
        seen.add(key)
        if status == "unmapped":
            result.append(DetectedSymbol(raw=raw, symbol=mapped, status="unmapped", bybit_symbol=""))
        else:
            final_status = "mapped" if listed != canonical_instrument(raw) or status == "mapped" else "available"
            result.append(DetectedSymbol(raw=raw, symbol=listed, status=final_status, bybit_symbol=listed))
            aliases[raw.upper().lstrip("#")] = listed
    result.sort(key=lambda item: (item.status == "unmapped", item.symbol))
    return result


async def load_linear_symbols() -> set[str]:
    global _instruments_cache
    if _instruments_cache is not None:
        return _instruments_cache
    symbols = await _fetch_linear_symbols()
    _instruments_cache = symbols
    return symbols


async def _fetch_linear_symbols() -> set[str]:
    import asyncio

    def _pull() -> set[str]:
        client = HTTP(testnet=False)
        found: set[str] = set()
        cursor = None
        for _ in range(20):
            kwargs: dict[str, Any] = {"category": "linear", "limit": 1000}
            if cursor:
                kwargs["cursor"] = cursor
            response = client.get_instruments_info(**kwargs)
            if int(response.get("retCode", -1)) != 0:
                raise RuntimeError(response.get("retMsg") or "Bybit instruments error")
            result = response.get("result") or {}
            for item in result.get("list") or []:
                symbol = str(item.get("symbol") or "").upper()
                status = str(item.get("status") or "")
                quote = str(item.get("quoteCoin") or "")
                if symbol and quote == "USDT" and status in {"", "Trading"}:
                    found.add(symbol)
            cursor = result.get("nextPageCursor") or ""
            if not cursor:
                break
        return found

    return await asyncio.to_thread(_pull)


async def _ask_grok_profile(
    sample: list[HistoryMessage],
    *,
    api_key: str,
    model: str,
    title: str,
    provider: str = "",
) -> dict[str, Any]:
    resolved_provider = resolve_provider(provider, model)
    label = llm_label(resolved_provider)
    if not (api_key or "").strip():
        raise ValueError("Не задан API key для калибровки канала")
    lines = []
    for item in sample:
        preview = " ".join(item.text.split())
        lines.append(f"[{item.msg_id}] {preview[:700]}")
    user = (
        f"Channel title: {title}\n"
        "Sample messages:\n" + "\n\n".join(lines)
    )
    raw = await complete_json(
        api_key=api_key,
        model=resolve_model(model, resolved_provider),
        provider=resolved_provider,
        timeout=60.0,
        messages=[
            {"role": "system", "content": _PROFILE_SYSTEM},
            {"role": "user", "content": user},
        ],
    )
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"{label} не вернул JSON профиля канала")
    data = json.loads(raw[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Профиль канала должен быть JSON-объектом")
    return data


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _merge_patterns(primary: list[str], fallback: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in primary + fallback:
        key = item.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(key)
    return result


def _alias_map(raw: Any, tickers: list[str]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            src = str(key).upper().lstrip("#")
            dst = canonical_instrument(str(value))
            if src and dst:
                aliases[src] = dst
    for ticker in tickers:
        aliases.setdefault(ticker, canonical_instrument(ticker))
        if ticker.endswith("USDT"):
            aliases.setdefault(ticker[:-4], canonical_instrument(ticker))
    return aliases


def _guess_leverage(messages: list[HistoryMessage]) -> int | None:
    counts: dict[int, int] = {}
    for item in messages:
        value = extract_leverage(item.text)
        if value:
            counts[value] = counts.get(value, 0) + 1
    if not counts:
        return None
    return max(counts, key=counts.get)


def _ensure_parser_schema(prompt: str) -> str:
    from app.ai_parser import _SYSTEM

    text = (prompt or "").strip()
    if "NEW_ORDER" in text and "take_profits" in text:
        return text
    return f"{_SYSTEM}\nChannel-specific notes:\n{text or _default_prompt()}"


def _default_prompt() -> str:
    from app.ai_parser import _SYSTEM

    return (
        _SYSTEM
        + " This channel often posts #TICKER/USDT Long|Short, Entry Zone min - max, "
        "Entry Target price (Entry as market), Take-Profit Targets as numbered lines, "
        "Stop Target, and optional Leverage: Cross (5X). Map #ASTER to ASTERUSDT. "
        "Updates like 'Достигнут тейк-профит' or 'Сработал стоп-лосс' are IGNORE."
    )


def looks_like_signal(text: str, profile: ChannelProfile | None) -> bool:
    parsed = parse_regex(text)
    if parsed.action == "NEW_ORDER" and parsed.side:
        return True
    if not profile:
        return False
    upper = (text or "").upper()
    return any(keyword.upper() in upper for keyword in profile.signal_keywords)
