"""Фильтр шума: отсекает отчёты, рекламу и сообщения без торговой команды."""

from __future__ import annotations

import re

from app.models import ParsedSignal
from app.regex_parser import SIDE_WORDS, SKIP_TOKENS, is_summary, normalize_text, parse_regex
from app.symbols import canonical_instrument, normalize_instrument_token

_DIRECTION = re.compile(
    r"\b(?:buy|sell|long|short|tp|sl|be|entry|limit|stop|market|"
    r"лонг|шорт|покупк|продаж|тейк|стоп|вход|бу)\b",
    re.IGNORECASE,
)
_ENTRY_NOW = re.compile(
    r"\b(?:buy|sell)\s+now\b|\bnow\s+(?:buy|sell)\b|"
    r"\b(?:buy|sell)\b(?:\s+\S+){0,4}\s+now\b|"
    r"\bnew\s+signal\b",
    re.IGNORECASE,
)


def profile_noise_reason(text: str, patterns: list[str] | None) -> str | None:
    """Совпадение с noise_patterns профиля канала."""
    if not patterns:
        return None
    from app.channel_profiler import match_noise_pattern

    return "profile_noise" if match_noise_pattern(text, patterns) else None


def noise_reason(text: str) -> str | None:
    """Код правила, если текст — шум, иначе None."""
    cleaned = " ".join(normalize_text(text).split())
    parsed_early = parse_regex(cleaned) if cleaned else ParsedSignal(action="IGNORE", confidence=0.0)
    if parsed_early.action in {"CLOSE_ALL", "CLOSE_PARTIAL", "BREAKEVEN", "MODIFY_SL_TP"}:
        return None
    if len(cleaned) < 8:
        return "too_short"
    if is_summary(cleaned) and not _ENTRY_NOW.search(cleaned):
        return "summary"
    upper = cleaned.upper()
    if _DIRECTION.search(cleaned):
        return None
    if _looks_like_ticker(upper):
        return None
    parsed = parse_regex(cleaned)
    if parsed.action != "IGNORE" and parsed.confidence >= 0.6:
        return None
    return "no_direction"


def is_noise(text: str) -> bool:
    return noise_reason(text) is not None


def is_signal_candidate(text: str) -> bool:
    folded = normalize_text(text)
    if is_noise(folded) or (is_summary(folded) and not _ENTRY_NOW.search(folded)):
        return False
    parsed = parse_regex(folded)
    if parsed.action in {"CLOSE_ALL", "CLOSE_PARTIAL", "BREAKEVEN", "MODIFY_SL_TP"}:
        return True
    if parsed.is_trade_setup:
        return True
    upper = " ".join(folded.split()).upper()
    if _ENTRY_NOW.search(upper):
        return True
    has_side = bool(re.search(r"\b(?:BUY|SELL|LONG|SHORT|ПОКУПКА|ПРОДАЖА|ЛОНГ|ШОРТ)\b", upper))
    has_sl = bool(re.search(r"\b(?:SL|STOP\s*LOSS|STOP\s*TARGET|СТОП)\b", upper))
    has_tp = bool(re.search(r"\b(?:TP\d*|TAKE\s*PROFIT|ТЕЙК)\b", upper))
    has_open = bool(re.search(r"\bTP\s*OPEN\b|\bNO\s+SL\b", upper))
    return has_side and (has_sl or has_tp or has_open)


def _looks_like_ticker(upper: str) -> bool:
    for match in re.finditer(r"\b[A-Z][A-Z0-9]{1,14}(?:USDT)?\b", upper):
        token = match.group(0)
        if token in SKIP_TOKENS or token in SIDE_WORDS or token.startswith("TP"):
            continue
        if canonical_instrument(normalize_instrument_token(token)):
            return True
    return False
