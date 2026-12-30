"""Корни приложения: исходники в разработке и каталог рядом с TeleBit.exe."""

from __future__ import annotations

import sys
from pathlib import Path


def is_packaged() -> bool:
    """True для сборки PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """Каталог поставки: здесь лежат ui/, data/ и пользовательские файлы."""
    if is_packaged():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundle_root() -> Path:
    """Каталог упакованных ресурсов. Для onedir обычно совпадает с app_root."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return app_root()
