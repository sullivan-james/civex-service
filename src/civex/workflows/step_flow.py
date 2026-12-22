"""What each step of a run took in and gave, small enough for a host to keep a
while and show on the run's page (`KeepsStepFlow`).

A step's `inputs` are the ports it got and its `outputs` what it said and the
ports it gave: a port is its kind, hash and size (`ports.summary`), never its
content. Values are kept whole while the step fits its budget
(`FLOW_STEP_BYTES`), else cut ever shorter (`clipped` "values") and at last
only the names of what it got and gave (`clipped` "names"). `mask` (the host's
own, say its secrets' masking) is applied to every text, key and number (as its
JSON text) before it is cut, so a cut never splits what it would have hidden.
Its `provenance` (what it looked up, and with what) is masked the same way and
has a budget of its own.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from civex.domain.file_refs import UNKNOWN_MEDIA_TYPE, media_type

__all__ = [
    "FLOW_STEP_BYTES",
    "FLOW_VALUE_CHARS",
    "FLOW_VALUE_ITEMS",
    "step_flow",
]

# The tightest cut (the last tried before names only): of one text value, and
# of one list or the keys of one object.
FLOW_VALUE_CHARS = 500
FLOW_VALUE_ITEMS = 20
FLOW_STEP_BYTES = 64_000  # of one step's preview, as JSON
# (text chars, items, depth) tried in turn, the loosest first, until the step
# fits its budget.
_CUTS = (
    (4_000, 1_000, 12),
    (FLOW_VALUE_CHARS, 100, 10),
    (FLOW_VALUE_CHARS, FLOW_VALUE_ITEMS, 8),
)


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


def _looked_up(
    kept: dict[str, Any], mask: Callable[[str], str] | None
) -> dict[str, Any] | None:
    """A step's provenance, with as many of its lookups as fit its budget and
    the rest counted."""
    for cut in _CUTS:
        shown, _ = _clip(kept, mask, cut)
        left = len(kept.get("lookups") or []) - len(shown.get("lookups") or [])
        if left:
            shown["more_lookups"] = left + (kept.get("more_lookups") or 0)
        if len(json.dumps(shown, default=str)) <= FLOW_STEP_BYTES:
            return shown
    return None


def step_flow(
    step_executions: list[dict[str, Any]] | None,
    mask: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """A finished civex run's `step_executions`, each as `{step_id, plugin,
    status, duration_seconds, error, inputs, outputs, clipped, provenance}`:
    values whole
    while the step fits its budget, else cut shorter (`clipped` "values"), and
    past the tightest cut only the names (`clipped` "names", "more not
    kept")."""
    out: list[dict[str, Any]] = []
    for x in step_executions or []:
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
            if len(json.dumps(one, default=str)) <= FLOW_STEP_BYTES:
                break
        else:
            one["inputs"] = _names(one["inputs"]) or {}
            one["outputs"] = _names(one["outputs"])
            one["clipped"] = "names"
            if len(json.dumps(one, default=str)) > FLOW_STEP_BYTES:
                one["inputs"], one["outputs"], one["error"] = {}, None, None
        one["provenance"] = _looked_up(x.get("provenance") or {}, mask) or None
        out.append(one)
    return out
