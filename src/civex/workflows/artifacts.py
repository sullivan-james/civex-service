"""Artifacts: files a workflow job keeps with its run.

A step writes them with ``civex artifact upload NAME PATH...`` (or into
``$CIVEX_ARTIFACTS/NAME/``); `workflows.step_cli` defines the format, here is
how a host handles it. A runner leaves them under ``work/artifacts/<name>/``;
`keep` checks and copies each into a *store folder* as ``<name>/manifest.json``
(`step_cli.artifact_manifest`: name, size, each file's path, size and sha256)
and ``<name>/files/...``. A later job of the same run is given the store as
``in/_artifacts`` (`stage`), where ``civex artifact get`` reads it.

The run keeps its store in its run folder; what happens to it when the run
ends is the host's: this machine keeps it beside the run's record
(`local_root`), another host takes the folder and stores it its own way.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from civex.workflows.step_cli import (
    ARTIFACT_FILES,
    ARTIFACT_MANIFEST,
    ARTIFACTS_IN,
    artifact_files,
    artifact_manifest,
    valid_artifact_name,
)

__all__ = [
    "ARTIFACTS_FOLDER",
    "keep",
    "drop_local",
    "keep_for_run",
    "list_artifacts",
    "local_root",
    "open_zip",
    "stage",
]

#: A run's store under its run folder.
ARTIFACTS_FOLDER = "artifacts"


def local_root(civex_dir: Path, run_id: str) -> Path:
    """Where this machine keeps a run's artifacts: beside its job record."""
    return civex_dir / "run-artifacts" / run_id


def drop_local(civex_dir: Path, run_ids: list[Any]) -> None:
    """Remove the artifacts kept here for runs that are deleted."""
    for rid in run_ids:
        shutil.rmtree(local_root(civex_dir, str(rid)), ignore_errors=True)


def _copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dest)  # the same disk: no second copy
    except OSError:
        shutil.copyfile(src, dest)


def _write_manifest(folder: Path, manifest: dict[str, Any]) -> None:
    import json

    (folder / ARTIFACT_MANIFEST).write_text(
        json.dumps(manifest, separators=(",", ":")), encoding="utf-8"
    )


def keep(produced: Path, store: Path) -> list[dict[str, Any]]:
    """Move what a job left in `produced` (``<name>/...``) into `store`, one
    artifact per valid name, links and special files left out. An artifact of
    the same name already in `store` is replaced. Returns the manifests."""
    kept: list[dict[str, Any]] = []
    if produced.is_symlink() or not produced.is_dir():
        return kept
    for d in sorted(produced.iterdir()):
        if d.is_symlink() or not d.is_dir() or not valid_artifact_name(d.name):
            continue
        manifest = artifact_manifest(d.name, d)
        if not manifest["files"]:
            continue
        target = store / d.name
        shutil.rmtree(target, ignore_errors=True)
        for f in manifest["files"]:
            _copy(d / f["path"], target / ARTIFACT_FILES / f["path"])
        _write_manifest(target, manifest)
        kept.append(manifest)
    return kept


def list_artifacts(store: Path) -> list[dict[str, Any]]:
    """The manifests in `store`, by name."""
    import json

    out: list[dict[str, Any]] = []
    if not store.is_dir():
        return out
    for d in sorted(store.iterdir()):
        try:
            doc = json.loads((d / ARTIFACT_MANIFEST).read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and doc.get("name") == d.name:
            out.append(doc)
    return out


def stage(store: Path, work: Path) -> None:
    """Make the run's earlier artifacts readable to the next job: `store` is
    laid under ``work/in/_artifacts``."""
    if not store.is_dir() or not any(store.iterdir()):
        return
    dest = work / "in" / ARTIFACTS_IN
    for d in sorted(store.iterdir()):
        if d.is_dir() and not d.is_symlink():
            for f in artifact_files(d):
                _copy(f, dest / d.name / f.relative_to(d))


def keep_for_run(run_dir: Path, work: Path) -> list[dict[str, Any]]:
    """After a job: what it left in `work` goes into the run's store."""
    return keep(work / "artifacts", run_dir / ARTIFACTS_FOLDER)


def open_zip(store: Path, name: str) -> Path | None:
    """The artifact `name` of `store` as a zip in a temporary file (the caller
    removes it), its files under their paths; None when there is none."""
    if (
        not valid_artifact_name(name)
        or not (store / name / ARTIFACT_MANIFEST).is_file()
    ):
        return None
    files = store / name / ARTIFACT_FILES
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in artifact_files(files):
            z.write(f, f.relative_to(files).as_posix())
    return Path(tmp)
