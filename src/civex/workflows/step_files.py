"""Reading what a step wrote: only regular files inside its `out/` folder.

A step is a program and may leave a symlink where a file should be. Following
it would copy any file the host can read into the project, so a link, a device
or a path leading outside the folder is refused.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path


def is_safe_output(out_dir: Path, rel: str) -> bool:
    """Whether `out_dir/rel` is a regular file (not a link) that stays inside
    `out_dir`, however the path is spelled and wherever its parents lead."""
    path = out_dir / rel
    try:
        mode = os.lstat(path).st_mode
        if not stat.S_ISREG(mode):
            return False
        return path.resolve().is_relative_to(out_dir.resolve())
    except OSError:
        return False


def folder_size(root: Path) -> int:
    """Bytes of regular files under `root`, never following a link."""
    total = 0
    for dirpath, _dirs, names in os.walk(root, followlinks=False):
        for n in names:
            try:
                st = os.lstat(os.path.join(dirpath, n))
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
    return total
