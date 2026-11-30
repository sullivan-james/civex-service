"""What the last Try of a workflow on a record gave, kept for "run this step".

Running one step needs the outputs of the steps before it. The last Try has
them: they are kept here, in memory, a few at a time and small, and are
dropped (not served) when anything they depend on changes: the workflow
outside the steps, the step itself or any step before it, the step scripts
being edited, or the record. A Try that runs again replaces them.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from threading import Lock
from typing import Any

MAX_ENTRIES = 8  # (workflow, record) pairs kept
MAX_ENTRY_BYTES = 1_000_000  # of JSON, all the steps of one pair

_lock = Lock()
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


def seed(
    key: tuple[str, str], wf: Any, fps: list[str], only: str
) -> dict[str, dict[str, Any]]:
    """The kept outputs of the steps before `only` that are still good."""
    with _lock:
        held = _entries.get(key)
        if held is None:
            return {}
        _entries.move_to_end(key)
        ids = [s.id for s in wf.steps]
        before = ids[: ids.index(only)] if only in ids else []
        return {
            sid: held[sid][1]
            for sid, fp in zip(before, fps)
            if sid in held and held[sid][0] == fp
        }


def remember(
    key: tuple[str, str],
    fps: list[str],
    wf: Any,
    steps: list[dict[str, Any]],
    *,
    keep: bool = False,
) -> None:
    """Keep what `steps` (a run's step records) gave. `keep`: add to what is
    held (one step run), else replace it (a whole Try)."""
    by_id = dict(zip((s.id for s in wf.steps), fps))
    got = {
        e["step_id"]: (by_id[e["step_id"]], e["outputs"])
        for e in steps
        if e.get("status") == "success"
        and e.get("outputs") is not None
        and e["step_id"] in by_id
        and _usable(e["outputs"])
    }
    with _lock:
        held = dict(_entries.get(key, {})) if keep else {}
        held = {sid: v for sid, v in held.items() if by_id.get(sid) == v[0]}
        held.update(got)
        if len(json.dumps(held, default=str)) > MAX_ENTRY_BYTES:
            _entries.pop(key, None)
            return
        _entries[key] = held
        _entries.move_to_end(key)
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)
