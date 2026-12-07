"""Safe, conservative Windows Registry orphan cleaner with automatic .reg backup."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import encodings.utf_16_le  # noqa: F401 - ensure codec is preloaded before temp cleanup
import os
from pathlib import Path
import re
import threading
from typing import Any, Callable
import winreg

LogCallback = Callable[[str], None]

_DRIVE_PATH_RE = re.compile(r"^[A-Za-z]:\\")
_QUOTED_PATH_RE = re.compile(r'^"([^"]+)"')
_UNQUOTED_EXE_RE = re.compile(
    r"^([A-Za-z]:\\.+?\.(?:exe|bat|cmd|vbs|com|msc))(?:\s|$)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class RegistryIssue:
    root_name: str
    subkey: str
    value_name: str
    value_data: Any
    value_type: int
    missing_target: str
    category_label: str


def _default_backup_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app) / "DriftwebOptimizer" / "backups"


def _expand_windows_vars(raw_text: str) -> str:
    return os.path.expandvars(raw_text.strip())


def extract_command_executable(command: str) -> str | None:
    """Extract a local filesystem executable path from a Run command string."""
    if not isinstance(command, str):
        return None
    text = command.strip()
    if not text:
        return None

    quoted_match = _QUOTED_PATH_RE.match(text)
    if quoted_match:
        candidate = _expand_windows_vars(quoted_match.group(1))
        return candidate if _DRIVE_PATH_RE.match(candidate) else None

    expanded = _expand_windows_vars(text)
    unquoted_match = _UNQUOTED_EXE_RE.match(expanded)
    if unquoted_match:
        return unquoted_match.group(1)

    if _DRIVE_PATH_RE.match(expanded) and " " not in expanded:
        return expanded

    return None


def _extract_muicache_path(value_name: str) -> str | None:
    if not isinstance(value_name, str):
        return None
    cleaned = value_name.strip()
    for suffix in (".FriendlyAppName", ".ApplicationCompany"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
            break
    if not cleaned:
        return None
    expanded = _expand_windows_vars(cleaned)
    return expanded if _DRIVE_PATH_RE.match(expanded) else None


def is_safe_orphan_path(raw_path: str) -> bool:
    """Verify target is a missing local non-system file on a currently mounted drive."""
    if not isinstance(raw_path, str):
        return False
    expanded = _expand_windows_vars(raw_path.strip().strip('"'))
    if not _DRIVE_PATH_RE.match(expanded):
        return False

    # Never mark paths on unmounted/disconnected drives as missing
    drive_root = Path(expanded[:3])
    try:
        if not drive_root.exists():
            return False
    except OSError:
        return False

    # Never touch Windows core directory entries
    system_root = Path(
        os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    )
    try:
        target_norm = os.path.normcase(os.path.abspath(expanded))
        sys_norm = os.path.normcase(os.path.abspath(str(system_root)))
        if target_norm == sys_norm or target_norm.startswith(sys_norm + os.sep):
            return False
    except OSError:
        return False

    try:
        return not Path(expanded).exists()
    except OSError:
        return False


def _escape_reg_str(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _format_hex_bytes(data: bytes) -> str:
    if not data:
        return ""
    return ",".join(f"{b:02x}" for b in data)


def _format_reg_value(value_name: str, value_data: Any, value_type: int) -> str:
    lhs = "@" if value_name == "" else f'"{_escape_reg_str(value_name)}"'

    if value_type == winreg.REG_SZ:
        text = str(value_data) if value_data is not None else ""
        return f'{lhs}="{_escape_reg_str(text)}"'

    if value_type == winreg.REG_DWORD:
        num = int(value_data) & 0xFFFFFFFF if value_data is not None else 0
        return f"{lhs}=dword:{num:08x}"

    if value_type == winreg.REG_EXPAND_SZ:
        text = str(value_data) if value_data is not None else ""
        raw_bytes = (text + "\x00").encode("utf-16-le")
        return f"{lhs}=hex(2):{_format_hex_bytes(raw_bytes)}"

    if value_type == winreg.REG_BINARY:
        raw_bytes = bytes(value_data) if value_data is not None else b""
        return f"{lhs}=hex:{_format_hex_bytes(raw_bytes)}"

    if value_type == winreg.REG_MULTI_SZ:
        items = list(value_data) if isinstance(value_data, (list, tuple)) else []
        joined = "\x00".join(str(i) for i in items) + "\x00\x00"
        return f"{lhs}=hex(7):{_format_hex_bytes(joined.encode('utf-16-le'))}"

    raw_bytes = bytes(value_data) if isinstance(value_data, (bytes, bytearray)) else b""
    return f"{lhs}=hex({value_type:x}):{_format_hex_bytes(raw_bytes)}"


class RegistryCleaner:
    """Conservative HKCU-only orphan registry scanner & cleaner with .reg backup."""

    SCOPES: tuple[tuple[str, str, str], ...] = (
        (
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            "command",
            "Inicialização órfã (Run)",
        ),
        (
            r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers",
            "path_value_name",
            "Compatibilidade de programa removido",
        ),
        (
            r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Compatibility Assistant\Store",
            "path_value_name",
            "Assistente de compatibilidade órfão",
        ),
        (
            r"Software\Classes\Local Settings\Software\Microsoft\Windows\Shell\MuiCache",
            "muicache",
            "Cache de nomes (MuiCache)",
        ),
    )

    def scan(self, cancel_event: threading.Event | None = None) -> list[RegistryIssue]:
        issues: list[RegistryIssue] = []

        for subkey, mode, label in self.SCOPES:
            if cancel_event and cancel_event.is_set():
                break
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as handle:
                    _num_subkeys, num_values, _mtime = winreg.QueryInfoKey(handle)
                    for idx in range(num_values):
                        if cancel_event and cancel_event.is_set():
                            break
                        try:
                            val_name, val_data, val_type = winreg.EnumValue(handle, idx)
                        except OSError:
                            continue

                        target: str | None = None
                        if mode == "command":
                            if isinstance(val_data, str):
                                target = extract_command_executable(val_data)
                        elif mode == "path_value_name":
                            if isinstance(val_name, str) and _DRIVE_PATH_RE.match(val_name.strip()):
                                target = _expand_windows_vars(val_name.strip())
                        elif mode == "muicache":
                            target = _extract_muicache_path(val_name)

                        if target and is_safe_orphan_path(target):
                            issues.append(
                                RegistryIssue(
                                    root_name="HKEY_CURRENT_USER",
                                    subkey=subkey,
                                    value_name=val_name,
                                    value_data=val_data,
                                    value_type=val_type,
                                    missing_target=target,
                                    category_label=label,
                                )
                            )
            except FileNotFoundError:
                continue
            except OSError:
                continue

        return issues

    def export_backup(
        self,
        issues: list[RegistryIssue],
        backup_dir: Path | None = None,
    ) -> Path:
        target_dir = backup_dir or _default_backup_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = target_dir / f"registry_backup_{stamp}.reg"

        grouped: dict[tuple[str, str], list[RegistryIssue]] = {}
        for issue in issues:
            grouped.setdefault((issue.root_name, issue.subkey), []).append(issue)

        lines = [
            "Windows Registry Editor Version 5.00",
            "; Backup automatico criado pelo Driftweb Optimizer antes da limpeza",
            "",
        ]
        for (root_name, subkey), items in grouped.items():
            lines.append(f"[{root_name}\\{subkey}]")
            for item in items:
                lines.append(_format_reg_value(item.value_name, item.value_data, item.value_type))
            lines.append("")

        content = "\r\n".join(lines)
        backup_path.write_bytes(b"\xff\xfe" + content.encode("utf-16-le"))
        return backup_path

    def clean(
        self,
        issues: list[RegistryIssue],
        backup_dir: Path | None = None,
        cancel_event: threading.Event | None = None,
        on_log: LogCallback | None = None,
        skip_event: threading.Event | None = None,
        on_progress: Callable[[float], None] | None = None,
    ) -> tuple[int, int, Path | None]:
        if not issues:
            return 0, 0, None

        # Always persist reversible .reg backup before deleting any entry
        backup_path = self.export_backup(issues, backup_dir=backup_dir)
        if on_log:
            on_log(f"Backup .reg salvo em: {backup_path}")

        removed = 0
        skipped = 0
        total = max(1, len(issues))
        processed = 0

        grouped: dict[str, list[RegistryIssue]] = {}
        for issue in issues:
            grouped.setdefault(issue.subkey, []).append(issue)

        for subkey, items in grouped.items():
            if (cancel_event and cancel_event.is_set()) or (skip_event and skip_event.is_set()):
                break
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as handle:
                    for item in items:
                        if (cancel_event and cancel_event.is_set()) or (
                            skip_event and skip_event.is_set()
                        ):
                            break
                        try:
                            winreg.DeleteValue(handle, item.value_name)
                            removed += 1
                            if on_log:
                                on_log(f"Removido ({item.category_label}): {item.value_name}")
                        except OSError:
                            skipped += 1
                        processed += 1
                        if on_progress:
                            on_progress(min(99.0, round((processed / total) * 100.0, 1)))
            except OSError:
                skipped += len(items)
                processed += len(items)
                if on_progress:
                    on_progress(min(99.0, round((processed / total) * 100.0, 1)))

        return removed, skipped, backup_path
