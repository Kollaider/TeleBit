"""Создаёт пару Ed25519 для выпуска офлайн-лицензий TeleBit."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from licensing.crypto import generate_keypair
from licensing.paths import KEYS_DIR, PRIVATE_KEY_PATH, PUBLIC_KEY_PATH


def main() -> int:
    parser = argparse.ArgumentParser(description="Генерация ключей подписи лицензий TeleBit")
    parser.add_argument("--force", action="store_true", help="Перезаписать существующие ключи")
    args = parser.parse_args()

    KEYS_DIR.mkdir(parents=True, exist_ok=True)
    if (PRIVATE_KEY_PATH.exists() or PUBLIC_KEY_PATH.exists()) and not args.force:
        print("Ключи уже существуют. Для перезаписи укажите --force.")
        print(f"  public:  {PUBLIC_KEY_PATH}")
        print(f"  private: {PRIVATE_KEY_PATH}")
        return 1

    private_pem, public_pem = generate_keypair()
    PRIVATE_KEY_PATH.write_bytes(private_pem)
    PUBLIC_KEY_PATH.write_bytes(public_pem)
    print("Ключи записаны.")
    print(f"  public:  {PUBLIC_KEY_PATH}")
    print(f"  private: {PRIVATE_KEY_PATH}")
    print("Закрытый ключ не копируйте в поставку и не коммитьте.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
