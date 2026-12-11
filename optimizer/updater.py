"""GitHub Releases checker and native installer updater."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Callable
import urllib.error
import urllib.request

from . import APP_NAME, APP_VERSION, GITHUB_REPO
from .runtime import packaged_root


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    html_url: str
    asset_name: str
    download_url: str
    asset_size: int
    sha256_url: str | None = None
    notes: str = ""
    installer_asset_name: str = ""
    installer_download_url: str = ""
    installer_asset_size: int = 0


def parse_version(raw: str) -> tuple[int, ...]:
    """Parse semantic version strings like 'v2.5.0' into comparable integer tuples."""
    cleaned = raw.strip().lstrip("vV")
    if not cleaned:
        return (0,)
    parts: list[int] = []
    for segment in cleaned.split("."):
        match = re.match(r"^(\d+)", segment.strip())
        parts.append(int(match.group(1)) if match else 0)
    return tuple(parts) or (0,)


def is_newer_version(remote: str, current: str) -> bool:
    """Return True strictly when remote version tuple is greater than current."""
    r = parse_version(remote)
    c = parse_version(current)
    width = max(len(r), len(c))
    r_pad = r + (0,) * (width - len(r))
    c_pad = c + (0,) * (width - len(c))
    return r_pad > c_pad


def _is_installer_asset_name(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(".exe") and ("setup" in lower or "installer" in lower)


def select_installer_asset(assets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the Windows native setup/installer executable asset from GitHub assets."""
    candidates: list[dict[str, Any]] = []
    for item in assets:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        if not name or not url:
            continue
        if _is_installer_asset_name(name):
            candidates.append(item)

    if not candidates:
        return None

    for item in candidates:
        lower = str(item.get("name") or "").lower()
        if "driftweb" in lower or "optimizer" in lower:
            return item

    return candidates[0]


def select_release_assets(assets: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str | None]:
    """Pick the standalone Windows executable asset and optional SHA256SUMS URL from GitHub assets."""
    exe_candidates: list[dict[str, Any]] = []
    sha256_url: str | None = None

    for item in assets:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        if not name or not url:
            continue
        lower = name.lower()
        if lower == "sha256sums.txt" or ("sha256" in lower and lower.endswith(".txt")):
            sha256_url = url
        elif lower.endswith(".exe"):
            exe_candidates.append(item)

    if not exe_candidates:
        return None, sha256_url

    standalone_candidates = [
        item for item in exe_candidates if not _is_installer_asset_name(str(item.get("name") or ""))
    ]
    pool = standalone_candidates or exe_candidates

    for item in pool:
        lower = str(item.get("name") or "").lower()
        if "driftweb" in lower or "optimizer" in lower:
            return item, sha256_url

    return pool[0], sha256_url


def _normalize_asset_key(name: str) -> str:
    return re.sub(r"[\s._-]+", "", Path(name).name.lower())


def parse_expected_sha256(sums_text: str, asset_name: str) -> str | None:
    """Extract expected 64-hex SHA-256 digest matching asset_name from SHA256SUMS text."""
    entries: list[tuple[str, str]] = []
    for line in sums_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", stripped)
        if not match:
            continue
        digest = match.group(1).lower()
        fname = match.group(2).strip()
        entries.append((fname, digest))

    target_lower = Path(asset_name).name.lower()
    for fname, digest in entries:
        if Path(fname).name.lower() == target_lower:
            return digest

    target_norm = _normalize_asset_key(asset_name)
    for fname, digest in entries:
        if _normalize_asset_key(fname) == target_norm:
            return digest

    exe_entries = [(f, d) for f, d in entries if f.lower().endswith(".exe")]
    if len(exe_entries) == 1:
        return exe_entries[0][1]

    return None


def _http_get_bytes(url: str, accept: str, timeout: float) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
            "Accept": accept,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_for_update(
    current_version: str = APP_VERSION,
    repo: str = GITHUB_REPO,
    timeout: float = 5.0,
    raise_on_error: bool = False,
) -> ReleaseInfo | None:
    """Query GitHub latest release; return ReleaseInfo if a newer valid release exists."""
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        raw = _http_get_bytes(api_url, accept="application/vnd.github+json", timeout=timeout)
        data = json.loads(raw.decode("utf-8"))
    except (OSError, urllib.error.URLError, ValueError, UnicodeDecodeError):
        if raise_on_error:
            raise
        return None

    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None

    tag_name = str(data.get("tag_name") or "").strip()
    html_url = str(data.get("html_url") or "").strip()
    if not tag_name or not html_url.startswith("https://"):
        return None

    if not is_newer_version(tag_name, current_version):
        return None

    assets = data.get("assets")
    if not isinstance(assets, list):
        return None

    exe_asset, sha_url = select_release_assets(assets)
    installer_asset = select_installer_asset(assets)
    if not exe_asset and not installer_asset:
        return None

    primary_asset = exe_asset or installer_asset
    assert primary_asset is not None
    download_url = str(primary_asset.get("browser_download_url") or "").strip()
    asset_name = str(primary_asset.get("name") or "").strip()
    if not download_url.startswith("https://") or not asset_name:
        return None

    installer_asset_name = ""
    installer_download_url = ""
    installer_asset_size = 0
    if installer_asset:
        inst_url = str(installer_asset.get("browser_download_url") or "").strip()
        inst_name = str(installer_asset.get("name") or "").strip()
        if inst_url.startswith("https://") and inst_name:
            installer_asset_name = inst_name
            installer_download_url = inst_url
            installer_asset_size = int(installer_asset.get("size") or 0)

    if sha_url and not sha_url.startswith("https://"):
        sha_url = None

    return ReleaseInfo(
        version=tag_name.lstrip("vV"),
        tag_name=tag_name,
        html_url=html_url,
        asset_name=asset_name,
        download_url=download_url,
        asset_size=int(primary_asset.get("size") or 0),
        sha256_url=sha_url,
        notes=str(data.get("body") or ""),
        installer_asset_name=installer_asset_name,
        installer_download_url=installer_download_url,
        installer_asset_size=installer_asset_size,
    )


def download_update(
    release: ReleaseInfo,
    dest_path: Path,
    on_progress: Callable[[int, int], None] | None = None,
    timeout: float = 90.0,
) -> Path:
    """Download release executable with MZ header and optional SHA-256 verification."""
    part_path = dest_path.with_name(f"{dest_path.name}.part")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    hasher = hashlib.sha256()
    downloaded = 0

    req = urllib.request.Request(
        release.download_url,
        headers={
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
            "Accept": "application/octet-stream",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdr_len = resp.headers.get("Content-Length")
            total_bytes = release.asset_size or (int(hdr_len) if hdr_len and hdr_len.isdigit() else 0)
            magic = b""
            with part_path.open("wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    if len(magic) < 2:
                        magic += chunk[: 2 - len(magic)]
                    fh.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if on_progress:
                        on_progress(downloaded, total_bytes)
                fh.flush()
                os.fsync(fh.fileno())

        if magic[:2] != b"MZ":
            raise ValueError("Arquivo baixado não é um executável Windows válido (cabeçalho MZ ausente).")

        if release.asset_size > 0 and downloaded != release.asset_size:
            raise ValueError(
                f"Tamanho incorreto no download ({downloaded} de {release.asset_size} bytes)."
            )

        if release.sha256_url:
            sums_raw = _http_get_bytes(release.sha256_url, accept="text/plain", timeout=10.0)
            expected = parse_expected_sha256(
                sums_raw.decode("utf-8", errors="replace"),
                release.asset_name,
            )
            if not expected:
                raise ValueError("Hash SHA-256 do executável não encontrado em SHA256SUMS.txt.")
            actual = hasher.hexdigest().lower()
            if actual != expected:
                raise ValueError("Falha na verificação de integridade SHA-256 da atualização.")

        part_path.replace(dest_path)
        return dest_path
    except Exception:
        for p in (part_path, dest_path):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        raise


def is_installed_app() -> bool:
    """True when running from a native Windows installation (unins*.exe in the app root)."""
    root = packaged_root()
    if root is None:
        return False
    try:
        return any(root.glob("unins*.exe"))
    except OSError:
        return False


def download_installer_update(
    release: ReleaseInfo,
    dest_path: Path,
    on_progress: Callable[[int, int], None] | None = None,
    timeout: float = 90.0,
) -> Path:
    """Download native installer setup executable with MZ header and SHA-256 verification."""
    if (
        not release.installer_download_url.startswith(("https://", "http://127.0.0.1:"))
        or not release.installer_asset_name
    ):
        raise ValueError("Instalador nativo indisponível nesta versão.")

    inst_release = ReleaseInfo(
        version=release.version,
        tag_name=release.tag_name,
        html_url=release.html_url,
        asset_name=release.installer_asset_name,
        download_url=release.installer_download_url,
        asset_size=release.installer_asset_size,
        sha256_url=release.sha256_url,
        notes=release.notes,
    )
    return download_update(inst_release, dest_path, on_progress=on_progress, timeout=timeout)


def launch_installer_update(installer_exe: Path, silent: bool = True) -> None:
    """Launch Inno Setup installer cleanly without PowerShell wrappers."""
    args = [str(installer_exe)]
    if silent:
        args.extend(["/SP-", "/SILENT", "/CLOSEAPPLICATIONS", "/NORESTART"])
    else:
        args.append("/CLOSEAPPLICATIONS")

    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
