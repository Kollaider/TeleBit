"""Отпечаток компьютера для офлайн-привязки лицензии."""

from __future__ import annotations

import hashlib
import os
import subprocess
from functools import lru_cache


def _windows_machine_guid() -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "MachineGuid")
            return str(value).strip()
    except OSError:
        return ""


def _windows_volume_serial() -> str:
    if os.name != "nt":
        return ""
    try:
        import ctypes

        serial = ctypes.c_uint(0)
        kernel32 = ctypes.windll.kernel32
        ok = kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p("C:\\"),
            None,
            0,
            ctypes.byref(serial),
            None,
            None,
            None,
            0,
        )
        if not ok:
            return ""
        return f"{serial.value:08X}"
    except (AttributeError, OSError, ValueError):
        return ""


def _windows_smbios_uuid() -> str:
    if os.name != "nt":
        return ""
    commands = (
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "(Get-CimInstance Win32_ComputerSystemProduct).UUID",
        ],
        ["wmic", "csproduct", "get", "uuid"],
    )
    for command in commands:
        try:
            output = subprocess.check_output(
                command,
                text=True,
                errors="ignore",
                timeout=8,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        for line in lines:
            if line.upper() == "UUID":
                continue
            cleaned = line.replace("{", "").replace("}", "").strip()
            if cleaned and cleaned.upper() not in {"FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF", "NONE"}:
                return cleaned.upper()
    return ""


def collect_fingerprint_parts() -> dict[str, str]:
    """Собирает сырые признаки машины. В лицензию и UI уходит только хеш."""
    if os.name == "nt":
        return {
            "machine_guid": _windows_machine_guid(),
            "volume_serial": _windows_volume_serial(),
            "smbios_uuid": _windows_smbios_uuid(),
        }
    node = os.uname().nodename if hasattr(os, "uname") else ""
    machine_id = ""
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            machine_id = open(path, encoding="utf-8").read().strip()
            if machine_id:
                break
        except OSError:
            continue
    return {"machine_id": machine_id, "node": node}


def hash_fingerprint(parts: dict[str, str]) -> str:
    """Стабильный SHA-256 по нормализованным признакам."""
    material = "|".join(f"{key}={parts.get(key, '').strip().upper()}" for key in sorted(parts))
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


@lru_cache(maxsize=1)
def machine_id() -> str:
    """Возвращает отпечаток текущего компьютера."""
    parts = collect_fingerprint_parts()
    if not any(value.strip() for value in parts.values()):
        fallback = os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "unknown"
        parts = {"fallback": fallback}
    return hash_fingerprint(parts)
