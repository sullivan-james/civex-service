"""What each step of a run took in and gave on one record, small enough for a
host to keep a while and show on the run's page (`KeepsStepFlow`).

A step's `inputs` hold what it took from earlier steps (`inputs:`) and, under
`GIVEN_KEY`, what the run handed it (`given_of`): its records with their
fields, the file fields staged for it, the steps it took from and, for Save to
record, the changes it saved. Files become their name, size and type (never
bytes). Values are kept whole while the step fits its budget
(`FLOW_STEP_BYTES` a record it had, at most `FLOW_STEP_MAX_BYTES`), else cut
ever shorter (`clipped` "values") and at last only the names of what it got
and gave (`clipped` "names"). `mask` (the host's own, say its secrets'
masking) is applied to every text, key and number (as its JSON text) before it
is cut, so a cut never splits what it would have hidden.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from civex.domain.file_refs import UNKNOWN_MEDIA_TYPE, media_type

__all__ = [
    "FLOW_STEP_BYTES",
    "FLOW_STEP_MAX_BYTES",
    "FLOW_VALUE_CHARS",
    "FLOW_VALUE_ITEMS",
    "GIVEN_KEY",
    "GIVEN_RECORDS",
    "given_of",
    "narrow_to_record",
    "step_flow",
]

# The tightest cut (the last tried before names only): of one text value, and
# of one list or the keys of one object.
FLOW_VALUE_CHARS = 500
FLOW_VALUE_ITEMS = 20
FLOW_STEP_BYTES = 16_000  # of one step's preview, as JSON, per record it had
FLOW_STEP_MAX_BYTES = 400_000  # of one step's preview, however many records
# (text chars, items, depth) tried in turn, the loosest first, until the step
# fits its budget.
_CUTS = (
    (4_000, 1_000, 12),
    (FLOW_VALUE_CHARS, 100, 10),
    (FLOW_VALUE_CHARS, FLOW_VALUE_ITEMS, 8),
)

# Where a step's `inputs` keep what the run handed it (not a name an input can
# have: letters, digits and '_').
GIVEN_KEY = "civex:given"
GIVEN_RECORDS = 200  # records named in what a step was given


def _str_or_none(v: Any) -> str | None:
    return None if v is None else str(v)


def readable_given(step: dict[str, Any], can_read: Any) -> dict[str, Any]:
    """`step` without the records it was given or would change that the caller
    may not read (`can_read(collection_id)`; `can_read(None)`: anywhere, then
    nothing is left out). The counts still say how many there were."""
    if can_read(None):
        return step

    def ok(r: Any) -> bool:
        c = r.get("collection") if isinstance(r, dict) else None
        return bool(c) and bool(can_read(c))

    out = dict(step)
    inputs = step.get("inputs")
    given = inputs.get(GIVEN_KEY) if isinstance(inputs, dict) else None
    if isinstance(given, dict) and isinstance(given.get("records"), list):
        assert isinstance(inputs, dict)
        kept = [r for r in given["records"] if ok(r)]
        out["inputs"] = {**inputs, GIVEN_KEY: {**given, "records": kept}}
    outputs = step.get("outputs")
    updates = outputs.get("updates") if isinstance(outputs, dict) else None
    if isinstance(updates, dict) and isinstance(updates.get("kinds"), list):
        assert isinstance(outputs, dict)
        kinds = [
            {**k, "rows": [r for r in k.get("rows") or [] if ok(r)]}
            if isinstance(k, dict)
            else k
            for k in updates["kinds"]
        ]
        shown = {**updates, "kinds": kinds}
        shown.pop("preview", None)
        out["outputs"] = {**outputs, "updates": shown}
    return out


def given_of(
    records: list[Any] | None = None,
    *,
    files: list[str] | None = None,
    staged: bool = False,
    refs: dict[str, str] | None = None,
    proposals: list[Any] | None = None,
) -> dict[str, Any]:
    """What the run handed a step, for its page: `count` records and the first
    `GIVEN_RECORDS` as `{id, name, schema, fields}`; for a step that had files
    staged (`staged`), `files` the file fields staged (`files`, None: all) and
    `staged` how many files; `from` the earlier steps whose outputs it took
    (`refs`, its `inputs:`), as `{step: [output, ...]}`; for Save to record
    (`proposals`, what is pending) `changes`, a `{step, set, created, deleted,
    fields}` per step that proposed some, and `count` the records they touch."""
    out: dict[str, Any] = {}
    if proposals is not None:
        touched: set[str] = set()
        made = 0
        changes = []
        for p in proposals:
            touched |= set(p.set) | set(p.delete)
            made += len(p.create)
            changes.append(
                {
                    "step": str(p.step),
                    "set": len(p.set),
                    "created": len(p.create),
                    "deleted": len(p.delete),
                    "fields": sorted({k for f in p.set.values() for k in f})[:50],
                }
            )
        out["changes"] = changes
        out["count"] = len(touched) + made
    elif records:
        out["count"] = len(records)
        out["records"] = [
            {
                "id": str(r.id),
                "name": getattr(r, "natural_name", None),
                "schema": getattr(r, "schema_name", None),
                "collection": _str_or_none(getattr(r, "dataset_id", None)),
                "fields": dict(getattr(r, "data", None) or {}),
            }
            for r in records[:GIVEN_RECORDS]
        ]
        if staged:
            names: list[str] = []
            n = 0
            for r in records:
                for k, v in (getattr(r, "data", None) or {}).items():
                    if _is_file(v) and (files is None or k in files):
                        n += 1
                        if k not in names:
                            names.append(k)
            out["files"] = names if files is None else list(files)
            out["staged"] = n
    taken: dict[str, list[str]] = {}
    for ref in (refs or {}).values():
        if isinstance(ref, str) and "." in ref and not ref.startswith("__"):
            step, name = ref.split(".", 1)
            if name not in taken.setdefault(step, []):
                taken[step].append(name)
    if taken:
        out["from"] = taken
    return out


def _is_file(value: Any) -> bool:
    return isinstance(value, dict) and "sha256" in value and "filename" in value


def _file(value: dict[str, Any], mask: Callable[[str], str] | None) -> dict[str, Any]:
    name = str(value.get("filename") or "")
    stored = media_type(value)
    kind = (
        value.get("format")
        or value.get("mime")
        or (stored if stored != UNKNOWN_MEDIA_TYPE else None)
    )
    shown = mask(name) if mask else name
    out: dict[str, Any] = {"file": shown[:FLOW_VALUE_CHARS]}
    if isinstance(value.get("size"), int):
        out["size"] = value["size"]
    if kind:
        out["type"] = str(kind)
    return out


def _clip(
    value: Any,
    mask: Callable[[str], str] | None,
    cut: tuple[int, int, int] = _CUTS[-1],
    depth: int = 0,
) -> tuple[Any, bool]:
    chars, items, deepest = cut
    if isinstance(value, str):
        text = mask(value) if mask else value
        if len(text) > chars:
            return text[:chars], True
        return text, False
    if isinstance(value, bool) or value is None:
        return value, False
    if isinstance(value, (int, float)):
        # A secret that is all digits, given as a number (`{"pin": 12345678}`),
        # is masked as its text is: then it is shown as that masked text.
        if mask:
            text = json.dumps(value)
            shown = mask(text)
            if shown != text:
                return shown[:chars], False
        return value, False
    if depth >= deepest:
        return "…", True
    if isinstance(value, dict):
        if _is_file(value):
            return _file(value, mask), False
        out: dict[str, Any] = {}
        was_cut = len(value) > items
        for k, v in list(value.items())[:items]:
            v, c = _clip(v, mask, cut, depth + 1)
            key = mask(str(k)) if mask else str(k)
            out[key] = v
            was_cut = was_cut or c
        return out, was_cut
    if isinstance(value, (list, tuple)):
        kept = []
        was_cut = len(value) > items
        for v in list(value)[:items]:
            v, c = _clip(v, mask, cut, depth + 1)
            kept.append(v)
            was_cut = was_cut or c
        return kept, was_cut
    return _clip(str(value), mask, cut, depth)


def _names(value: Any) -> Any:
    return (
        {k: "…" for k in list(value)[:FLOW_VALUE_ITEMS]}
        if isinstance(value, dict)
        else None
    )


def _budget(inputs: Any) -> int:
    given = inputs.get(GIVEN_KEY) if isinstance(inputs, dict) else None
    n = given.get("count") if isinstance(given, dict) else None
    records = n if isinstance(n, int) and n > 0 else 1
    return min(FLOW_STEP_BYTES * records, FLOW_STEP_MAX_BYTES)


def step_flow(
    step_executions: list[dict[str, Any]] | None,
    mask: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """One record's steps (a finished civex run's `step_executions`; a run of
    many records keeps them all in one), each as `{step_id, plugin, status,
    duration_seconds, error, inputs, outputs, clipped}`: values whole while the
    step fits its budget (`FLOW_STEP_BYTES` a record it had, at most
    `FLOW_STEP_MAX_BYTES`), else cut shorter (`clipped` "values"), and past
    the tightest cut only the names (`clipped` "names", "more not kept")."""
    out: list[dict[str, Any]] = []
    for x in step_executions or []:
        budget = _budget(x.get("inputs"))
        one: dict[str, Any] = {}
        for cut in _CUTS:
            inputs, cut_in = _clip(x.get("inputs") or {}, mask, cut)
            outputs, cut_out = _clip(x.get("outputs"), mask, cut)
            error = x.get("error")
            if isinstance(error, str):
                error, _ = _clip(error, mask, cut)
            one = {
                "step_id": str(x.get("step_id") or ""),
                "plugin": str(x.get("plugin") or ""),
                "status": str(x.get("status") or ""),
                "duration_seconds": float(x.get("duration_seconds") or 0.0),
                "error": error,
                "inputs": inputs,
                "outputs": outputs,
                "clipped": "values" if cut_in or cut_out else None,
            }
            if len(json.dumps(one, default=str)) <= budget:
                break
        else:
            one["inputs"] = _names(one["inputs"]) or {}
            one["outputs"] = _names(one["outputs"])
            one["clipped"] = "names"
            if len(json.dumps(one, default=str)) > budget:
                one["inputs"], one["outputs"], one["error"] = {}, None, None
        out.append(one)
    return out


def narrow_to_record(step: dict[str, Any], record: str) -> dict[str, Any]:
    """A step kept for a run of many records (`step_flow`) as it was on one of
    them: what it was given and the changes it proposed on that record only.
    A record it created, or a value that names no record, stays."""
    one = dict(step)
    inputs: dict[str, Any] = one.get("inputs") or {}
    given = inputs.get(GIVEN_KEY) if isinstance(inputs, dict) else None
    if isinstance(given, dict) and isinstance(given.get("records"), list):
        mine = [r for r in given["records"] if (r or {}).get("id") == record]
        if mine:
            narrowed = {**given, "records": mine, "count": 1}
            if "staged" in narrowed:
                narrowed["staged"] = sum(
                    1
                    for k, v in (mine[0].get("fields") or {}).items()
                    if isinstance(v, dict) and "file" in v and k in given["files"]
                )
            one["inputs"] = {**inputs, GIVEN_KEY: narrowed}
    outputs: dict[str, Any] = one.get("outputs") or {}
    updates = outputs.get("updates") if isinstance(outputs, dict) else None
    if isinstance(updates, dict) and isinstance(updates.get("kinds"), list):
        kinds = []
        for k in updates["kinds"]:
            if not isinstance(k, dict) or not isinstance(k.get("rows"), list):
                continue
            rows = [r for r in k["rows"] if r.get("record") in (None, record)]
            if not rows:
                continue
            ops = [r.get("op") for r in rows]
            kinds.append(
                {
                    **k,
                    "rows": rows,
                    "created": ops.count("create"),
                    "updated": ops.count("update"),
                    "deleted": ops.count("delete"),
                    "files": sum(
                        1
                        for r in rows
                        for c in (r.get("values") or {}).values()
                        if isinstance(c, dict)
                        and isinstance(c.get("new"), dict)
                        and "file" in c["new"]
                    ),
                }
            )
        preview = [p for p in updates.get("preview") or [] if p.get("record") == record]
        one["outputs"] = {
            **outputs,
            "updates": {
                **updates,
                "kinds": kinds,
                "records": sum(k["updated"] for k in kinds),
                "created": sum(k["created"] for k in kinds),
                "deleted": sum(k["deleted"] for k in kinds),
                "preview": preview,
            },
        }
    return one
