"""Локальное шифрование секретов Fernet. Ключ лежит в data/secret.key."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from app.config import SECRET_KEY_PATH, ensure_data_dirs

_PREFIX = "enc:"


def _fernet() -> Fernet:
    """Читает или создаёт ключ шифрования на диске."""
    ensure_data_dirs()
    if not SECRET_KEY_PATH.is_file():
        SECRET_KEY_PATH.write_bytes(Fernet.generate_key())
    return Fernet(SECRET_KEY_PATH.read_bytes().strip())


def encrypt_secret(value: str) -> str:
    """Шифрует строку. Пустое значение не трогаем."""
    text = (value or "").strip()
    if not text:
        return ""
    if text.startswith(_PREFIX):
        return text
    token = _fernet().encrypt(text.encode("utf-8")).decode("ascii")
    return _PREFIX + token


def decrypt_secret(value: str) -> str:
    """Расшифровывает строку. Старые незашифрованные значения возвращает как есть."""
    text = value or ""
    if not text:
        return ""
    if not text.startswith(_PREFIX):
        return text
    try:
        return _fernet().decrypt(text[len(_PREFIX) :].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def mask_secret(value: str) -> str:
    """Маска для UI: ключ не отдаём целиком."""
    text = (value or "").strip()
    if not text:
        return ""
    if len(text) <= 8:
        return "••••••••"
    return text[:4] + "••••" + text[-4:]
