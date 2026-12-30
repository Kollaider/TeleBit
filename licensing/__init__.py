"""Офлайн-лицензирование TeleBit. Ядро приложения подключает только gate и API."""

from licensing.gate import license_gate

__all__ = ["license_gate"]
