"""A workflow's own files, checked out for each of its steps.

The files under `_civex/steps/<workflow>/` (helpers, scripts, `requirements.txt`,
config) are the workflow's workspace: before a step runs they are placed in its
working directory (`$CIVEX_WORKSPACE`, the step's cwd), with the
`steps/<workflow>/` prefix taken off, as a tree the step may read and write.

This module is the manifest: what is checked out, as the request carries it.
Whoever runs the step (`StepRunner`) writes the files; civex decides which
files and where.

The request's `workspace` is `{"files": [...]}`: text files as `{path, sha256, text}`,
and files that are not editable text (a JAR, a model: `library.Sniffer` decides, by what
a file holds, never its name) as `{path, size, binary: true}` with the file's `sha256`
where the library keeps it (a host fetches the bytes by hash) or its `source` path on
this machine (where the step's runner copies it from): bytes are never in the request.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from civex.domain.exceptions import StepContractError
from civex.domain.library import (
    MAX_WORKFLOW_BYTES,
    MAX_WORKFLOW_FILES,
    SNIFF_BYTES,
    is_binary,
    workflow_folder,
)

#: The environment variable that names the workspace for a step.
WORKSPACE_ENV = "CIVEX_WORKSPACE"


def placed_path(workflow: str | None, path: str) -> str:
    """Where a file at `path` under `_civex/` is in the workspace: inside the
    workflow's folder it is relative to it; any other script keeps its path."""
    prefix = workflow_folder(workflow) if workflow else None
    if prefix and path.startswith(prefix):
        return path[len(prefix) :]
    return path


def manifest(
    workflow: str | None,
    files: Mapping[str, str],
    binaries: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """The request's `workspace` for a step: `files` ({path under `_civex/`:
    text}, those of the workflow's folder) as `{path, sha256, text}` sorted by
    path, and `binaries` ({path: {size, sha256?, source?}}) as `{path, size,
    binary: true, sha256?, source?}`."""
    prefix = workflow_folder(workflow) if workflow else None
    own = {p: t for p, t in files.items() if prefix and p.startswith(prefix)}
    if len(own) > MAX_WORKFLOW_FILES:
        raise StepContractError(
            f"the workflow's folder holds {len(own)} files: the most is "
            f"{MAX_WORKFLOW_FILES}"
        )
    size = sum(len(t.encode("utf-8")) for t in own.values())
    if size > MAX_WORKFLOW_BYTES:
        raise StepContractError(
            f"the workflow's files are {size // 1024} KB: the most is "
            f"{MAX_WORKFLOW_BYTES // 1024} KB"
        )
    listed = [
        {
            "path": placed_path(workflow, p),
            "sha256": hashlib.sha256(t.encode("utf-8")).hexdigest(),
            "text": t,
        }
        for p, t in sorted(own.items())
    ]
    for p, info in sorted((binaries or {}).items()):
        if not (prefix and p.startswith(prefix)):
            continue
        entry: dict[str, Any] = {
            "path": placed_path(workflow, p),
            "size": int(info["size"]),
            "binary": True,
        }
        for key in ("sha256", "source"):
            if info.get(key):
                entry[key] = info[key]
        listed.append(entry)
    listed.sort(key=lambda e: e["path"])
    if len(listed) > MAX_WORKFLOW_FILES:
        raise StepContractError(
            f"the workflow's folder holds {len(listed)} files: the most is "
            f"{MAX_WORKFLOW_FILES}"
        )
    return {"files": listed}


def _scan(civex_dir: Path, workflow: str):  # type: ignore[no-untyped-def]
    """`(path under _civex, file, is_binary)` of each file of a workflow's folder on
    this machine: hidden files, Python's bytecode caches (`__pycache__`, `.pyc`) and
    links are left out (a link could name anything on the machine). A file is binary by what it holds (`library.is_binary`: a NUL
    byte, bytes that are not UTF-8, or too large to edit), never by its name."""
    base = civex_dir.resolve()
    prefix = workflow_folder(workflow)
    root = (base / prefix).resolve()
    if not root.is_dir() or not root.is_relative_to(base):
        return
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if (
            any(part.startswith(".") or part == "__pycache__" for part in rel.parts)
            or path.suffix in (".pyc", ".pyo")
            or path.is_symlink()
            or not path.is_file()
        ):
            continue
        try:
            size = path.stat().st_size
            with path.open("rb") as f:
                head = f.read(SNIFF_BYTES)
        except OSError:
            continue
        yield prefix + rel.as_posix(), path, size, is_binary(head, size)


def read_folder(civex_dir: Path, workflow: str) -> dict[str, str]:
    """The text files of a workflow's folder on this machine, `{path under
    _civex: text}`. Files that are not text (`read_folder_binaries`), hidden
    files and links are left out."""
    found: dict[str, str] = {}
    for rel, path, _size, binary in _scan(civex_dir, workflow):
        if binary:
            continue
        try:
            found[rel] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if len(found) > MAX_WORKFLOW_FILES:
            break  # `manifest` says it is too many
    return found


def read_folder_binaries(civex_dir: Path, workflow: str) -> dict[str, dict[str, Any]]:
    """The files of a workflow's folder here that are not text, `{path under
    _civex: {size, source}}`: plain files on disk, in the folder like a script
    (nothing is hashed or stored here: that happens where a library is)."""
    found: dict[str, dict[str, Any]] = {}
    for rel, path, size, binary in _scan(civex_dir, workflow):
        if binary:
            found[rel] = {"size": size, "source": str(path)}
        if len(found) > MAX_WORKFLOW_FILES:
            break
    return found


def safe_relative(path: str) -> bool:
    """Whether `path` (from a manifest) is a plain relative path."""
    parts = path.split("/")
    return not (
        not path
        or path.startswith("/")
        or "\\" in path
        or "\0" in path
        or any(p in ("", ".", "..") for p in parts)
    )


def write_files(manifest_doc: dict[str, Any], into: Path) -> None:
    """Write a request's `workspace` files under `into` (the workspace), after
    the checks a runner makes of anything it is sent: a plain relative path,
    text whose hash matches (a file that is not text is copied from its `source`),
    never through a link. For a runner that is civex
    itself or built on it."""
    import os

    for entry in manifest_doc.get("files") or []:
        rel = entry.get("path")
        if not isinstance(rel, str) or not safe_relative(rel):
            raise StepContractError(f"workspace file '{rel}' is malformed")
        binary = bool(entry.get("binary"))
        text = entry.get("text")
        if not binary:
            if not isinstance(text, str):
                raise StepContractError(f"workspace file '{rel}' is malformed")
            if hashlib.sha256(text.encode("utf-8")).hexdigest() != entry.get("sha256"):
                raise StepContractError(
                    f"workspace file '{rel}' arrived damaged (its hash doesn't match)"
                )
        target = into.joinpath(*rel.split("/"))
        cur = into
        for part in rel.split("/")[:-1]:
            cur = cur / part
            if cur.is_symlink():
                raise StepContractError(f"workspace path '{rel}' goes through a link")
            cur.mkdir(exist_ok=True)
        if target.is_symlink():
            raise StepContractError(f"workspace file '{rel}' is a link")
        if binary:
            _copy_binary(entry, rel, target)
            continue
        assert isinstance(text, str)
        fd = os.open(
            target,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _NO_FOLLOW | _BINARY,
            0o755 if text.startswith("#!") else 0o644,
        )
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))


# Not every platform has these (Windows has no O_NOFOLLOW; it needs O_BINARY so bytes are not
# rewritten). Links are refused by the checks before each open, so 0 loses nothing.
_NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)
_BINARY = getattr(os, "O_BINARY", 0)


def _copy_binary(entry: dict[str, Any], rel: str, target: Path) -> None:
    """A file that is not text, copied (a chunk at a time) from the `source` on this
    machine the manifest names. A runner on another machine fetches the bytes by
    `sha256` itself; this one has no way to."""
    import os
    import shutil

    source = entry.get("source")
    if not isinstance(source, str):
        raise StepContractError(
            f"workspace file '{rel}' is a binary file this runner can't fetch: "
            "it has no path on this machine"
        )
    src = Path(source)
    if src.is_symlink() or not src.is_file():
        raise StepContractError(f"workspace file '{rel}' is gone from the folder")
    fd = os.open(
        target,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _NO_FOLLOW | _BINARY,
        0o755 if os.access(src, os.X_OK) else 0o644,
    )
    with src.open("rb") as r, os.fdopen(fd, "wb") as w:
        shutil.copyfileobj(r, w, 1024 * 1024)
