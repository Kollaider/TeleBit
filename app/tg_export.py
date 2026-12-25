"""Разбор JSON-экспорта Telegram Desktop и нормализация текста сообщений."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class HistoryMessage:
    """Одно текстовое сообщение канала после нормализации экспорта."""

    msg_id: int
    date_unixtime: int
    text: str
    reply_to_message_id: int | None = None


def normalize_tg_text(raw_text: Any) -> str:
    """Собирает единый текст из строки или массива фрагментов Telegram."""
    if raw_text is None:
        return ""
    if isinstance(raw_text, str):
        return raw_text
    if isinstance(raw_text, list):
        parts: list[str] = []
        for item in raw_text:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(raw_text)


def parse_export_meta(payload: dict[str, Any]) -> tuple[str, str]:
    """Возвращает (channel_id, title) из корня экспорта."""
    if not isinstance(payload, dict):
        raise ValueError("Корень экспорта должен быть объектом JSON")
    channel_id = str(payload.get("id") or "").strip()
    title = str(payload.get("name") or "").strip()
    if not channel_id:
        raise ValueError("В экспорте нет поля id канала")
    return channel_id, title or channel_id


def iter_export_messages(payload: dict[str, Any]) -> list[HistoryMessage]:
    """Берёт только type=message с непустым текстом, service пропускает."""
    if not isinstance(payload, dict):
        raise ValueError("Корень экспорта должен быть объектом JSON")
    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list):
        raise ValueError("В экспорте нет массива messages")
    result: list[HistoryMessage] = []
    for item in raw_messages:
        if not isinstance(item, dict):
            continue
        if str(item.get("type") or "") != "message":
            continue
        text = normalize_tg_text(item.get("text")).strip()
        if not text:
            continue
        try:
            msg_id = int(item.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if msg_id <= 0:
            continue
        try:
            ts = int(str(item.get("date_unixtime") or "0"))
        except (TypeError, ValueError):
            ts = 0
        reply_raw = item.get("reply_to_message_id")
        reply_id = None
        if reply_raw not in (None, ""):
            try:
                reply_id = int(reply_raw)
            except (TypeError, ValueError):
                reply_id = None
        result.append(
            HistoryMessage(
                msg_id=msg_id,
                date_unixtime=ts,
                text=text,
                reply_to_message_id=reply_id,
            )
        )
    return result
