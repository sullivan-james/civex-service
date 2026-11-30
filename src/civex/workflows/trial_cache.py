"""What the last Try of a workflow on a record gave, kept for "run this step".

Running one step needs the outputs of the steps before it. The last Try has
them: they are kept here, in memory, a few at a time and small, and are
dropped (not served) when anything they depend on changes: the workflow
outside the steps, the step itself or any step before it, the step scripts
being edited, or the record. A Try that runs again replaces them.

By default they are kept in this process's memory (and a temporary folder for
files). A host whose requests are answered by several processes gives the project
a private shared folder (`Project.trial_cache_dir`): the same entries, with the
same bounds and eviction, are then kept there as files, so a Try in one process
is seen by "run this step" or a terminal in another. Last writer wins; a reader
that finds an entry half gone treats it as not kept.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from typing import Any

MAX_ENTRIES = 8  # (workflow, record) pairs kept
MAX_ENTRY_BYTES = 1_000_000  # of JSON, all the steps of one pair
MAX_FILE_BYTES = 50_000_000  # of the files a step gave (sets), each remember
MAX_FOLDERS = 6  # file folders one pair may hold before it is dropped

_lock = Lock()
_root: Path | None = None  # where kept files live; made when first needed
_folders: dict[tuple[str, str], list[Path]] = {}
# When each kept step ran (by key and step id), and the inputs a person made up
# in place of an earlier step's output (by key and `step.output`): held with the
# entry, so a different sample has its own.
_stamps: dict[tuple[str, str], dict[str, float]] = {}
_stand_ins: dict[tuple[str, str], dict[str, Any]] = {}
MAX_STAND_IN_BYTES = 200_000


def set_stand_in(key: tuple[str, str], ref: str, value: Any | None) -> None:
    """Use `value` for `ref` (`step.output`) in this sample's step runs; None
    removes it. Small, and kept with the cache, never with the workflow."""
    if value is not None and len(json.dumps(value, default=str)) > MAX_STAND_IN_BYTES:
        raise ValueError(f"a sample input is at most {MAX_STAND_IN_BYTES // 1000} KB")
    with _lock:
        held = _stand_ins.setdefault(key, {})
        if value is None:
            held.pop(ref, None)
        else:
            held[ref] = value
        while len(_stand_ins) > MAX_ENTRIES:
            _stand_ins.pop(next(iter(_stand_ins)))


def stand_ins(key: tuple[str, str]) -> dict[str, Any]:
    with _lock:
        return dict(_stand_ins.get(key, {}))


def status(key: tuple[str, str], wf: Any, fps: list[str]) -> dict[str, dict[str, Any]]:
    """Where each step stands for this sample: `ran` (kept and still good, with
    when), `stale` (kept, but it or a step before it changed since), `new`."""
    with _lock:
        held = _entries.get(key, {})
        stamps = _stamps.get(key, {})
        out: dict[str, dict[str, Any]] = {}
        for s, fp in zip(wf.steps, fps):
            if s.id not in held:
                out[s.id] = {"state": "new", "at": None}
            else:
                out[s.id] = {
                    "state": "ran" if held[s.id][0] == fp else "stale",
                    "at": stamps.get(s.id),
                }
        return out


_stores: set[Path] = set()  # shared folders used by this process


def kept_roots() -> list[Path]:
    """The folders the files of kept outputs are in (places a step may be given
    files from, as a run's own `sets/` is): this process's, and any shared one."""
    return [r for r in (_root, *_stores) if r is not None]


def _is_set(v: Any) -> bool:
    return (
        isinstance(v, list)
        and bool(v)
        and all(isinstance(x, dict) and set(x) == {"name", "path"} for x in v)
    )


def _free(key: tuple[str, str]) -> None:
    for folder in _folders.pop(key, []):
        shutil.rmtree(folder, ignore_errors=True)


def _keep_files(
    outputs: dict[str, Any], dest_root: Path
) -> tuple[dict[str, Any], Path | None] | None:
    """`outputs` with each set of files copied into a new folder under
    `dest_root` (so they outlive the run), or None when they are over
    `MAX_FILE_BYTES`."""
    sets = {k: v for k, v in outputs.items() if _is_set(v)}
    if not sets:
        return outputs, None
    size = sum(
        Path(f["path"]).stat().st_size
        for v in sets.values()
        for f in v
        if Path(f["path"]).is_file()
    )
    if size > MAX_FILE_BYTES:
        return None
    dest_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=dest_root))
    kept = dict(outputs)
    for name, files in sets.items():
        sub = folder / name
        sub.mkdir()
        moved = []
        for n, f in enumerate(files):
            src = Path(f["path"])
            if not src.is_file() or src.is_symlink():
                continue
            target = sub / f"{n}-{f['name']}"
            shutil.copyfile(src, target)
            moved.append({"name": f["name"], "path": str(target)})
        kept[name] = moved
    return kept, folder


_entries: OrderedDict[tuple[str, str], dict[str, tuple[str, dict[str, Any]]]] = (
    OrderedDict()
)


def fingerprints(wf: Any, record: Any, scripts: dict[str, str] | None) -> list[str]:
    """For each step of `wf`, in order, a hash of everything its outputs depend
    on: the workflow outside its steps, the record, the scripts, and this step
    and every one before it."""
    base = hashlib.sha256(
        json.dumps(
            [
                wf.model_dump_json(exclude={"steps"}, by_alias=True),
                str(record.id),
                record.updated_at.isoformat(),
                scripts or {},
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


def _usable(outputs: dict[str, Any]) -> bool:
    """Outputs that still mean something later: a table kept in a scratch file
    of the run is gone with it."""
    return not any(
        isinstance(v, dict) and v.get("encoding") == "ndjson_path"
        for v in outputs.values()
    )


# -- a shared folder (`Project.trial_cache_dir`) --------------------------------


def _entry_dir(store: Path, key: tuple[str, str]) -> Path:
    return store / hashlib.sha256("\0".join(key).encode()).hexdigest()[:32]


def _files_present(held: dict[str, tuple[str, dict[str, Any]]]) -> bool:
    return all(
        Path(f["path"]).is_file()
        for _, outputs in held.values()
        for v in outputs.values()
        if _is_set(v)
        for f in v
    )


def _load(store: Path, key: tuple[str, str]) -> dict[str, tuple[str, dict[str, Any]]]:
    """What the shared folder holds for `key`: only entries whose files are all
    still there (another process may be freeing them), and marked as used."""
    _stores.add(store)
    data = _entry_dir(store, key) / "data.json"
    try:
        raw = json.loads(data.read_text("utf-8"))
        held = {sid: (str(fp), outputs) for sid, (fp, outputs) in raw.items()}
    except (OSError, ValueError, TypeError):
        return {}
    if not _files_present(held):
        return {}
    try:
        os.utime(data)
    except OSError:
        pass
    return held


def _save(
    store: Path,
    key: tuple[str, str],
    held: dict[str, tuple[str, dict[str, Any]]],
    keep_folders: set[Path],
) -> None:
    """Write `held` as the entry for `key` (atomically), free the files folders of
    this entry that it no longer names, and drop the oldest entries beyond
    `MAX_ENTRIES`."""
    _stores.add(store)
    folder = _entry_dir(store, key)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"data.{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_text(json.dumps(held, default=str), "utf-8")
    os.replace(tmp, folder / "data.json")
    named = {
        Path(f["path"]).parent.parent
        for _, o in held.values()
        for v in o.values()
        if _is_set(v)
        for f in v
    }
    for sub in (folder / "files").glob("*") if (folder / "files").is_dir() else []:
        if sub not in named and sub not in keep_folders:
            shutil.rmtree(sub, ignore_errors=True)
    entries = sorted(
        (d for d in store.iterdir() if (d / "data.json").is_file()),
        key=lambda d: (d / "data.json").stat().st_mtime,
    )
    for old in entries[: max(0, len(entries) - MAX_ENTRIES)]:
        shutil.rmtree(old, ignore_errors=True)


def _drop(store: Path, key: tuple[str, str]) -> None:
    shutil.rmtree(_entry_dir(store, key), ignore_errors=True)


def seed(
    key: tuple[str, str],
    wf: Any,
    fps: list[str],
    only: str | None = None,
    store: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """The kept outputs of the steps before `only` (all of them when None) that
    are still good."""
    ids = [s.id for s in wf.steps]
    before = ids if only is None else (ids[: ids.index(only)] if only in ids else [])
    if store is not None:
        held = _load(Path(store), key)
    else:
        with _lock:
            held = _entries.get(key)  # type: ignore[assignment]
            if held is None and key not in _stand_ins:
                return {}
            held = held or {}
            if key in _entries:
                _entries.move_to_end(key)
    got = {
        sid: held[sid][1]
        for sid, fp in zip(before, fps)
        if sid in held and held[sid][0] == fp
    }
    # What a person made up stands in for an earlier step's output.
    with _lock:
        made = dict(_stand_ins.get(key, {}))
    for ref, value in made.items():
        src, _, name = ref.partition(".")
        if src in before:
            got[src] = {**got.get(src, {}), name: value}
    return got


def remember(
    key: tuple[str, str],
    fps: list[str],
    wf: Any,
    steps: list[dict[str, Any]],
    *,
    keep: bool = False,
    store: Path | None = None,
) -> None:
    """Keep what `steps` (a run's step records) gave. `keep`: add to what is
    held (one step run), else replace it (a whole Try)."""
    by_id = dict(zip((s.id for s in wf.steps), fps))
    got: dict[str, tuple[str, dict[str, Any]]] = {}
    new_folders: list[Path] = []
    for e in steps:
        if not (
            e.get("status") == "success"
            and e.get("outputs") is not None
            and e["step_id"] in by_id
            and _usable(e["outputs"])
        ):
            continue
        dest = (
            _entry_dir(Path(store), key) / "files"
            if store is not None
            else _memory_root()
        )
        kept = _keep_files(e["outputs"], dest)
        if kept is None:
            continue
        got[e["step_id"]] = (by_id[e["step_id"]], kept[0])
        if kept[1] is not None:
            new_folders.append(kept[1])
    if store is not None:
        root = Path(store)
        held = dict(_load(root, key)) if keep else {}
        held = {sid: v for sid, v in held.items() if by_id.get(sid) == v[0]}
        held.update(got)
        if (
            len(json.dumps(held, default=str)) > MAX_ENTRY_BYTES
            or len(new_folders) > MAX_FOLDERS
        ):
            _drop(root, key)
            return
        _save(root, key, held, set(new_folders))
        return
    with _lock:
        now = time.time()
        stamps = dict(_stamps.get(key, {})) if keep else {}
        stamps.update({sid: now for sid in got})
        _stamps[key] = stamps
        held = dict(_entries.get(key, {})) if keep else {}
        held = {sid: v for sid, v in held.items() if by_id.get(sid) == v[0]}
        held.update(got)
        if not keep:
            _free(key)
        _folders.setdefault(key, []).extend(new_folders)
        if (
            len(json.dumps(held, default=str)) > MAX_ENTRY_BYTES
            or len(_folders.get(key, [])) > MAX_FOLDERS
        ):
            _entries.pop(key, None)
            _free(key)
            return
        _entries[key] = held
        _entries.move_to_end(key)
        while len(_entries) > MAX_ENTRIES:
            old, _ = _entries.popitem(last=False)
            _stamps.pop(old, None)
            _free(old)


def _memory_root() -> Path:
    global _root
    if _root is None:
        _root = Path(tempfile.mkdtemp(prefix="civex-trial-"))
    return _root
