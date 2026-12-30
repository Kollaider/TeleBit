"""Пути пакета лицензирования. Не зависят от app.config."""

from __future__ import annotations

from pathlib import Path

from runtime_paths import app_root, bundle_root

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = app_root()
KEYS_DIR = PACKAGE_ROOT / "keys"
PUBLIC_KEY_PATH = KEYS_DIR / "public.pem"
PRIVATE_KEY_PATH = KEYS_DIR / "private.pem"
DATA_DIR = PROJECT_ROOT / "data"
LICENSE_PATH = DATA_DIR / "license.dat"
ISSUER_DIR = PACKAGE_ROOT / "issuer"
JOURNAL_PATH = ISSUER_DIR / "journal.jsonl"
PRODUCT_ID = "telebit"
LICENSE_VERSION = 1
DEFAULT_FEATURES = ("live", "backtest")


def public_key_path() -> Path:
    """Ищет публичный ключ рядом с exe, в бандле или в исходниках."""
    candidates = (
        app_root() / "licensing" / "keys" / "public.pem",
        bundle_root() / "licensing" / "keys" / "public.pem",
        PUBLIC_KEY_PATH,
    )
    for path in candidates:
        if path.is_file():
            return path
    return PUBLIC_KEY_PATH
