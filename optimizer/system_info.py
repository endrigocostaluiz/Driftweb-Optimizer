"""Windows system inspection, metrics formatting, and UAC elevation helpers."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import csv
from datetime import datetime
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Mapping
import winreg

from .models import ScanMetrics, SystemSnapshot

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
_PYINSTALLER_ENV_KEYS = frozenset(
    {
        "_PYI_APPLICATION_HOME_DIR",
        "_PYI_ARCHIVE_FILE",
        "_PYI_PARENT_PROCESS_LEVEL",
        "_PYI_SPLASH_IPC",
        "_MEIPASS2",
    }
)


def strip_pyinstaller_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return an env dict without PyInstaller onefile state so child processes start clean."""
    source = os.environ if env is None else env
    return {
        k: v
        for k, v in source.items()
        if not k.startswith("_PYI_") and k not in _PYINSTALLER_ENV_KEYS
    }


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
    saved_pyi: dict[str, str] = {}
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
        for key in list(os.environ.keys()):
            if key.startswith("_PYI_") or key in _PYINSTALLER_ENV_KEYS:
                saved_pyi[key] = os.environ.pop(key)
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
    finally:
        for key, value in saved_pyi.items():
            os.environ[key] = value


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
        try:
            if base.exists() and base.is_dir() and not is_reparse_point(base):
                metrics.exists = True
                stack.append(base)
        except OSError:
            metrics.inaccessible_count += 1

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


_POWER_PLAN_GUIDS: dict[str, str] = {
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "high_performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
    "ultimate": "e9a42b02-d5df-448d-aa00-03f14749eb61",
}
_POWER_PLAN_LABELS: dict[str, str] = {
    "balanced": "Equilibrado",
    "high_performance": "Alto Desempenho",
    "ultimate": "Desempenho Máximo",
    "custom": "Personalizado",
}
_GUID_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)


def _decode_console_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    oem_cp = "cp850"
    try:
        cp_num = int(ctypes.windll.kernel32.GetOEMCP())
        if cp_num > 0:
            oem_cp = f"cp{cp_num}"
    except (AttributeError, OSError, ValueError):
        pass
    for enc in (oem_cp, "cp850", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp1252", errors="replace")


def _classify_power_scheme(guid: str, name: str) -> str:
    low_guid = guid.lower()
    for mode, known_guid in _POWER_PLAN_GUIDS.items():
        if low_guid == known_guid:
            return mode
    low_name = name.lower()
    if "equilibrad" in low_name or "balanced" in low_name:
        return "balanced"
    if "desempenho m" in low_name or "ultimate" in low_name:
        return "ultimate"
    if "alto desempenho" in low_name or "high performance" in low_name:
        return "high_performance"
    return "custom"


def _parse_powercfg_list(text: str) -> list[dict[str, Any]]:
    plans: list[dict[str, Any]] = []
    for line in text.splitlines():
        guid_match = _GUID_RE.search(line)
        if not guid_match:
            continue
        guid = guid_match.group(1).lower()
        name_match = re.search(r"\(([^)]+)\)", line)
        raw_name = name_match.group(1).strip() if name_match else guid
        active = line.rstrip().endswith("*")
        mode = _classify_power_scheme(guid, raw_name)
        plans.append({"guid": guid, "name": raw_name, "mode": mode, "active": active})
    return plans


def get_power_plan_info(_raw_list: str | None = None) -> dict[str, Any]:
    """Return active Windows power scheme and mapped available presets."""
    text = _raw_list
    if text is None:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            res = subprocess.run(
                ["powercfg", "/list"],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                creationflags=creation_flags,
                timeout=5,
                check=False,
            )
            text = _decode_console_bytes(res.stdout)
        except (OSError, subprocess.TimeoutExpired):
            text = ""

    plans = _parse_powercfg_list(text)
    active = next((p for p in plans if p["active"]), None)
    active_mode = active["mode"] if active else "custom"
    active_name = active["name"] if active else "Desconhecido"
    return {
        "active_mode": active_mode,
        "active_label": _POWER_PLAN_LABELS.get(active_mode, active_name),
        "active_name": active_name,
        "active_guid": active["guid"] if active else "",
        "available_modes": [p["mode"] for p in plans],
    }


def set_power_plan(mode: str) -> dict[str, Any]:
    """Switch active Windows power plan cleanly without duplicating existing schemes."""
    target_mode = (mode or "").strip().lower()
    if target_mode not in _POWER_PLAN_GUIDS:
        raise ValueError(f"Plano de energia desconhecido: {mode}")

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res_list = subprocess.run(
            ["powercfg", "/list"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            creationflags=creation_flags,
            timeout=5,
            check=False,
        )
        plans = _parse_powercfg_list(_decode_console_bytes(res_list.stdout))
    except (OSError, subprocess.TimeoutExpired) as exc:
        info = get_power_plan_info("")
        info["switched"] = False
        info["error"] = str(exc)
        return info

    match = next((p for p in plans if p["mode"] == target_mode), None)
    target_guid = match["guid"] if match else None

    if not target_guid:
        base_guid = _POWER_PLAN_GUIDS[target_mode]
        try:
            res_dup = subprocess.run(
                ["powercfg", "/duplicatescheme", base_guid],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                creationflags=creation_flags,
                timeout=5,
                check=False,
            )
            dup_text = _decode_console_bytes(res_dup.stdout) + _decode_console_bytes(res_dup.stderr)
            g_match = _GUID_RE.search(dup_text)
            if res_dup.returncode == 0 and g_match:
                target_guid = g_match.group(1).lower()
            else:
                info = get_power_plan_info()
                info["switched"] = False
                info["error"] = "Plano indisponível neste dispositivo Windows (Modern Standby)."
                return info
        except (OSError, subprocess.TimeoutExpired) as exc:
            info = get_power_plan_info()
            info["switched"] = False
            info["error"] = str(exc)
            return info

    try:
        res_set = subprocess.run(
            ["powercfg", "/setactive", target_guid],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            creationflags=creation_flags,
            timeout=5,
            check=False,
        )
        ok = res_set.returncode == 0
    except (OSError, subprocess.TimeoutExpired) as exc:
        info = get_power_plan_info()
        info["switched"] = False
        info["error"] = str(exc)
        return info

    info = get_power_plan_info()
    info["switched"] = ok
    if not ok:
        info["error"] = "Falha ao ativar o plano de energia."
    return info


def get_top_ram_processes(limit: int = 5, _raw_csv: str | None = None) -> list[dict[str, Any]]:
    """Aggregate live Windows RAM consumption by process image name and return top N."""
    text = _raw_csv
    if text is None:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            res = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                creationflags=creation_flags,
                timeout=6,
                check=False,
            )
            text = _decode_console_bytes(res.stdout)
        except (OSError, subprocess.TimeoutExpired):
            return []

    totals: dict[str, dict[str, int]] = {}
    reader = csv.reader(io.StringIO(text))
    for row in reader:
        if len(row) < 5:
            continue
        name = row[0].strip()
        if not name or name.lower() in ("system idle process", "tempo ocioso do sistema"):
            continue
        kb_digits = re.sub(r"\D", "", row[4])
        if not kb_digits:
            continue
        mem_bytes = int(kb_digits) * 1024
        entry = totals.setdefault(name, {"bytes": 0, "count": 0})
        entry["bytes"] += mem_bytes
        entry["count"] += 1

    ranked = sorted(totals.items(), key=lambda kv: kv[1]["bytes"], reverse=True)[: max(1, limit)]
    return [
        {
            "name": name,
            "count": info["count"],
            "bytes": info["bytes"],
            "fmt": format_bytes(info["bytes"]),
        }
        for name, info in ranked
    ]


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
