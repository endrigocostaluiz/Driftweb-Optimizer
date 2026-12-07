"""Safe HKCU Startup Apps manager using Windows native StartupApproved flags."""

from __future__ import annotations

from typing import Any
import winreg

RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APPROVED_SUBKEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
)
_STATE_ENABLED = b"\x02" + b"\x00" * 11
_STATE_DISABLED = b"\x03" + b"\x00" * 11


def is_startup_approved_enabled(raw_bytes: bytes | None) -> bool:
    """Decode Windows StartupApproved binary value (even first byte = enabled, odd = disabled)."""
    if not raw_bytes:
        return True
    return (raw_bytes[0] % 2) == 0


def _read_approved_map() -> dict[str, bool]:
    states: dict[str, bool] = {}
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_SUBKEY, 0, winreg.KEY_READ
        ) as handle:
            _, num_values, _ = winreg.QueryInfoKey(handle)
            for idx in range(num_values):
                try:
                    val_name, val_data, _ = winreg.EnumValue(handle, idx)
                    raw = bytes(val_data) if isinstance(val_data, (bytes, bytearray)) else None
                    states[val_name.lower()] = is_startup_approved_enabled(raw)
                except OSError:
                    continue
    except OSError:
        pass
    return states


def list_startup_apps() -> list[dict[str, Any]]:
    """Return HKCU Run startup entries with their current Windows enabled/disabled state."""
    approved = _read_approved_map()
    items: list[dict[str, Any]] = []
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_READ
        ) as handle:
            _, num_values, _ = winreg.QueryInfoKey(handle)
            for idx in range(num_values):
                try:
                    val_name, val_data, _ = winreg.EnumValue(handle, idx)
                except OSError:
                    continue
                if not val_name:
                    continue
                cmd = str(val_data or "").strip()
                items.append(
                    {
                        "name": val_name,
                        "command": cmd,
                        "enabled": approved.get(val_name.lower(), True),
                        "source": r"HKCU\Run",
                    }
                )
    except OSError:
        return []

    items.sort(key=lambda item: item["name"].lower())
    return items


def set_startup_app_enabled(name: str, enabled: bool) -> bool:
    """Toggle HKCU startup entry reversibly via Windows StartupApproved\\Run binary state."""
    target = (name or "").strip()
    if not target:
        raise KeyError("Nome de aplicativo inválido.")

    matched_name: str | None = None
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_READ
        ) as run_key:
            _, num_values, _ = winreg.QueryInfoKey(run_key)
            for idx in range(num_values):
                try:
                    val_name, _, _ = winreg.EnumValue(run_key, idx)
                except OSError:
                    continue
                if val_name == target or val_name.lower() == target.lower():
                    matched_name = val_name
                    break
    except OSError as exc:
        raise KeyError(f"Chave de inicialização inacessível: {exc}") from exc

    if matched_name is None:
        raise KeyError(f"Entrada de inicialização não encontrada: {target}")

    payload = _STATE_ENABLED if enabled else _STATE_DISABLED
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER,
        STARTUP_APPROVED_SUBKEY,
        0,
        winreg.KEY_SET_VALUE,
    ) as app_key:
        winreg.SetValueEx(app_key, matched_name, 0, winreg.REG_BINARY, payload)

    return bool(enabled)
