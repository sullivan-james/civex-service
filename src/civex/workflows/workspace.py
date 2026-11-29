"""A workflow's own files, checked out for each of its steps.

The files under `_civex/steps/<workflow>/` (helpers, scripts, `requirements.txt`,
config) are the workflow's workspace: before a step runs they are placed in its
working directory (`$CIVEX_WORKSPACE`, the step's cwd), with the
`steps/<workflow>/` prefix taken off, as a tree the step may read and write. A
script a step names outside that folder (`steps/clean.py`, shared by several
workflows) is not part of the workspace; it is placed at its own path under it.

This module is the manifest: what is checked out, as the request carries it.
Whoever runs the step (`StepRunner`) writes the files; civex decides which
files and where.

The request's `workspace` is `{"files": [{path, sha256, text}], "script":
<path of the step's own script in the workspace, or null>}`. Text files only
(the library holds text).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from civex.domain.exceptions import PluginContractError
from civex.domain.library import (
    MAX_WORKFLOW_BYTES,
    MAX_WORKFLOW_FILES,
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
    workflow: str | None, files: Mapping[str, str], script: str | None = None
) -> dict[str, Any]:
    """The request's `workspace` for a step: `files` ({path under `_civex/`:
    text}, those of the workflow's folder) as `{path, sha256, text}` sorted by
    path, and `script` (the step's own script path, if any) as it is placed."""
    prefix = workflow_folder(workflow) if workflow else None
    own = {p: t for p, t in files.items() if prefix and p.startswith(prefix)}
    if len(own) > MAX_WORKFLOW_FILES:
        raise PluginContractError(
            f"the workflow's folder holds {len(own)} files: the most is "
            f"{MAX_WORKFLOW_FILES}"
        )
    size = sum(len(t.encode("utf-8")) for t in own.values())
    if size > MAX_WORKFLOW_BYTES:
        raise PluginContractError(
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
    return {
        "files": listed,
        "script": placed_path(workflow, script) if script else None,
    }


def read_folder(civex_dir: Path, workflow: str) -> dict[str, str]:
    """The text files of a workflow's folder on this machine, `{path under
    _civex: text}`. Files that aren't UTF-8 text, hidden files and links are
    left out (a link could name anything on the machine)."""
    base = civex_dir.resolve()
    prefix = workflow_folder(workflow)
    root = (base / prefix).resolve()
    if not root.is_dir() or not root.is_relative_to(base):
        return {}
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if (
            any(part.startswith(".") for part in rel.parts)
            or path.is_symlink()
            or not path.is_file()
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found[prefix + rel.as_posix()] = text
        if len(found) > MAX_WORKFLOW_FILES:
            break  # `manifest` says it is too many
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
    text whose hash matches, never through a link. For a runner that is civex
    itself or built on it."""
    import os

    for entry in manifest_doc.get("files") or []:
        rel, text = entry.get("path"), entry.get("text")
        if (
            not isinstance(rel, str)
            or not isinstance(text, str)
            or not safe_relative(rel)
        ):
            raise PluginContractError(f"workspace file '{rel}' is malformed")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != entry.get("sha256"):
            raise PluginContractError(
                f"workspace file '{rel}' arrived damaged (its hash doesn't match)"
            )
        target = into.joinpath(*rel.split("/"))
        cur = into
        for part in rel.split("/")[:-1]:
            cur = cur / part
            if cur.is_symlink():
                raise PluginContractError(f"workspace path '{rel}' goes through a link")
            cur.mkdir(exist_ok=True)
        if target.is_symlink():
            raise PluginContractError(f"workspace file '{rel}' is a link")
        fd = os.open(
            target,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
            0o755 if text.startswith("#!") else 0o644,
        )
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
