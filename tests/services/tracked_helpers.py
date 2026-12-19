"""Shared by the tracked-drive tests: a fake drive, an import that keeps its
files where they are, and the guard that fails a test on any change made
under a tracked drive (Python's audit hooks see every open for writing,
remove, rename, mkdir, chmod, utime, link and truncate in the process)."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from civex import fs_locations
from civex.context import AppContext
from civex.domain import file_import as fi
from civex.services import tracking_service

FILES = {
    "survey/site_A/2024-03-14/cam2_0412.tif": b"a1" * 1000,
    "survey/site_A/2024-03-15/cam1_0001.tif": b"a2" * 1000,
    "survey/site_B/2024-04-02/cam3_0950.tif": b"b1" * 1000,
    "other/site_C/2024-05-01/cam1_0003.tif": b"c1" * 1000,
}


def make_drive(root: Path, files: dict[str, bytes] = FILES) -> Path:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def use_drives(monkeypatch: pytest.MonkeyPatch, *roots: Path) -> None:
    """Make `roots` the drives of this computer: their own mount points,
    and the only drives connected."""
    real = [Path(os.path.realpath(r)) for r in roots]

    def root_of(path: Path) -> Path:
        here = Path(os.path.realpath(path))
        for r in real:
            if here == r or r in here.parents:
                return r
        return Path(here.anchor)

    monkeypatch.setattr(tracking_service, "drive_root", root_of)
    monkeypatch.setattr(
        fs_locations,
        "mounted_drives",
        lambda: [fs_locations.Drive(r.name, r.as_posix()) for r in real if r.is_dir()],
    )


def spec(**kw: Any) -> fi.FileImportSpec:
    from civex.domain.path_fields import FieldRule  # noqa: F401  (rules optional)

    base: dict[str, Any] = dict(
        name="Survey",
        collection="photos",
        kind="photo",
        kind_label="Photo",
        file_field="image",
        create_file_field=True,
        rules=[],
        extensions=[".tif"],
        keep=fi.TRACK,
    )
    base.update(kw)
    return fi.FileImportSpec(**base)


def track(ctx: AppContext, folder: Path, **kw: Any):
    s = spec(**kw)
    made = ctx.file_import_svc.start(s, str(folder))
    return ctx.file_import_svc.run(made.id)


def records(ctx: AppContext) -> list[dict]:
    return [
        r.to_dict()
        for r in ctx.record_svc.find("photos", schema_name="photo", limit=100)
    ]


# -- the guard -----------------------------------------------------------------

_WATCHED: list[tuple[str, set[str]]] = []  # (root, allowed real paths)
_SEEN: list[str] = []
_INSTALLED = False
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def _real(p: Any) -> str | None:
    if isinstance(p, int):
        return None
    try:
        return os.path.realpath(os.fsdecode(p))
    except (TypeError, ValueError):
        return None


def _check(event: str, path: Any) -> None:
    real = _real(path)
    if real is None:
        return
    for root, allowed in _WATCHED:
        if real in allowed:
            continue
        if real == root or real.startswith(root + os.sep):
            _SEEN.append(f"{event} {real}")


def _hook(event: str, args: tuple) -> None:
    if not _WATCHED:
        return
    if event == "open":
        path, mode, flags = (list(args) + [None, None, None])[:3]
        writes = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & _WRITE_FLAGS
        )
        if writes:
            _check(event, path)
    elif event in (
        "os.remove",
        "os.rmdir",
        "os.mkdir",
        "os.chmod",
        "os.chown",
        "os.utime",
        "os.truncate",
        "os.chflags",
        "os.lchflags",
        "os.setxattr",
        "os.removexattr",
        "shutil.rmtree",
    ):
        if args:
            _check(event, args[0])
    elif event in ("os.rename", "os.link", "os.symlink", "shutil.move"):
        for p in args[:2]:
            _check(event, p)
    elif event in ("shutil.copyfile", "shutil.copymode", "shutil.copystat"):
        if len(args) > 1:
            _check(event, args[1])


def _snapshot(root: Path, allowed: set[str]) -> dict[str, tuple]:
    out: dict[str, tuple] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            p = os.path.join(dirpath, name)
            if os.path.realpath(p) in allowed:
                continue
            st = os.lstat(p)
            out[p] = (stat.S_IFMT(st.st_mode), st.st_size, st.st_mtime_ns, st.st_mode)
    return out


@contextmanager
def read_only_guard(root: Path) -> Iterator[None]:
    """Fail when anything in this process changes anything under `root`,
    the drive's marker apart, or the drive looks any different after."""
    global _INSTALLED
    if not _INSTALLED:
        sys.addaudithook(_hook)
        _INSTALLED = True
    real = os.path.realpath(root)
    marker = os.path.join(real, ".civex-volume")
    allowed = {marker, marker + ".tmp"}
    before = _snapshot(root, allowed)
    _SEEN.clear()
    _WATCHED.append((real, allowed))
    try:
        yield
    finally:
        _WATCHED.clear()
    seen = list(_SEEN)
    _SEEN.clear()
    assert not seen, "Civex changed a tracked drive:\n" + "\n".join(seen[:20])
    assert _snapshot(root, allowed) == before, "the tracked drive changed"
