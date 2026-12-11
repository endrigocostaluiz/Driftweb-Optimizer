"""Locates the packaged (embeddable Python) distribution the app may be running from."""

from __future__ import annotations

from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
# Written by scripts/build_portable.ps1; absent when running from source.
PACKAGED_MARKER = "packaged.marker"


def packaged_root() -> Path | None:
    """Folder holding 'Driftweb Optimizer.exe', or None when running from source."""
    if (APP_DIR / PACKAGED_MARKER).is_file():
        return APP_DIR.parent
    return None
