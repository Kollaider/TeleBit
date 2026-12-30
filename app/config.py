"""Конфигурация приложения и пути к локальным данным."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from runtime_paths import app_root

# Корень поставки: исходники в разработке или каталог рядом с TeleBit.exe.
PROJECT_ROOT = app_root()
DATA_DIR = PROJECT_ROOT / "data"
SESSIONS_DIR = DATA_DIR / "sessions"
DB_PATH = DATA_DIR / "telebit.db"
KLINES_DB_PATH = DATA_DIR / "klines.db"
SECRET_KEY_PATH = DATA_DIR / "secret.key"
STATIC_DIR = PROJECT_ROOT / "static"
UI_DIR = PROJECT_ROOT / "ui"
FRONTEND_DIST_DIR = PROJECT_ROOT / "frontend" / "dist"
SESSION_STEM = "telebit"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_LLM_PROVIDER = "grok"
LLM_PROVIDERS = ("grok", "deepseek")
DEFAULT_GROK_MODEL = "grok-3-mini"
GROK_MODELS = ("grok-3-mini", "grok-2-latest", "grok-4.3")
XAI_BASE_URL = "https://api.x.ai/v1"
DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
DEEPSEEK_MODELS = ("deepseek-flash", "deepseek-v4-pro")
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
LLM_MODELS = GROK_MODELS + DEEPSEEK_MODELS

# Таймауты QR-входа как в TeleBridge.
AUTH_TIMEOUT_SECONDS = 25.0
QR_WAIT_SECONDS = 25.0

load_dotenv(PROJECT_ROOT / ".env")


def ensure_data_dirs() -> None:
    """Создаёт каталоги данных при первом запуске."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


def ui_dir() -> Path:
    """Собранный React UI, иначе legacy static для режима разработки API."""
    for candidate in (UI_DIR, FRONTEND_DIST_DIR, STATIC_DIR):
        if (candidate / "index.html").is_file():
            return candidate
    return STATIC_DIR


def env_telegram_api_id() -> str:
    return os.environ.get("TELEGRAM_API_ID", "").strip()


def env_telegram_api_hash() -> str:
    return os.environ.get("TELEGRAM_API_HASH", "").strip()


def env_xai_api_key() -> str:
    return os.environ.get("XAI_API_KEY", "").strip()


def env_deepseek_api_key() -> str:
    return os.environ.get("DEEPSEEK_API_KEY", "").strip()


def env_bybit_api_key() -> str:
    return os.environ.get("BYBIT_API_KEY", "").strip()


def env_bybit_api_secret() -> str:
    return os.environ.get("BYBIT_API_SECRET", "").strip()


def host() -> str:
    return os.environ.get("TELEBIT_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST


def port() -> int:
    raw = os.environ.get("TELEBIT_PORT", str(DEFAULT_PORT)).strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_PORT
    if 1 <= value <= 65535:
        return value
    return DEFAULT_PORT


def telegram_credentials_ready(api_id: str, api_hash: str) -> bool:
    return bool(str(api_id).strip().isdigit() and str(api_hash).strip())


def session_stem() -> Path:
    return SESSIONS_DIR / SESSION_STEM


def session_file() -> Path:
    return SESSIONS_DIR / f"{SESSION_STEM}.session"
