"""Windows system inspection, metrics formatting, and UAC elevation helpers."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Callable
import winreg

from .models import ScanMetrics, SystemSnapshot

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def format_bytes(num_bytes: int) -> str:
    """Format byte count using PT-BR decimal separator."""
    value = float(max(0, num_bytes))
    units = ["B", "KB", "MB", "GB", "TB"]
    unit_idx = 0
    while value >= 1024.0 and unit_idx < len(units) - 1:
        value /= 1024.0
        unit_idx += 1
    if unit_idx == 0:
        return f"{int(value)} B"
    formatted = f"{value:.2f}" if unit_idx >= 3 else f"{value:.1f}"
    return f"{formatted.replace('.', ',')} {units[unit_idx]}"


def is_admin() -> bool:
    """Return True if current Windows process runs with Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def relaunch_as_admin(script_path: Path, extra_args: str = "") -> bool:
    """Prompt UAC elevation to relaunch the GUI entry point as Administrator."""
    try:
        exe = Path(sys.executable).resolve()
        suffix = f" {extra_args.strip()}" if extra_args.strip() else ""
        if getattr(sys, "frozen", False):
            target_exe = str(exe)
            params = extra_args.strip()
            work_dir = str(exe.parent)
        else:
            pythonw = exe.with_name("pythonw.exe")
            target_exe = str(pythonw if pythonw.exists() else exe)
            params = f'"{script_path}"{suffix}'
            work_dir = str(script_path.parent)
        rc = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            target_exe,
            params,
            work_dir,
            1,
        )
        return rc > 32
    except (AttributeError, OSError):
        return False


def get_ram_info() -> tuple[int, int, float]:
    """Return (used_bytes, total_bytes, percent_used)."""
    try:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            total = int(status.ullTotalPhys)
            avail = int(status.ullAvailPhys)
            used = max(0, total - avail)
            percent = (used / total * 100.0) if total > 0 else float(status.dwMemoryLoad)
            return used, total, round(percent, 1)
    except (AttributeError, OSError):
        pass
    return 0, 0, 0.0


def get_disk_info(drive: str = "C:\\") -> tuple[int, int, float]:
    """Return (used_bytes, total_bytes, percent_used) for the target drive."""
    try:
        target = drive if Path(drive).exists() else os.environ.get("SystemDrive", "C:") + "\\"
        usage = shutil.disk_usage(target)
        percent = (usage.used / usage.total * 100.0) if usage.total > 0 else 0.0
        return int(usage.used), int(usage.total), round(percent, 1)
    except OSError:
        return 0, 0, 0.0


def has_pending_reboot() -> bool:
    """Read-only check of Windows Update and CBS pending reboot registry flags."""
    checks = (
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
    )
    for subkey in checks:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_READ):
                return True
        except FileNotFoundError:
            continue
        except OSError:
            continue
    return False


class _ShQueryRbInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_int64),
        ("i64NumItems", ctypes.c_int64),
    ]


def query_recycle_bin() -> ScanMetrics:
    """Read-only measurement of Recycle Bin size and item count via SHQueryRecycleBinW."""
    try:
        info = _ShQueryRbInfo()
        info.cbSize = ctypes.sizeof(_ShQueryRbInfo)
        hr = ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        if hr == 0:
            return ScanMetrics(
                exists=True,
                total_bytes=max(0, int(info.i64Size)),
                file_count=max(0, int(info.i64NumItems)),
            )
    except (AttributeError, OSError):
        pass
    return ScanMetrics(exists=True)


def empty_recycle_bin() -> tuple[bool, int]:
    """Empty the Windows Recycle Bin silently using SHEmptyRecycleBinW."""
    # SHERB_NOCONFIRMATION (0x1) | SHERB_NOPROGRESSUI (0x2) | SHERB_NOSOUND (0x4)
    flags = 0x0007
    try:
        hr = int(ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags))
        # S_OK (0) or E_UNEXPECTED (-2147418113 / 0x8000FFFF when already empty on some builds)
        ok = hr == 0 or (hr & 0xFFFFFFFF) == 0x8000FFFF
        return ok, hr
    except (AttributeError, OSError):
        return False, -1


def is_reparse_point(path: Path) -> bool:
    """Detect symlinks or Windows junctions so we never traverse outside target folders."""
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return True


def is_protected_runtime_path(path: Path) -> bool:
    """Protect active PyInstaller _MEIPASS runtime directory and active updater scripts."""
    name_lower = path.name.lower()
    if name_lower.startswith("driftweb-update-") and name_lower.endswith(".ps1"):
        return True

    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return False
    try:
        target_norm = os.path.normcase(os.path.abspath(str(path)))
        mei_norm = os.path.normcase(os.path.abspath(str(meipass)))
    except OSError:
        return False
    return target_norm == mei_norm or target_norm.startswith(mei_norm + os.sep)


def scan_directories(
    paths: list[Path],
    cancel_event: threading.Event | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> ScanMetrics:
    """Safely measure files inside target directories without following reparse points."""
    metrics = ScanMetrics()
    stack: list[Path] = []
    last_emit = time.monotonic()

    for base in paths:
        if base.exists() and base.is_dir() and not is_reparse_point(base):
            metrics.exists = True
            stack.append(base)

    while stack:
        if cancel_event and cancel_event.is_set():
            break
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if cancel_event and cancel_event.is_set():
                        break
                    entry_path = Path(entry.path)
                    try:
                        if (
                            entry.is_symlink()
                            or is_reparse_point(entry_path)
                            or is_protected_runtime_path(entry_path)
                        ):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry_path)
                        elif entry.is_file(follow_symlinks=False):
                            stat = entry.stat(follow_symlinks=False)
                            metrics.total_bytes += int(stat.st_size)
                            metrics.file_count += 1
                            if on_progress is not None:
                                now = time.monotonic()
                                if now - last_emit >= 0.28:
                                    last_emit = now
                                    on_progress(metrics.file_count, metrics.total_bytes)
                    except OSError:
                        metrics.inaccessible_count += 1
        except OSError:
            metrics.inaccessible_count += 1

    return metrics


def calculate_health_score(
    reclaimable_bytes: int,
    disk_percent: float,
    ram_percent: float,
    pending_reboot: bool,
) -> tuple[int, str, str]:
    """Compute 0-100 health score, PT-BR status label, and semantic color."""
    score = 100

    reclaimable_mb = reclaimable_bytes / (1024 * 1024)
    if reclaimable_mb > 4096:
        score -= 28
    elif reclaimable_mb > 1536:
        score -= 20
    elif reclaimable_mb > 512:
        score -= 12
    elif reclaimable_mb > 100:
        score -= 6

    if disk_percent >= 92:
        score -= 25
    elif disk_percent >= 82:
        score -= 15
    elif disk_percent >= 70:
        score -= 7

    if ram_percent >= 90:
        score -= 15
    elif ram_percent >= 80:
        score -= 8

    if pending_reboot:
        score -= 10

    score = max(15, min(100, int(round(score))))
    if score >= 85:
        return score, "Ótimo", "#10B981"
    if score >= 65:
        return score, "Bom", "#38BDF8"
    if score >= 45:
        return score, "Atenção", "#F59E0B"
    return score, "Crítico", "#EF4444"


def explain_health_score(
    reclaimable_bytes: int,
    disk_percent: float,
    ram_percent: float,
    pending_reboot: bool,
) -> list[str]:
    """Return human-readable PT-BR factor breakdown matching calculate_health_score."""
    factors: list[str] = []
    reclaimable_mb = reclaimable_bytes / (1024 * 1024)
    if reclaimable_mb > 4096:
        factors.append(f"Temporários ({format_bytes(reclaimable_bytes)}): -28")
    elif reclaimable_mb > 1536:
        factors.append(f"Temporários ({format_bytes(reclaimable_bytes)}): -20")
    elif reclaimable_mb > 512:
        factors.append(f"Temporários ({format_bytes(reclaimable_bytes)}): -12")
    elif reclaimable_mb > 100:
        factors.append(f"Temporários ({format_bytes(reclaimable_bytes)}): -6")

    if disk_percent >= 92:
        factors.append(f"Disco C: ({disk_percent:.0f}%): -25")
    elif disk_percent >= 82:
        factors.append(f"Disco C: ({disk_percent:.0f}%): -15")
    elif disk_percent >= 70:
        factors.append(f"Disco C: ({disk_percent:.0f}%): -7")

    if ram_percent >= 90:
        factors.append(f"RAM ({ram_percent:.0f}%): -15")
    elif ram_percent >= 80:
        factors.append(f"RAM ({ram_percent:.0f}%): -8")

    if pending_reboot:
        factors.append("Reinício pendente: -10")
    return factors


class SystemInspector:
    """Collects live telemetry and builds a SystemSnapshot."""

    @staticmethod
    def build_snapshot(
        reclaimable_bytes: int = 0,
        reclaimable_files: int = 0,
        in_use_bytes: int = 0,
        in_use_files: int = 0,
    ) -> SystemSnapshot:
        admin = is_admin()
        disk_used, disk_total, disk_pct = get_disk_info()
        ram_used, ram_total, ram_pct = get_ram_info()
        reboot = has_pending_reboot()
        score, label, color = calculate_health_score(
            reclaimable_bytes=reclaimable_bytes,
            disk_percent=disk_pct,
            ram_percent=ram_pct,
            pending_reboot=reboot,
        )
        factors = explain_health_score(
            reclaimable_bytes=reclaimable_bytes,
            disk_percent=disk_pct,
            ram_percent=ram_pct,
            pending_reboot=reboot,
        )
        return SystemSnapshot(
            is_admin=admin,
            disk_used=disk_used,
            disk_total=disk_total,
            disk_percent=disk_pct,
            ram_used=ram_used,
            ram_total=ram_total,
            ram_percent=ram_pct,
            pending_reboot=reboot,
            health_score=score,
            health_label=label,
            health_color=color,
            total_reclaimable_bytes=reclaimable_bytes,
            total_reclaimable_files=reclaimable_files,
            in_use_bytes=in_use_bytes,
            in_use_files=in_use_files,
            health_factors=factors,
            scanned_at=datetime.now().strftime("%d/%m/%Y %H:%M"),
        )
