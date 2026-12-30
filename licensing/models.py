"""Стабильный контракт статуса лицензии для UI, API и будущих провайдеров."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

LicenseMode = Literal["offline", "online"]
LicenseState = Literal["missing", "active", "invalid", "wrong_machine", "expired"]


@dataclass(frozen=True)
class LicensePayload:
    """Полезная нагрузка подписанной лицензии."""

    v: int
    product: str
    license_id: str
    issued_to: str
    issued_at: str
    expires_at: str | None
    machine_id: str
    seats: int
    watermark: str
    features: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["features"] = list(self.features)
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> LicensePayload:
        features = raw.get("features") or []
        expires = raw.get("expires_at")
        return cls(
            v=int(raw.get("v") or 0),
            product=str(raw.get("product") or ""),
            license_id=str(raw.get("license_id") or ""),
            issued_to=str(raw.get("issued_to") or ""),
            issued_at=str(raw.get("issued_at") or ""),
            expires_at=None if expires in (None, "", "null") else str(expires),
            machine_id=str(raw.get("machine_id") or ""),
            seats=int(raw.get("seats") or 1),
            watermark=str(raw.get("watermark") or ""),
            features=tuple(str(item) for item in features),
        )


@dataclass(frozen=True)
class LicenseStatus:
    """Публичный статус для UI и middleware. Поля не зависят от способа активации."""

    mode: LicenseMode
    state: LicenseState
    machine_id: str
    issued_to: str = ""
    license_id: str = ""
    expires_at: str | None = None
    features: tuple[str, ...] = field(default_factory=tuple)
    watermark: str = ""
    detail: str = ""

    @property
    def active(self) -> bool:
        return self.state == "active"

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "state": self.state,
            "machine_id": self.machine_id,
            "issued_to": self.issued_to,
            "license_id": self.license_id,
            "expires_at": self.expires_at,
            "features": list(self.features),
            "watermark": self.watermark,
            "detail": self.detail,
            "active": self.active,
        }
