"""Проверка цен и стороны стопа после разбора."""

from __future__ import annotations

from app.models import ParsedSignal


def entry_anchor(parsed: ParsedSignal) -> float | None:
    if parsed.entry is not None:
        return parsed.entry
    if parsed.entry_from is not None and parsed.entry_to is not None:
        return (parsed.entry_from + parsed.entry_to) / 2
    if parsed.entry_from is not None:
        return parsed.entry_from
    if parsed.entry_to is not None:
        return parsed.entry_to
    return None


def stop_side_valid(side: str, entry: float, stop: float) -> bool:
    if side == "BUY":
        return stop < entry
    if side == "SELL":
        return stop > entry
    return True


def validation_issue(parsed: ParsedSignal) -> str | None:
    """Стабильный код ошибки, если инструкцию нельзя исполнять."""
    if parsed.ignored or parsed.action in {"CLOSE_PARTIAL", "CLOSE_ALL", "BREAKEVEN"}:
        return None
    prices: list[float] = []
    for value in (parsed.entry, parsed.entry_from, parsed.entry_to):
        if value is not None:
            prices.append(value)
    if parsed.stop is not None and parsed.stop.kind == "price":
        prices.append(parsed.stop.value)
    for item in parsed.take_profits:
        if item.level.kind == "price":
            prices.append(item.level.value)
    for value in prices:
        if value <= 0:
            return "bad_price"
    if parsed.action == "NEW_ORDER" and parsed.stop is not None and parsed.stop.kind == "price":
        anchor = entry_anchor(parsed)
        if anchor is not None and parsed.side and not stop_side_valid(parsed.side, anchor, parsed.stop.value):
            return "bad_stop"
    return None
