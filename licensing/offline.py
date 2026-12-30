"""Офлайн-провайдер: подписанный файл, привязанный к отпечатку ПК."""

from __future__ import annotations

import base64
from datetime import date, datetime
from pathlib import Path

from licensing.canonical import canonical_bytes
from licensing.codec import decode_license_text, encode_license_document
from licensing.crypto import load_public_key, verify_bytes
from licensing.fingerprint import machine_id
from licensing.models import LicensePayload, LicenseStatus
from licensing.paths import LICENSE_VERSION, PRODUCT_ID, PUBLIC_KEY_PATH
from licensing.store import license_exists, read_license_text, write_license_text


def _parse_day(value: str | None) -> date | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


class OfflineSignedLicenseProvider:
    """Проверяет Ed25519-подпись и совпадение machine_id."""

    mode = "offline"

    def __init__(
        self,
        public_key_path: Path | None = None,
        machine: str | None = None,
        today: date | None = None,
    ) -> None:
        self._public_key_path = public_key_path or PUBLIC_KEY_PATH
        self._machine = machine
        self._today = today

    def current_machine_id(self) -> str:
        return self._machine or machine_id()

    def status(self) -> LicenseStatus:
        machine = self.current_machine_id()
        if not license_exists():
            return LicenseStatus(
                mode="offline",
                state="missing",
                machine_id=machine,
                detail="Лицензия не активирована",
            )
        return self.evaluate(read_license_text(), persist=False)

    def activate(self, raw: str) -> LicenseStatus:
        status = self.evaluate(raw, persist=False)
        if status.active:
            document = decode_license_text(raw)
            write_license_text(encode_license_document(document))
            return self.status()
        return status

    def evaluate(self, raw: str, persist: bool = False) -> LicenseStatus:
        machine = self.current_machine_id()
        try:
            document = decode_license_text(raw)
            payload_raw = document.get("payload")
            signature_b64 = str(document.get("signature") or "")
            if not isinstance(payload_raw, dict) or not signature_b64:
                raise ValueError("В лицензии нет payload или signature")
            payload = LicensePayload.from_dict(payload_raw)
            signature = base64.b64decode(signature_b64.encode("ascii"))
            public_key = load_public_key(self._public_key_path)
            signed = canonical_bytes(payload.to_dict())
            if not verify_bytes(public_key, signed, signature):
                return self._fail(machine, "invalid", "Подпись лицензии недействительна")
        except Exception:
            return self._fail(machine, "invalid", "Файл лицензии повреждён или имеет неверный формат")

        if payload.v != LICENSE_VERSION:
            return self._fail(machine, "invalid", "Версия лицензии не поддерживается")
        if payload.product != PRODUCT_ID:
            return self._fail(machine, "invalid", "Лицензия выпущена для другого продукта")
        if not payload.license_id or not payload.machine_id:
            return self._fail(machine, "invalid", "В лицензии нет обязательных полей")

        expires = _parse_day(payload.expires_at)
        today = self._today or datetime.now().date()
        if payload.expires_at and expires is None:
            return self._fail(machine, "invalid", "Некорректная дата окончания лицензии")
        if expires is not None and today > expires:
            return LicenseStatus(
                mode="offline",
                state="expired",
                machine_id=machine,
                issued_to=payload.issued_to,
                license_id=payload.license_id,
                expires_at=payload.expires_at,
                features=payload.features,
                watermark=payload.watermark,
                detail="Срок лицензии истёк",
            )
        if payload.machine_id != machine:
            return LicenseStatus(
                mode="offline",
                state="wrong_machine",
                machine_id=machine,
                issued_to=payload.issued_to,
                license_id=payload.license_id,
                expires_at=payload.expires_at,
                features=payload.features,
                watermark=payload.watermark,
                detail="Лицензия выпущена для другого компьютера",
            )

        status = LicenseStatus(
            mode="offline",
            state="active",
            machine_id=machine,
            issued_to=payload.issued_to,
            license_id=payload.license_id,
            expires_at=payload.expires_at,
            features=payload.features,
            watermark=payload.watermark or f"{payload.license_id}/{payload.issued_to}",
            detail="Лицензия активна",
        )
        if persist:
            write_license_text(raw)
        return status

    def _fail(self, machine: str, state: str, detail: str) -> LicenseStatus:
        return LicenseStatus(
            mode="offline",
            state=state,  # type: ignore[arg-type]
            machine_id=machine,
            detail=detail,
        )
