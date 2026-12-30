"""Запасной regex-разбор сигналов. Логика перенесена из TeleBridge и адаптирована под крипту."""

from __future__ import annotations

import re
import unicodedata

from app.models import Level, ParsedSignal, TakeProfit
from app.symbols import STATUS_WORDS, canonical_instrument, normalize_instrument_token

_SIDE = {
    "BUY": "BUY",
    "SELL": "SELL",
    "LONG": "BUY",
    "SHORT": "SELL",
    "ПОКУПКА": "BUY",
    "ПРОДАЖА": "SELL",
    "ЛОНГ": "BUY",
    "ШОРТ": "SELL",
}
_SKIP = set(_SIDE) | {
    "SL", "TP", "TP1", "TP2", "TP3", "TP4", "ENTRY", "STOP", "LOSS", "MARKET",
    "LIMIT", "NOW", "ALL", "BUYLIMIT", "SELLLIMIT", "BUYSTOP", "SELLSTOP",
    "ZONE", "HALF", "CLOSE", "CANCEL", "MANUAL", "MANUALLY", "OPEN", "REST",
    "TARGET", "TARGETS", "PROFIT", "LEVERAGE", "HIT", "DONE", "MOVE", "ORDER",
    "ORDERS", "PENDING", "SIGNAL", "THE", "FROM", "WITH", "USDT", "USD",
    "AS", "AT", "ON", "OR", "TO", "BY", "AND",
} | set(STATUS_WORDS)
_TICKER_BODY = r"[A-Z0-9]{2,20}"
_NUMBER = r"(\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?)"
_PIPS = r"(?:PIPS?|ПИПС\w*|ПУНКТ\w*)"
_ENTRY_CALL = re.compile(
    r"\b(?:BUY|SELL)\s+NOW\b|\bNOW\s+(?:BUY|SELL)\b|"
    r"\b(?:BUY|SELL)\b(?:\s+\S+){0,4}\s+NOW\b|"
    r"\bNEW\s+SIGNAL\b|\bENTRY\b|\bВХОД\b",
    re.IGNORECASE,
)
_TP_OPEN = re.compile(
    r"\bTP\s*OPEN\b|\bOPEN\s*TP\b|\bNO\s+SL\b|\bNO\s+TP\b|\bNO\s+STOP\b|"
    r"БЕЗ\s+(?:СТОП|ТЕЙК|SL|TP)",
    re.IGNORECASE,
)


def is_summary(text: str) -> bool:
    return _is_summary(_normalize(text).upper())


def parse_regex(text: str) -> ParsedSignal:
    cleaned = _normalize(text)
    upper = cleaned.upper()
    if not upper.strip():
        return ParsedSignal(action="IGNORE", confidence=0.0)
    if _is_summary(upper) and not _ENTRY_CALL.search(upper):
        return ParsedSignal(action="IGNORE", confidence=0.95)

    management = _management(upper)
    if management is not None:
        management.symbol = _symbol(upper)
        management.side = _side(upper)
        return management

    side = _side(upper)
    symbol = _symbol(upper)
    if not side and not symbol:
        return ParsedSignal(action="IGNORE", confidence=0.1)

    entry, entry_from, entry_to = _entry(upper)
    entries = [] if entry_from is not None else _entries(upper)
    if entries and entry is None:
        entry = entries[0]
    if entry is None and entry_from is None:
        zone = re.search(
            rf"\b(?:BUY|SELL|LONG|SHORT|ПОКУПКА|ПРОДАЖА|ЛОНГ|ШОРТ)\s+{_NUMBER}\s*/\s*{_NUMBER}\b",
            upper,
        )
        if zone:
            low = min(_number(zone.group(1)), _number(zone.group(2)))
            high = max(_number(zone.group(1)), _number(zone.group(2)))
            entry, entry_from, entry_to = None, low, high
        else:
            bare = re.search(
                rf"\b(?:BUY|SELL|LONG|SHORT|ПОКУПКА|ПРОДАЖА|ЛОНГ|ШОРТ)\s+{_NUMBER}\b",
                upper,
            )
            if bare:
                entry = _number(bare.group(1))
    stop = _stop(upper)
    takes = _takes(upper)
    open_now = _open_now(upper)
    tp_open = bool(_TP_OPEN.search(upper))
    kind = _order_kind(upper, entry, entry_from, open_now)
    incomplete_ok = open_now or tp_open or stop is not None or bool(takes) or entry is not None or entry_from is not None
    if not side or not incomplete_ok:
        return ParsedSignal(action="IGNORE", confidence=0.2, symbol=symbol, side=side)
    if stop is None and not takes and not open_now and not tp_open and entry is None and entry_from is None:
        return ParsedSignal(action="IGNORE", confidence=0.2, symbol=symbol, side=side)
    if stop and takes:
        confidence = 0.86 if symbol else 0.7
    elif open_now or tp_open:
        confidence = 0.82 if symbol else 0.7
    else:
        confidence = 0.72 if symbol else 0.65
    return ParsedSignal(
        action="NEW_ORDER",
        confidence=confidence,
        symbol=symbol,
        side=side,
        order_kind=kind,
        entry=entry,
        entry_from=entry_from,
        entry_to=entry_to,
        stop=stop,
        take_profits=takes,
        entries=entries,
        volume=_lot(upper),
        open_at_market=open_now,
        parser="regex",
    )


def normalize_text(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text or "")
    folded = folded.replace("\u00a0", " ").replace("—", "-").replace("–", "-")
    return re.sub(r"(?i)take\s*-\s*profit", "Take Profit", folded)


def _normalize(text: str) -> str:
    return normalize_text(text)


def _open_now(upper: str) -> bool:
    if re.search(r"\b(?:BUY|SELL)\s+NOW\b", upper):
        return True
    if re.search(r"\b(?:BUY|SELL)\b(?:\s+\S+){0,4}\s+NOW\b", upper):
        return True
    if re.search(r"\bNOW\b(?:\s+\S+){0,4}\s+(?:BUY|SELL)\b", upper):
        return True
    if "AS MARKET" in upper or "ENTRY AS MARKET" in upper:
        return True
    return "СЕЙЧАС" in upper or "ПО РЫНКУ" in upper


def _is_summary(upper: str) -> bool:
    has_sl = bool(re.search(r"\b(?:SL|STOP\s*LOSS|СТОП)\b", upper))
    if re.search(r"HIT|REACHED", upper) and re.search(r"\bTP\b", upper) and not has_sl:
        return True
    if re.search(r"\bTP\s*[0-8]?\s*(?:HIT|REACHED|DONE|CLOSED)\b", upper):
        return True
    if re.search(r"\b(?:TAKE\s*PROFIT|ТЕЙК)\s*(?:HIT|REACHED|DONE|ДОСТИГН)", upper):
        return True
    if re.search(r"\bPIPS?\s+DONE\b", upper) and not has_sl:
        return True
    if re.search(r"\bPIPS?\s+PROFIT\b", upper):
        return True
    if re.search(r"\+\s*\d+\s*PIPS?\b", upper) and not has_sl:
        return True
    if re.search(r"\bTARGET\s+REACHED\b", upper):
        return True
    if re.search(r"ТЕЙК\s+ДОСТИГН", upper):
        return True
    if re.search(r"ЗАКРЫЛ[АОИЫ]?\s+В\s+ПЛЮС|ЗАКРЫТ[АОЫ]?\s+В\s+ПЛЮС", upper):
        return True
    if "ОТРАБОТА" in upper:
        return True
    if re.search(r"РЕЗУЛЬТАТ(?:Ы)?\s+ДНЯ", upper):
        return True
    if re.search(r"\b(?:WOW|AMAZING|CONGRATS?)\b", upper) and not re.search(r"\b(?:SL|ENTRY|ВХОД)\b", upper):
        return True
    if "ДОСТИГ" in upper and "ВХОД" not in upper and not re.search(r"\bSL\b", upper):
        return True
    if re.search(r"\b(?:ИТОГ|РЕЗУЛЬТАТЫ|RESULTS)\b", upper):
        return True
    if re.search(r"\bPROFIT\b", upper) and "TAKE" not in upper and not re.search(r"\bTP\b", upper):
        return True
    return False


def _lot(upper: str) -> float | None:
    match = re.search(rf"\b(?:LOT|LOTS|VOLUME|ЛОТ)\s*[:=]?\s*{_NUMBER}", upper)
    if not match:
        return None
    return _number(match.group(1))


def _entries(upper: str) -> list[float]:
    match = re.search(r"(?:ENTRIES|ENTRY|ВХОДЫ|ВХОД)\s*[:=]?\s*([0-9.,\s;/]+)", upper)
    if not match or "-" in match.group(1):
        return []
    numbers = [_number(item) for item in re.findall(r"\d+(?:[.,]\d+)?", match.group(1))]
    return numbers if len(numbers) >= 2 else []


def _side(upper: str) -> str:
    for word, side in _SIDE.items():
        if re.search(rf"\b{word}\b", upper):
            return side
    return ""


def _valid_ticker(token: str) -> bool:
    return bool(token) and bool(re.search(r"[A-Z]", token)) and token not in _SKIP and not token.startswith("TP")


def _symbol(upper: str) -> str:
    pair = re.search(rf"#?\b({_TICKER_BODY})\s*/\s*(USDT|USD|USDC)\b", upper)
    if pair and _valid_ticker(pair.group(1)):
        return canonical_instrument(pair.group(1) + pair.group(2))
    tagged = re.search(rf"#({_TICKER_BODY})\b", upper)
    if tagged and _valid_ticker(tagged.group(1)):
        return canonical_instrument(tagged.group(1))
    for match in re.finditer(rf"\b({_TICKER_BODY})(?:USDT|USD)?\b", upper):
        token = match.group(0)
        if _valid_ticker(match.group(1)) and token not in _SKIP:
            return canonical_instrument(token)
    return ""


def _order_kind(upper: str, entry: float | None, entry_from: float | None, open_now: bool) -> str:
    if re.search(r"\b(?:BUY|SELL)\s+LIMIT\b", upper) or "ЛИМИТ" in upper:
        return "LIMIT"
    if re.search(r"\b(?:BUY|SELL)\s+STOP\b", upper) or "СТОП ОРДЕР" in upper:
        return "STOP"
    if open_now:
        return "MARKET"
    if entry_from is not None:
        return "AUTO_PENDING"
    if entry is None and re.search(r"\b(?:MARKET|СЕЙЧАС|ПО РЫНКУ)\b", upper):
        return "MARKET"
    if entry is not None:
        return "AUTO_PENDING"
    return "MARKET"


def _entry(upper: str) -> tuple[float | None, float | None, float | None]:
    range_match = re.search(
        rf"(?:ЗОНА|ZONE)\s*[:=]?\s*{_NUMBER}\s*[-/]\s*{_NUMBER}",
        upper,
    )
    if not range_match:
        range_match = re.search(
            rf"(?:ENTRY(?:\s+(?:ZONE|TARGET))?|ВХОД|ЗОНА|ZONE)\s*[:=]?\s*{_NUMBER}\s*-\s*{_NUMBER}",
            upper,
        )
    if range_match:
        low = _number(range_match.group(1))
        high = _number(range_match.group(2))
        return None, min(low, high), max(low, high)
    now_zone = re.search(
        rf"\bNOW\b(?:\s+\S+){{0,4}}\s*{_NUMBER}\s*[-/]\s*{_NUMBER}",
        upper,
    )
    if now_zone:
        low = _number(now_zone.group(1))
        high = _number(now_zone.group(2))
        return None, min(low, high), max(low, high)
    single = re.search(rf"(?:ENTRY(?:\s+TARGET)?|ВХОД|@)\s*[:=]?\s*{_NUMBER}", upper)
    if single:
        return _number(single.group(1)), None, None
    return None, None, None


def _stop(upper: str) -> Level | None:
    if re.search(r"\bNO\s+SL\b|\bNO\s+STOP\b|БЕЗ\s+СТОП", upper):
        return None
    match = re.search(
        rf"\b(?:SL|STOP\s*LOSS|STOP\s*TARGET|СТОП(?:\s*-?\s*ЛОСС)?)\s*[:=]?\s*{_NUMBER}\s*({_PIPS})?",
        upper,
    )
    if not match:
        return None
    return _level(match.group(1), match.group(2))


def _takes(upper: str) -> list[TakeProfit]:
    if re.search(r"\bTP\s*OPEN\b|\bOPEN\s*TP\b|\bNO\s+TP\b|БЕЗ\s+ТЕЙК", upper):
        return []
    found: list[TakeProfit] = []
    patterns = (
        rf"\bTP\s*([1-8])\s*[:=]\s*{_NUMBER}\s*({_PIPS})?",
        rf"\bTP([1-8])\s+{_NUMBER}\s*({_PIPS})?",
        rf"\bTP\s*[:=]\s*{_NUMBER}\s*({_PIPS})?",
        rf"\bTP\s+{_NUMBER}\s*({_PIPS})?",
    )
    seen: set[tuple[int, int]] = set()
    for pattern in patterns:
        for match in re.finditer(pattern, upper):
            if match.start() in {item[0] for item in seen}:
                continue
            groups = match.groups()
            if len(groups) == 3:
                index = int(groups[0])
                raw, pips = groups[1], groups[2]
            else:
                index = len(found) + 1
                raw, pips = groups[0], groups[1]
            rest = upper[match.end() : match.end() + 12]
            if not pips and re.match(r"\s*(?:HIT|REACHED|DONE|CLOSED|PIPS|OPEN)\b", rest):
                continue
            seen.add((match.start(), match.end()))
            found.append(TakeProfit(index=index, level=_level(raw, pips)))
    if not found:
        for match in re.finditer(rf"\b(?:ТЕЙК|TAKE\s*PROFIT)\s*[:=]?\s*{_NUMBER}\s*({_PIPS})?", upper):
            found.append(
                TakeProfit(index=len(found) + 1, level=_level(match.group(1), match.group(2)))
            )
    if not found and re.search(r"TAKE\s*PROFIT|ТЕЙК", upper):
        for match in re.finditer(rf"(?:^|\n)\s*([1-8])\s*[.)]\s*{_NUMBER}", upper):
            found.append(TakeProfit(index=int(match.group(1)), level=Level(kind="price", value=_number(match.group(2)))))
    for offset, item in enumerate(found, start=1):
        if item.index < 1:
            item.index = offset
    return found[:8]


def _is_breakeven(upper: str) -> bool:
    if re.search(r"\b(?:BREAKEVEN|BE)\b", upper) or any(
        word in upper for word in ("БЕЗУБЫТ", "Б/У", " В БУ", "В Б/У", "SL В БУ", "СТОП В БУ")
    ):
        return True
    if re.search(r"(?:SL|STOP|СТОП).{0,20}(?:ENTRY|BE|Б/?У)", upper):
        return True
    if re.search(r"MOVE\s+(?:SL|STOP).{0,16}(?:ENTRY|BE)", upper):
        return True
    return False


def _is_close_partial(upper: str) -> bool:
    if re.search(r"(?:CLOSE|ЗАКРЫТЬ)\s*(\d{1,2})\s*%", upper):
        return True
    if re.search(r"\bCLOSE\s+HALF\b|ЗАКРЫТЬ\s+ПОЛОВИН|ФИКСИРУЕМ\s+ПОЛОВИН", upper):
        return True
    if "ПОЛОВИН" in upper or "PARTIAL" in upper:
        return True
    return False


def _is_close_all(upper: str) -> bool:
    if re.search(r"\bCLOSE\s+ALL\b|ЗАКРЫТЬ\s+ВС|ЗАКРЫТЬ\s+СДЕЛК", upper):
        return True
    if re.search(r"\bCLOSE\b.{0,24}\bMANUALLY\b", upper):
        return True
    if re.search(r"\bCANCEL\s+(?:THE\s+)?(?:LIMIT|ORDER|PENDING|ALL)\b", upper):
        return True
    if "ОТМЕНИТЬ" in upper:
        return True
    return False


def _management(upper: str) -> ParsedSignal | None:
    close_partial = _is_close_partial(upper)
    breakeven = _is_breakeven(upper)
    close_all = _is_close_all(upper)
    if close_partial:
        percent = re.search(r"(?:CLOSE|ЗАКРЫТЬ)\s*(\d{1,2})\s*%", upper)
        value = float(percent.group(1)) if percent else 50.0
        return ParsedSignal(
            action="CLOSE_PARTIAL",
            confidence=0.9,
            close_mode="PERCENT",
            close_value=value,
            also_breakeven=breakeven,
            parser="regex",
        )
    if close_all:
        return ParsedSignal(action="CLOSE_ALL", confidence=0.9, parser="regex")
    if breakeven:
        return ParsedSignal(action="BREAKEVEN", confidence=0.9, parser="regex")
    move_sl = re.search(rf"(?:SL|СТОП)\s*(?:TO|НА|К)\s*{_NUMBER}", upper)
    if move_sl or "ПЕРЕНОС СТОП" in upper or "СТОП В" in upper:
        stop = Level(kind="price", value=_number(move_sl.group(1))) if move_sl else None
        return ParsedSignal(action="MODIFY_SL_TP", confidence=0.84, stop=stop, parser="regex")
    return None


def _level(raw: str, pips: str | None) -> Level:
    value = _number(raw)
    if pips:
        return Level(kind="pips", value=value)
    return Level(kind="price", value=value)


def _number(raw: str) -> float:
    return float(raw.replace(",", "."))


# Экспорт для noise.py
SKIP_TOKENS = _SKIP
SIDE_WORDS = _SIDE
normalize_token = normalize_instrument_token
