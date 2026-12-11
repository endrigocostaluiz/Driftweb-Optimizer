"""Reversible Windows adjustments: hibernation file size and system suggestions."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable
import winreg

from .models import ScanMetrics

CommandRunner = Callable[[list[str]], int]

_POWER_KEY = r"SYSTEM\CurrentControlSet\Control\Power"
_REDUCED_HIBERFILE = 1
_CURRENT = r"Software\Microsoft\Windows\CurrentVersion"
_CONTENT = rf"{_CURRENT}\ContentDeliveryManager"

# (HKCU subkey, value name); writing 0 turns each suggestion off.
SUGGESTION_VALUES: tuple[tuple[str, str], ...] = (
    (_CONTENT, "SystemPaneSuggestionsEnabled"),
    (_CONTENT, "SoftLandingEnabled"),
    (_CONTENT, "SilentInstalledAppsEnabled"),
    (_CONTENT, "SubscribedContent-310093Enabled"),
    (_CONTENT, "SubscribedContent-338388Enabled"),
    (_CONTENT, "SubscribedContent-338389Enabled"),
    (_CONTENT, "SubscribedContent-338393Enabled"),
    (_CONTENT, "SubscribedContent-353694Enabled"),
    (_CONTENT, "SubscribedContent-353696Enabled"),
    (rf"{_CURRENT}\Explorer\Advanced", "Start_IrisRecommendations"),
    (rf"{_CURRENT}\Explorer\Advanced", "ShowSyncProviderNotifications"),
    (rf"{_CURRENT}\AdvertisingInfo", "Enabled"),
    (rf"{_CURRENT}\UserProfileEngagement", "ScoobeSystemSettingEnabled"),
)


# ---------------------------------------------------------------- Hibernation
def _hiberfile_path() -> Path:
    return Path(os.environ.get("SystemDrive", "C:") + "\\") / "hiberfil.sys"


def read_hibernation() -> tuple[bool, bool, int]:
    """Return (enabled, already_reduced, file_size)."""
    values: dict[str, int] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _POWER_KEY) as key:
            for name in ("HibernateEnabled", "HiberFileType"):
                try:
                    values[name] = int(winreg.QueryValueEx(key, name)[0])
                except (OSError, ValueError):
                    continue
    except OSError:
        return False, False, 0
    try:
        size = _hiberfile_path().stat().st_size
    except OSError:
        size = 0
    enabled = values.get("HibernateEnabled") == 1 and size > 0
    return enabled, values.get("HiberFileType") == _REDUCED_HIBERFILE, size


def measure_hibernation() -> ScanMetrics:
    enabled, reduced, size = read_hibernation()
    if not enabled:
        return ScanMetrics()
    if reduced:
        return ScanMetrics(exists=True)
    # The reduced file is 20% of RAM against 40% for the full one, so about half is recovered.
    return ScanMetrics(exists=True, total_bytes=size // 2, file_count=1)


def reduce_hibernation(run: CommandRunner) -> bool:
    command = ["powercfg", "/h", "/type", "reduced"]
    if run(command) == 0:
        return True
    # A custom file size blocks the type change.
    run(["powercfg", "/h", "/size", "0"])
    return run(command) == 0


def restore_hibernation(run: CommandRunner) -> bool:
    return run(["powercfg", "/h", "/type", "full"]) == 0


# ---------------------------------------------------------------- Suggestions
def _backup_path() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "DriftwebOptimizer" / "suggestions_backup.json"


def _read_value(subkey: str, name: str) -> int | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            return int(winreg.QueryValueEx(key, name)[0])
    except (OSError, ValueError):
        return None


def _write_value(subkey: str, name: str, value: int | None) -> None:
    """Write a DWORD, or delete the value when it did not exist before."""
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
        if value is None:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)


def pending_suggestions() -> list[tuple[str, str]]:
    return [(subkey, name) for subkey, name in SUGGESTION_VALUES if _read_value(subkey, name) != 0]


def measure_suggestions() -> ScanMetrics:
    return ScanMetrics(exists=True, file_count=len(pending_suggestions()))


def disable_suggestions() -> int:
    """Turn every suggestion off, remembering the previous values. Returns how many changed."""
    pending = pending_suggestions()
    if not pending:
        return 0
    path = _backup_path()
    try:
        backup = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        backup = {}
    for subkey, name in pending:
        # Keep the oldest value so a second run never overwrites the original.
        backup.setdefault(f"{subkey}|{name}", _read_value(subkey, name))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(backup, indent=2), encoding="utf-8")
    for subkey, name in pending:
        _write_value(subkey, name, 0)
    return len(pending)


def restore_suggestions() -> bool:
    path = _backup_path()
    try:
        backup = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    for subkey, name in SUGGESTION_VALUES:
        entry = f"{subkey}|{name}"
        if entry in backup:
            _write_value(subkey, name, backup[entry])
    path.unlink(missing_ok=True)
    return True


# ---------------------------------------------------------------- Revert
def can_revert(task_id: str) -> bool:
    if task_id == "reduce_hibernation":
        enabled, reduced, _ = read_hibernation()
        return enabled and reduced
    if task_id == "windows_suggestions":
        return _backup_path().exists()
    return False


def revert(task_id: str, run: CommandRunner) -> bool:
    if task_id == "reduce_hibernation":
        return restore_hibernation(run)
    if task_id == "windows_suggestions":
        return restore_suggestions()
    return False
