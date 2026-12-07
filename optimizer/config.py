"""JSON persistence for toggle states and execution metadata."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys


@dataclass
class AppConfig:
    toggles: dict[str, bool] = field(default_factory=dict)
    last_scan_at: str = ""
    last_clean_at: str = ""
    last_freed_bytes: int = 0


def _default_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _fallback_config_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app) / "DriftwebOptimizer" / "config.json"


def _is_installed_dir(base_dir: Path) -> bool:
    try:
        return any(base_dir.glob("unins*.exe"))
    except OSError:
        return False


class ConfigStore:
    """Loads and saves user preferences in config.json without crashing on corruption."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._explicit_path = config_path is not None
        if config_path is not None:
            self.path = config_path
        else:
            base_dir = _default_base_dir()
            if getattr(sys, "frozen", False) and _is_installed_dir(base_dir):
                self.path = _fallback_config_path()
            else:
                self.path = base_dir / "config.json"

    def _write_atomic(self, target: Path, payload: dict[str, object]) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.with_suffix(".tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp_path.replace(target)

    def load(self, defaults: dict[str, bool]) -> AppConfig:
        merged_toggles = dict(defaults)
        read_path = self.path
        if not read_path.exists() and not self._explicit_path:
            fallback = _fallback_config_path()
            if fallback.exists():
                read_path = fallback

        if not read_path.exists():
            return AppConfig(toggles=merged_toggles)

        try:
            raw = json.loads(read_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return AppConfig(toggles=merged_toggles)

            saved_toggles = raw.get("toggles", {})
            if isinstance(saved_toggles, dict):
                for task_id in defaults:
                    if isinstance(saved_toggles.get(task_id), bool):
                        merged_toggles[task_id] = saved_toggles[task_id]

            last_scan_at = raw.get("last_scan_at", "")
            last_clean_at = raw.get("last_clean_at", "")
            last_freed_bytes = raw.get("last_freed_bytes", 0)
            return AppConfig(
                toggles=merged_toggles,
                last_scan_at=last_scan_at if isinstance(last_scan_at, str) else "",
                last_clean_at=last_clean_at if isinstance(last_clean_at, str) else "",
                last_freed_bytes=int(last_freed_bytes) if isinstance(last_freed_bytes, (int, float)) else 0,
            )
        except (OSError, ValueError, TypeError):
            return AppConfig(toggles=merged_toggles)

    def save(self, config: AppConfig) -> None:
        payload: dict[str, object] = {
            "toggles": dict(config.toggles),
            "last_scan_at": config.last_scan_at,
            "last_clean_at": config.last_clean_at,
            "last_freed_bytes": int(config.last_freed_bytes),
        }
        try:
            self._write_atomic(self.path, payload)
        except OSError:
            if not self._explicit_path:
                try:
                    fallback = _fallback_config_path()
                    self._write_atomic(fallback, payload)
                    self.path = fallback
                except OSError:
                    pass
