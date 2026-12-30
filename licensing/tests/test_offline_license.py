"""Проверка офлайн-лицензии: подпись, машина, срок."""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from licensing.canonical import canonical_bytes
from licensing.codec import encode_license_document
from licensing.crypto import generate_keypair, load_private_key, sign_bytes
from licensing.fingerprint import hash_fingerprint
from licensing.issuer.issue import issue_license
from licensing.models import LicensePayload
from licensing.offline import OfflineSignedLicenseProvider
from licensing.paths import DEFAULT_FEATURES, LICENSE_VERSION, PRODUCT_ID

MACHINE = "sha256:aaa"
OTHER_MACHINE = "sha256:bbb"


class OfflineLicenseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self._tmpdir.name)
        private_pem, public_pem = generate_keypair()
        self.private_path = self.root / "private.pem"
        self.public_path = self.root / "public.pem"
        self.private_path.write_bytes(private_pem)
        self.public_path.write_bytes(public_pem)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _provider(self, machine: str = MACHINE, today: date | None = None) -> OfflineSignedLicenseProvider:
        return OfflineSignedLicenseProvider(
            public_key_path=self.public_path,
            machine=machine,
            today=today,
        )

    def _issue(self, machine: str = MACHINE, expires_at: str | None = None) -> str:
        document = issue_license(
            issued_to="owner-main",
            machine=machine,
            license_id="TB-2026-0001",
            expires_at=expires_at,
            features=DEFAULT_FEATURES,
            private_key_path=self.private_path,
        )
        return encode_license_document(document)

    def test_valid_license_is_active(self) -> None:
        raw = self._issue()
        status = self._provider().evaluate(raw)
        self.assertEqual(status.state, "active")
        self.assertEqual(status.license_id, "TB-2026-0001")
        self.assertEqual(status.issued_to, "owner-main")
        self.assertTrue(status.active)

    def test_wrong_machine_is_rejected(self) -> None:
        raw = self._issue(machine=MACHINE)
        status = self._provider(machine=OTHER_MACHINE).evaluate(raw)
        self.assertEqual(status.state, "wrong_machine")
        self.assertFalse(status.active)

    def test_tampered_signature_is_invalid(self) -> None:
        raw = self._issue()
        document = json.loads(raw)
        document["payload"]["issued_to"] = "attacker"
        tampered = encode_license_document(document)
        status = self._provider().evaluate(tampered)
        self.assertEqual(status.state, "invalid")

    def test_expired_license(self) -> None:
        raw = self._issue(expires_at="2020-01-01")
        status = self._provider(today=date(2026, 12, 30)).evaluate(raw)
        self.assertEqual(status.state, "expired")

    def test_broken_format_is_invalid(self) -> None:
        status = self._provider().evaluate("not-a-license")
        self.assertEqual(status.state, "invalid")

    def test_fingerprint_hash_is_stable(self) -> None:
        parts = {"machine_guid": "Abc", "volume_serial": "11", "smbios_uuid": "Uuid"}
        first = hash_fingerprint(parts)
        second = hash_fingerprint({"smbios_uuid": "uuid", "volume_serial": "11", "machine_guid": "abc"})
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("sha256:"))

    def test_manual_signature_roundtrip(self) -> None:
        payload = LicensePayload(
            v=LICENSE_VERSION,
            product=PRODUCT_ID,
            license_id="TB-TEST",
            issued_to="qa",
            issued_at="2026-12-30",
            expires_at=None,
            machine_id=MACHINE,
            seats=1,
            watermark="TB-TEST/qa",
            features=DEFAULT_FEATURES,
        )
        signature = sign_bytes(
            load_private_key(self.private_path),
            canonical_bytes(payload.to_dict()),
        )
        document = {
            "payload": payload.to_dict(),
            "signature": base64.b64encode(signature).decode("ascii"),
        }
        status = self._provider().evaluate(encode_license_document(document))
        self.assertEqual(status.state, "active")


if __name__ == "__main__":
    unittest.main()
