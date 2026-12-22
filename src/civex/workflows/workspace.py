"""A workflow's own files, checked out for each of its steps.

The files under `_civex/steps/<workflow>/` (helpers, scripts, config) are put in
the step's working directory, with the `steps/<workflow>/` prefix taken off,
beside `in/` and `out/`. This module says which files those are, as the
`inputs` of the step's task document (`workflows.contract`); whoever runs the
step puts them there like any other input. A shared step's folder
(`steps/<name>/`) is read the same way.
"""

from __future__ import annotations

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
from civex.workflows.ports import PortStore


def checked_out(
    name: str | None,
    files: Mapping[str, str],
    binaries: Mapping[str, Mapping[str, Any]],
    store: PortStore,
) -> tuple[list[dict[str, Any]], list[str]]:
    """The files of the folder `name` as a task's `inputs` (`workflows.contract`),
    their bytes kept in `store`, and the paths left out: `in/` and `out/` are
    the step's ports. `files` ({path under `_civex/`: text}) and `binaries`
    ({path: {size, sha256?, source?}}) are the folder's; a binary with no
    `source` here is fetched by its hash when it is asked for."""
    prefix = workflow_folder(name) if name else None
    if prefix is None:
        return [], []
    text = {p: t.encode("utf-8") for p, t in files.items() if p.startswith(prefix)}
    other = {p: b for p, b in binaries.items() if p.startswith(prefix)}
    if len(text) + len(other) > MAX_WORKFLOW_FILES:
        raise StepContractError(
            f"the workflow's folder holds {len(text) + len(other)} files: the most "
            f"is {MAX_WORKFLOW_FILES}"
        )
    size = sum(map(len, text.values()))
    if size > MAX_WORKFLOW_BYTES:
        raise StepContractError(
            f"the workflow's files are {size // 1024} KB: the most is "
            f"{MAX_WORKFLOW_BYTES // 1024} KB"
        )
    out: list[dict[str, Any]] = []
    left: list[str] = []
    for path in sorted([*text, *other]):
        rel = path[len(prefix) :]
        if rel.split("/")[0] in ("in", "out"):
            left.append(rel)
            continue
        if path in text:
            data = text[path]
            sha, n, runs = store.put_bytes(data), len(data), data.startswith(b"#!")
        else:
            info = other[path]
            source: str | None = info.get("source")
            sha = store.put_file(Path(source)) if source else str(info["sha256"])
            n, runs = (
                int(info["size"]),
                source is not None and os.access(source, os.X_OK),
            )
        out.append(
            {
                "path": rel,
                "sha256": sha,
                "size": n,
                **({"executable": True} if runs else {}),
            }
        )
    return out, left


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
            break  # `checked_out` says it is too many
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
