"""Выпуск подписанной офлайн-лицензии под отпечаток компьютера."""

from __future__ import annotations

import argparse
import base64
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from licensing.canonical import canonical_bytes
from licensing.codec import encode_license_document
from licensing.crypto import load_private_key, sign_bytes
from licensing.fingerprint import machine_id
from licensing.models import LicensePayload
from licensing.paths import (
    DEFAULT_FEATURES,
    JOURNAL_PATH,
    LICENSE_VERSION,
    PRIVATE_KEY_PATH,
    PRODUCT_ID,
    PROJECT_ROOT,
)


def _append_journal(entry: dict) -> None:
    JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with JOURNAL_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def issue_license(
    *,
    issued_to: str,
    machine: str,
    license_id: str,
    expires_at: str | None,
    features: tuple[str, ...],
    private_key_path: Path,
) -> dict:
    payload = LicensePayload(
        v=LICENSE_VERSION,
        product=PRODUCT_ID,
        license_id=license_id,
        issued_to=issued_to,
        issued_at=date.today().isoformat(),
        expires_at=expires_at,
        machine_id=machine,
        seats=1,
        watermark=f"{license_id}/{issued_to}",
        features=features,
    )
    private_key = load_private_key(private_key_path)
    signature = sign_bytes(private_key, canonical_bytes(payload.to_dict()))
    return {
        "payload": payload.to_dict(),
        "signature": base64.b64encode(signature).decode("ascii"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Выпуск офлайн-лицензии TeleBit")
    parser.add_argument("--to", required=True, dest="issued_to", help="Кому выдана лицензия")
    parser.add_argument("--machine", default="", help="Отпечаток ПК. Пусто = текущий компьютер")
    parser.add_argument("--id", required=True, dest="license_id", help="Идентификатор лицензии")
    parser.add_argument("--expires", default="", help="Дата окончания YYYY-MM-DD, пусто = бессрочно")
    parser.add_argument(
        "--out",
        default="",
        help="Куда записать файл. По умолчанию <корень проекта>/<license_id>.dat",
    )
    parser.add_argument(
        "--features",
        default=",".join(DEFAULT_FEATURES),
        help="Список функций через запятую",
    )
    args = parser.parse_args()

    if not PRIVATE_KEY_PATH.is_file():
        print("Не найден закрытый ключ. Сначала: uv run python licensing/issuer/generate_keys.py")
        return 1

    machine = args.machine.strip() or machine_id()
    expires = args.expires.strip() or None
    features = tuple(item.strip() for item in args.features.split(",") if item.strip())
    document = issue_license(
        issued_to=args.issued_to.strip(),
        machine=machine,
        license_id=args.license_id.strip(),
        expires_at=expires,
        features=features or DEFAULT_FEATURES,
        private_key_path=PRIVATE_KEY_PATH,
    )
    license_id = args.license_id.strip()
    default_name = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in license_id) or "license"
    out_path = Path(args.out).expanduser() if args.out.strip() else PROJECT_ROOT / f"{default_name}.dat"
    if not out_path.is_absolute():
        out_path = (PROJECT_ROOT / out_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(encode_license_document(document), encoding="utf-8")
    _append_journal(
        {
            "ts": datetime.now(timezone.utc).isoformat(),
            "license_id": args.license_id.strip(),
            "issued_to": args.issued_to.strip(),
            "machine_id": machine,
            "expires_at": expires,
            "path": str(out_path),
            "status": "issued",
        }
    )
    print(f"Лицензия записана: {out_path}")
    print(f"  license_id: {args.license_id.strip()}")
    print(f"  issued_to:  {args.issued_to.strip()}")
    print(f"  machine_id: {machine}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
