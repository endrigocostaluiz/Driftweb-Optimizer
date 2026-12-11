"""Starts the app when the packaged interpreter is opened without arguments (double click)."""

import os
from pathlib import Path
import subprocess
import sys

if len(sys.orig_argv) == 1:
    script = Path(__file__).resolve().parent / "Driftweb Optimizer.pyw"
    subprocess.Popen([sys.executable, str(script)], cwd=str(script.parent))
    os._exit(0)
