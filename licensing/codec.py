"""Разбор и сборка файла лицензии: JSON или base64."""

from __future__ import annotations

import base64
import json
from typing import Any


def encode_license_document(document: dict[str, Any]) -> str:
    raw = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    return raw


def decode_license_text(text: str) -> dict[str, Any]:
    blob = (text or "").strip()
    if not blob:
        raise ValueError("Пустая лицензия")
    if blob.startswith("{"):
        data = json.loads(blob)
    else:
        padded = blob + ("=" * ((4 - len(blob) % 4) % 4))
        decoded = base64.b64decode(padded.encode("ascii"), validate=False)
        data = json.loads(decoded.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Лицензия должна быть JSON-объектом")
    return data
