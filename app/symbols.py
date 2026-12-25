"""Нормализация тикеров канала к символу Bybit USDT Perpetual."""

from __future__ import annotations

import re

STATUS_WORDS = frozenset({"NEW", "UPDATE", "UPDATED", "UPDATES"})

# Короткие имена, которые в криптоканалах пишут без USDT.
_QUOTE_TAILS = ("USDT", "USD", "USDC", "PERP")


def normalize_instrument_token(raw: str) -> str:
    token = (raw or "").strip().upper()
    if not token:
        return ""
    token = token.replace("\u00a0", " ")
    token = re.sub(r"\s+", "", token)
    return re.sub(r"[^A-Z0-9]", "", token)


def canonical_instrument(raw: str) -> str:
    """BTC, BTC/USDT, BTCUSDT.P → BTCUSDT."""
    token = normalize_instrument_token(raw)
    if not token or token in STATUS_WORDS:
        return ""
    for tail in _QUOTE_TAILS:
        if token.endswith(tail) and len(token) > len(tail):
            base = token[: -len(tail)]
            if base:
                return f"{base}USDT"
    # Чистое имя монеты без котировки.
    if token.isalnum() and 2 <= len(token) <= 15:
        return f"{token}USDT"
    return token
