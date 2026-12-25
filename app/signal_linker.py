"""Связь управляющих сообщений с уже открытым сигналом канала. Логика TeleBridge."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from app.models import ParsedSignal
from app.symbols import canonical_instrument

TWO_STAGE_SECONDS = 180
MANAGEMENT_HOURS = 24


@dataclass
class OpenSignal:
    signal_id: str
    symbol: str
    side: str
    telegram_msg_id: int
    parsed_at: datetime
    stop_loss: dict[str, Any] | None = None
    take_profits: list[dict[str, Any]] = field(default_factory=list)
    entry: dict[str, Any] | None = None
    entry_from: dict[str, Any] | None = None
    entry_to: dict[str, Any] | None = None
    text: str = ""

    @property
    def incomplete(self) -> bool:
        return self.stop_loss is None or not self.take_profits


@dataclass
class LinkDecision:
    parsed: ParsedSignal
    signal_id: str | None = None
    symbol_hint: str = ""
    side_hint: str = ""
    skip: bool = False
    reason: str | None = None
    kind: str = ""


def parse_utc(value: str) -> datetime:
    text = (value or "").replace("Z", "+00:00")
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def levels_unchanged(parsed: ParsedSignal, existing: OpenSignal | None) -> bool:
    if existing is None:
        return False
    new_sl = parsed.stop.value if parsed.stop and parsed.stop.kind == "price" else None
    old_sl = (existing.stop_loss or {}).get("value")
    if not _same_price(new_sl, old_sl):
        return False
    new_tps = [item.level.value for item in parsed.take_profits if item.level.kind == "price"]
    old_tps = [_price_value(item.get("price") or item) for item in existing.take_profits]
    if len(new_tps) != len(old_tps):
        return False
    return all(_same_price(left, right) for left, right in zip(new_tps, old_tps, strict=True))


def decide_link(
    parsed: ParsedSignal,
    *,
    existing: OpenSignal | None,
    reply: OpenSignal | None,
    open_signals: list[OpenSignal],
    now: datetime,
) -> LinkDecision:
    if parsed.ignored:
        return LinkDecision(parsed, skip=True, kind="ignored")
    wanted = canonical_instrument(parsed.symbol).upper() if parsed.symbol else ""
    if parsed.action == "NEW_ORDER":
        if existing is not None:
            if levels_unchanged(parsed, existing):
                return LinkDecision(
                    parsed,
                    signal_id=existing.signal_id,
                    skip=True,
                    reason="duplicate_message",
                    kind="duplicate_message",
                )
            parsed.action = "MODIFY_SL_TP"
            return LinkDecision(
                parsed,
                signal_id=existing.signal_id,
                symbol_hint=existing.symbol,
                side_hint=existing.side or parsed.side,
                kind="edited_update",
            )
        incomplete = _two_stage_match(parsed, open_signals, wanted, now)
        if incomplete is not None:
            parsed.action = "MODIFY_SL_TP"
            return LinkDecision(
                parsed,
                signal_id=incomplete.signal_id,
                symbol_hint=incomplete.symbol,
                side_hint=incomplete.side or parsed.side,
                kind="two_step_merge",
            )
        return LinkDecision(parsed, kind="new_signal")
    if reply is not None:
        return LinkDecision(
            parsed,
            signal_id=reply.signal_id,
            symbol_hint=reply.symbol,
            side_hint=reply.side or parsed.side,
            kind="reply_linked",
        )
    window = [row for row in open_signals if now - row.parsed_at <= timedelta(hours=MANAGEMENT_HOURS)]
    matched = [
        row
        for row in window
        if (not wanted or row.symbol.upper() == wanted) and (not parsed.side or row.side == parsed.side)
    ]
    unique = {row.signal_id: row for row in matched}
    if len(unique) == 1:
        row = next(iter(unique.values()))
        return LinkDecision(
            parsed,
            signal_id=row.signal_id,
            symbol_hint=row.symbol,
            side_hint=row.side,
            kind="linked_open",
        )
    if len(unique) > 1 and not wanted:
        return LinkDecision(parsed, skip=True, reason="ambiguous_target", kind="ambiguous_target")
    if len(window) == 1 and not wanted:
        row = window[0]
        return LinkDecision(
            parsed,
            signal_id=row.signal_id,
            symbol_hint=row.symbol,
            side_hint=row.side,
            kind="linked_open",
        )
    if len(unique) > 1:
        return LinkDecision(parsed, skip=True, reason="ambiguous_symbol", symbol_hint=wanted, kind="ambiguous_symbol")
    return LinkDecision(parsed, skip=False, kind="unlinked")


def _two_stage_match(
    parsed: ParsedSignal,
    open_signals: list[OpenSignal],
    wanted: str,
    now: datetime,
) -> OpenSignal | None:
    if parsed.action != "NEW_ORDER":
        return None
    if parsed.stop is None and not parsed.take_profits:
        return None
    found: OpenSignal | None = None
    for row in open_signals:
        if not row.incomplete:
            continue
        if now - row.parsed_at > timedelta(seconds=TWO_STAGE_SECONDS):
            continue
        if parsed.side and row.side and row.side != parsed.side:
            continue
        if wanted and row.symbol.upper() != wanted:
            continue
        if found is None or row.parsed_at > found.parsed_at:
            found = row
    return found


def open_signal_from_row(row: dict[str, Any], text: str = "") -> OpenSignal:
    import json

    payload = {}
    try:
        payload = json.loads(row.get("raw_json") or "{}")
    except json.JSONDecodeError:
        payload = {}
    stop = payload.get("stop")
    takes = payload.get("take_profits") or []
    return OpenSignal(
        signal_id=str(row["signal_id"]),
        symbol=str(row.get("symbol") or payload.get("symbol") or ""),
        side=str(row.get("side") or payload.get("side") or ""),
        telegram_msg_id=int(row["telegram_msg_id"]),
        parsed_at=parse_utc(str(row.get("parsed_at") or "")),
        stop_loss={"kind": "price", "value": stop} if isinstance(stop, (int, float)) else stop,
        take_profits=[{"price": {"kind": "price", "value": item}} if isinstance(item, (int, float)) else item for item in takes],
        text=text or str(row.get("text") or ""),
    )


def context_text(reply: OpenSignal | None, open_signals: list[OpenSignal]) -> str:
    if reply is not None and reply.text:
        return reply.text
    if open_signals:
        latest = max(open_signals, key=lambda row: row.parsed_at)
        return latest.text
    return ""


def _price_value(item: Any) -> float | None:
    if isinstance(item, dict):
        if "value" in item:
            try:
                return float(item["value"])
            except (TypeError, ValueError):
                return None
        nested = item.get("price")
        if isinstance(nested, dict) and "value" in nested:
            try:
                return float(nested["value"])
            except (TypeError, ValueError):
                return None
        if "level" in item and isinstance(item["level"], dict):
            try:
                return float(item["level"].get("value"))
            except (TypeError, ValueError):
                return None
    if isinstance(item, (int, float)):
        return float(item)
    return None


def _same_price(left: float | None, right: float | None) -> bool:
    if left is None and right is None:
        return True
    if left is None or right is None:
        return False
    return abs(float(left) - float(right)) < 1e-8
