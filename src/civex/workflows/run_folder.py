"""Where a run's files live: the run folder, and killing a step's process tree."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from civex.processes import terminate_tree


def runs_folder() -> Path:
    """Where run folders are made: `CIVEX_RUNS_DIR`, else civex's folder in
    the user's cache (on disk: files a plugin asks for can be large, and
    `/tmp` is often memory), never the project."""
    if override := os.environ.get("CIVEX_RUNS_DIR"):
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "civex" / "runs"


#: A run folder left by a process that died is removed by the next one made
#: after this long.
STALE_RUN_SECONDS = 24 * 3600


def new_run_dir() -> Path:
    """A new, empty run folder (`runs_folder`). Folders left there by a
    process that crashed are removed once a day old."""
    root = runs_folder()
    root.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - STALE_RUN_SECONDS
    for old in root.iterdir():
        try:
            if old.stat().st_mtime < cutoff:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    return Path(tempfile.mkdtemp(prefix="run-", dir=root))


def kill_process_group(proc: subprocess.Popen, grace_seconds: float = 2.0) -> None:
    terminate_tree(proc, grace_seconds)
