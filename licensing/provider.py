"""Интерфейс провайдера лицензии. Сейчас offline, позже можно добавить online."""

from __future__ import annotations

from typing import Protocol

from licensing.models import LicenseStatus


class LicenseProvider(Protocol):
    mode: str

    def status(self) -> LicenseStatus:
        """Текущее состояние лицензии на этой машине."""

    def activate(self, raw: str) -> LicenseStatus:
        """Принимает ключ или файл лицензии и возвращает новый статус."""
