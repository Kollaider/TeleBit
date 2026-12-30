"""Локальное хранение активированной лицензии."""

from __future__ import annotations

from licensing.paths import DATA_DIR, LICENSE_PATH


def read_license_text() -> str:
    if not LICENSE_PATH.is_file():
        return ""
    return LICENSE_PATH.read_text(encoding="utf-8")


def write_license_text(text: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LICENSE_PATH.write_text(text.strip() + "\n", encoding="utf-8")


def license_exists() -> bool:
    return LICENSE_PATH.is_file() and bool(read_license_text().strip())
