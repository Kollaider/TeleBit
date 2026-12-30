"""Шлюз лицензии: единая точка для lifespan, middleware и будущих провайдеров."""

from __future__ import annotations

from licensing.models import LicenseStatus
from licensing.offline import OfflineSignedLicenseProvider
from licensing.provider import LicenseProvider


class LicenseGate:
    """Держит текущий провайдер и кэш статуса."""

    def __init__(self, provider: LicenseProvider | None = None) -> None:
        self._provider: LicenseProvider = provider or OfflineSignedLicenseProvider()
        self._status: LicenseStatus | None = None
        self._workers_started = False

    @property
    def provider(self) -> LicenseProvider:
        return self._provider

    def set_provider(self, provider: LicenseProvider) -> None:
        """Подмена провайдера: offline сейчас, online при продаже третьим лицам."""
        self._provider = provider
        self._status = None

    def refresh(self) -> LicenseStatus:
        self._status = self._provider.status()
        return self._status

    def status(self) -> LicenseStatus:
        if self._status is None:
            return self.refresh()
        return self._status

    def is_active(self) -> bool:
        return self.status().active

    def activate(self, raw: str) -> LicenseStatus:
        self._status = self._provider.activate(raw)
        return self._status

    def mark_workers_started(self) -> None:
        self._workers_started = True

    def mark_workers_stopped(self) -> None:
        self._workers_started = False

    @property
    def workers_started(self) -> bool:
        return self._workers_started


license_gate = LicenseGate()
