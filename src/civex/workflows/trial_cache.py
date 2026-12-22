"""What the last Try of a workflow on a record gave, kept for "run this step".

Running one step needs the ports the steps before it gave. The last Try has
them: they are kept here, a few at a time and small, and are dropped (not
served) when anything they depend on changes: the workflow outside the steps,
the step itself or any step before it, the step scripts being edited, the
values it was started with, or the record. A Try that runs again replaces them.

An entry is a folder: `kept.json` (each step's ports) and `files/` (their
bytes by hash, a `ports.PortStore`). The folders are this process's own unless
the project gives a private one shared by the host's processes
(`Project.trial_cache_dir`), so a Try in one process is seen by "run this step"
or a terminal in another. Last writer wins; an entry found half gone is
treated as not kept.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid
from functools import cache
from pathlib import Path
from typing import Any

from civex.domain.crosswalk.frictionless import FileResource, Port
from civex.workflows.ports import PortStore

MAX_ENTRIES = 8  # (workflow, record) pairs kept
MAX_ENTRY_BYTES = 50_000_000  # of the files of one pair, all its steps

#: step id -> (fingerprint, when it ran, the ports it gave)
Held = dict[str, tuple[str, float, dict[str, Port]]]


@cache
def _own_root() -> Path:
    return Path(tempfile.mkdtemp(prefix="civex-trial-"))


def _entry(root: Path | None, key: tuple[str, str]) -> Path:
    name = hashlib.sha256("\0".join(key).encode()).hexdigest()[:32]
    return Path(root or _own_root()) / name


def fingerprints(
    wf: Any,
    record: Any,
    scripts: dict[str, str] | None,
    values: dict[str, Any] | None = None,
) -> list[str]:
    """For each step of `wf`, in order, a hash of everything its outputs depend
    on: the workflow outside its steps, the record, the scripts, the values it
    was started with (none given: the same as before there were any), and this
    step and every one before it."""
    base = hashlib.sha256(
        json.dumps(
            [
                wf.model_dump_json(exclude={"steps"}, by_alias=True),
                str(record.id),
                record.updated_at.isoformat(),
                scripts or {},
                *([values] if values else []),
            ],
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    out: list[str] = []
    for step in wf.steps:
        base = hashlib.sha256(
            (base + step.model_dump_json(by_alias=True)).encode()
        ).hexdigest()
        out.append(base)
    return out


def _port(raw: dict[str, Any]) -> Port:
    return Port(
        raw["name"],
        raw["kind"],
        raw["sha256"],
        tuple(FileResource(**f) for f in raw["files"]),
        tuple((c, t) for c, t in raw["types"]),
        FileResource(**raw["types_file"]) if raw["types_file"] else None,
    )


def _load(folder: Path) -> Held:
    """What is kept in `folder`, only when all its files are still there, and
    marked as used."""
    try:
        raw = json.loads((folder / "kept.json").read_text("utf-8"))
        held = {
            sid: (str(fp), float(at), {n: _port(p) for n, p in gave.items()})
            for sid, (fp, at, gave) in raw["steps"].items()
        }
        os.utime(folder / "kept.json")
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    files, project = PortStore(folder / "files"), set(raw["project"])
    return held if all(files.has(s) for s in _sizes(held).keys() - project) else {}


def _sizes(held: Held) -> dict[str, int]:
    return {
        f.sha256: f.size
        for _, _, gave in held.values()
        for port in gave.values()
        for f in port.all_files
    }


def status(
    key: tuple[str, str], wf: Any, fps: list[str], root: Path | None = None
) -> dict[str, dict[str, Any]]:
    """Where each step stands for this sample: `ran` (kept and still good, with
    when), `stale` (kept, but it or a step before it changed since), `new`."""
    held = _load(_entry(root, key))
    out: dict[str, dict[str, Any]] = {}
    for s, fp in zip(wf.steps, fps):
        kept, at, _ = held.get(s.id, (None, None, None))
        state = "new" if kept is None else "ran" if kept == fp else "stale"
        out[s.id] = {"state": state, "at": at}
    return out


def seed(
    key: tuple[str, str],
    wf: Any,
    fps: list[str],
    store: PortStore,
    only: str | None = None,
    root: Path | None = None,
) -> dict[str, dict[str, Port]]:
    """The ports kept from the steps before `only` (all of them when None) that
    are still good, their files put in `store`."""
    ids = [s.id for s in wf.steps]
    before = ids if only is None else (ids[: ids.index(only)] if only in ids else [])
    folder = _entry(root, key)
    held = _load(folder)
    good = {
        sid: held[sid]
        for sid, fp in zip(before, fps)
        if sid in held and held[sid][0] == fp
    }
    try:
        for sha in _sizes(good):
            if (folder / "files" / sha).is_file():  # else the project's own
                store.put_file(folder / "files" / sha, sha)
    except OSError:  # freed meanwhile by another process
        return {}
    return {sid: gave for sid, (_, _, gave) in good.items()}


def remember(
    key: tuple[str, str],
    wf: Any,
    fps: list[str],
    store: PortStore,
    gave: dict[str, dict[str, Port]],
    *,
    keep: bool = False,
    root: Path | None = None,
) -> None:
    """Keep what the steps that ran `gave` (step id -> ports, in `store`).
    `keep`: add to what is held (one step run), else replace it (a whole Try).
    A step whose files don't fit any more is not kept. A project's file no step
    read (one Records only named) is not copied: it is read again when asked."""
    by_id = dict(zip((s.id for s in wf.steps), fps))
    folder = _entry(root, key)
    held: Held = {}
    if keep:
        held = {s: v for s, v in _load(folder).items() if by_id.get(s) == v[0]}
    now, files = time.time(), PortStore(folder / "files")

    def ours(h: Held) -> dict[str, int]:
        return {s: n for s, n in _sizes(h).items() if store.has(s) or files.has(s)}

    for sid, ports in gave.items():
        entry = (by_id[sid], now, ports)
        if sum(ours({**held, sid: entry}).values()) <= MAX_ENTRY_BYTES:
            held[sid] = entry
    wanted = ours(held)
    folder.mkdir(parents=True, exist_ok=True)
    for sha in wanted:
        if store.has(sha):
            files.put_file(store.path(sha), sha)
    tmp = folder / f"kept.{uuid.uuid4().hex[:8]}.tmp"
    steps = {
        sid: [fp, at, {n: dataclasses.asdict(p) for n, p in ports.items()}]
        for sid, (fp, at, ports) in held.items()
    }
    project = sorted(_sizes(held).keys() - wanted.keys())
    tmp.write_text(json.dumps({"steps": steps, "project": project}), "utf-8")
    os.replace(tmp, folder / "kept.json")
    if files.root.is_dir():
        for f in files.root.iterdir():
            if f.name not in wanted:
                f.unlink(missing_ok=True)
    entries = sorted(
        folder.parent.glob("*/kept.json"),
        key=lambda f: f.stat().st_mtime if f.exists() else 0,
    )
    for old in entries[: max(0, len(entries) - MAX_ENTRIES)]:
        shutil.rmtree(old.parent, ignore_errors=True)
