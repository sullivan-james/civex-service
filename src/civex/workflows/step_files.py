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
    """Whether `out_dir/rel` is a regular file (not a link) reached only through
    real folders: `out_dir` itself and every folder between it and the file are
    checked with `lstat`, so a step that replaced `out/` (or a folder in it)
    with a link to somewhere else is refused, however the path is spelled."""
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or ".." in parts:
        return False
    try:
        here = out_dir
        for part in (None, *parts[:-1]):
            if part is not None:
                here = here / part
            if not stat.S_ISDIR(os.lstat(here).st_mode):  # a link is not a dir
                return False
        path = out_dir / rel
        if not stat.S_ISREG(os.lstat(path).st_mode):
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
