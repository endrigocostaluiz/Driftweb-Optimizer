"""Finds superseded driver packages left in the Windows driver store."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import winreg

from .models import ScanMetrics
from .system_info import _decode_console_bytes, scan_directories

_CLASS_KEY = r"SYSTEM\CurrentControlSet\Control\Class"
_DATABASE_KEY = r"SYSTEM\DriverDatabase\DriverInfFiles"
_SERVICES_KEY = r"SYSTEM\CurrentControlSet\Services"
_PUBLISHED_RE = re.compile(r"^oem\d+\.inf$", re.IGNORECASE)
_GUID_RE = re.compile(r"^\{[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\}$", re.IGNORECASE)
_VERSION_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})\s+(\d+(?:\.\d+)*)$")
_INF_VERSION_RE = re.compile(r"^\s*DriverVer\s*=\s*[\d/-]+\s*,\s*(\d+(?:\.\d+)*)", re.IGNORECASE | re.MULTILINE)


@dataclass(slots=True, frozen=True)
class DriverPackage:
    published: str
    original: str
    provider: str
    guids: tuple[str, ...]
    version: tuple[int, ...]
    date: tuple[int, int, int]


def parse_pnputil_drivers(text: str) -> list[DriverPackage]:
    """Parse `pnputil /enum-drivers` by value shape, since the labels are localized."""
    packages: list[DriverPackage] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        values = [line.split(":", 1)[1].strip() for line in block.splitlines() if ":" in line]
        published = original = provider = ""
        guids: list[str] = []
        version: tuple[int, ...] = ()
        date = (0, 0, 0)
        for index, value in enumerate(values):
            if _PUBLISHED_RE.match(value):
                published = value.lower()
            elif value.lower().endswith(".inf") and not original:
                original = value.lower()
                provider = values[index + 1] if index + 1 < len(values) else ""
            elif _GUID_RE.match(value):
                guids.append(value.lower())
            elif found := _VERSION_RE.match(value):
                month, day, year, number = found.groups()
                date = (int(year), int(month), int(day))
                version = tuple(int(part) for part in number.split("."))
        if published and original and version:
            packages.append(
                DriverPackage(published, original, provider.lower(), tuple(guids), version, date)
            )
    return packages


def find_obsolete(packages: list[DriverPackage], in_use: set[str]) -> list[DriverPackage]:
    """Packages with a newer sibling that no installed device points to."""
    newest: dict[tuple[str, str, tuple[str, ...]], tuple[int, ...]] = {}
    for pkg in packages:
        key = (pkg.original, pkg.provider, pkg.guids)
        if pkg.version > newest.get(key, ()):
            newest[key] = pkg.version
    return [
        pkg
        for pkg in packages
        if pkg.version < newest[(pkg.original, pkg.provider, pkg.guids)]
        and pkg.published not in in_use
    ]


def _subkeys(handle: winreg.HKEYType) -> list[str]:
    return [winreg.EnumKey(handle, i) for i in range(winreg.QueryInfoKey(handle)[0])]


def installed_infs() -> set[str]:
    """INF files referenced by devices known to this PC."""
    in_use: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _CLASS_KEY) as root:
            for class_name in _subkeys(root):
                try:
                    with winreg.OpenKey(root, class_name) as class_key:
                        for device in _subkeys(class_key):
                            try:
                                with winreg.OpenKey(class_key, device) as device_key:
                                    value, _ = winreg.QueryValueEx(device_key, "InfPath")
                                    in_use.add(str(value).lower())
                            except OSError:
                                continue
                except OSError:
                    continue
    except OSError:
        pass
    return in_use


def _repository_root() -> Path:
    return Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "DriverStore" / "FileRepository"


def inf_version(inf_path: Path) -> tuple[int, ...]:
    try:
        raw = inf_path.read_bytes()
    except OSError:
        return ()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "cp1252"
    found = _INF_VERSION_RE.search(raw.decode(encoding, errors="replace"))
    return tuple(int(part) for part in found.group(1).split(".")) if found else ()


def _registered_folders(published: str, root: Path) -> list[Path]:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{_DATABASE_KEY}\{published}") as key:
            value, _ = winreg.QueryValueEx(key, "")
    except OSError:
        return []
    names = value if isinstance(value, list) else [value]
    return [root / name for name in names if name and Path(name).name == name]


def package_folders(package: DriverPackage, root: Path | None = None) -> list[Path]:
    """Folders of FileRepository that hold one package, empty when it cannot be told."""
    base = root or _repository_root()
    registered = [path for path in _registered_folders(package.published, base) if path.is_dir()]
    if registered:
        return registered
    # Many packages are missing from the registry database, so match the INF version instead.
    return [
        path
        for path in base.glob(f"{package.original}_*")
        if path.is_dir() and inf_version(path / package.original) == package.version
    ]


def service_folders() -> set[str]:
    """Repository folders that a Windows service runs from directly."""
    used: set[str] = set()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SERVICES_KEY) as root:
            for name in _subkeys(root):
                try:
                    with winreg.OpenKey(root, name) as service:
                        image = str(winreg.QueryValueEx(service, "ImagePath")[0]).lower()
                except OSError:
                    continue
                if "filerepository\\" in image:
                    used.add(image.split("filerepository\\", 1)[1].split("\\", 1)[0])
    except OSError:
        pass
    return used


def _enumerate_output() -> str:
    try:
        result = subprocess.run(
            ["pnputil", "/enum-drivers"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return _decode_console_bytes(result.stdout)


def list_obsolete_drivers() -> list[tuple[DriverPackage, int]]:
    """Superseded packages with the size each one takes. Anything unverifiable is kept."""
    obsolete = find_obsolete(parse_pnputil_drivers(_enumerate_output()), installed_infs())
    used = service_folders()
    counted: set[Path] = set()
    result: list[tuple[DriverPackage, int]] = []
    for package in obsolete:
        folders = package_folders(package)
        if not folders or any(path.name.lower() in used for path in folders):
            continue
        fresh = [path for path in folders if path not in counted]
        counted.update(fresh)
        result.append((package, scan_directories(fresh).total_bytes))
    return result


def measure_obsolete_drivers() -> ScanMetrics:
    found = list_obsolete_drivers()
    return ScanMetrics(
        exists=bool(found),
        total_bytes=sum(size for _, size in found),
        file_count=len(found),
    )
