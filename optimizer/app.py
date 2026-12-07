"""Native Edge App launcher for Driftweb Optimizer."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import webbrowser

from .controller import OptimizerController
from .server import OptimizerServer
from .system_info import is_admin, relaunch_as_admin, strip_pyinstaller_env


def find_app_browser() -> tuple[str | None, str]:
    """Locate Microsoft Edge (preferred) or Google Chrome for standalone --app mode."""
    edge_candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
    ]
    for path in edge_candidates:
        if path.exists():
            return str(path), "edge"

    which_edge = shutil.which("msedge")
    if which_edge:
        return which_edge, "edge"

    chrome_candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
    ]
    for path in chrome_candidates:
        if path.exists():
            return str(path), "chrome"

    which_chrome = shutil.which("chrome")
    if which_chrome:
        return which_chrome, "chrome"

    return None, "default"


def _get_app_profile_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    profile_dir = Path(local_app) / "DriftwebOptimizer" / "app-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    return profile_dir


def maybe_elevate_on_startup(
    argv: list[str] | None = None,
    entry_script: Path | None = None,
) -> bool:
    """Attempt single-shot UAC elevation on startup when not already elevated."""
    args = list(sys.argv[1:] if argv is None else argv)
    if is_admin() or "--no-elevate" in args:
        return False
    target_script = entry_script or (
        Path(__file__).resolve().parent.parent / "Driftweb Optimizer.pyw"
    )
    return relaunch_as_admin(target_script, extra_args="--no-elevate")


def run_app() -> None:
    if maybe_elevate_on_startup():
        return

    server_ref: list[OptimizerServer] = []
    controller = OptimizerController(
        on_restart_requested=lambda: server_ref[0].request_shutdown() if server_ref else None
    )
    server = OptimizerServer(controller=controller, auto_shutdown=True)
    server_ref.append(server)
    server.start()
    if "--skip-update" not in sys.argv[1:]:
        controller.start_update_check(auto_apply=False)

    browser_exe, _kind = find_app_browser()
    if browser_exe:
        profile_dir = _get_app_profile_dir()
        cmd = [
            browser_exe,
            f"--app={server.app_url}",
            "--window-size=1320,820",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=strip_pyinstaller_env(),
        )
    else:
        webbrowser.open(server.app_url)

    try:
        server.wait_for_shutdown()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
