"""What each step of a run took in and gave on one record, small enough for a
host to keep a while and show on the run's page (`KeepsStepFlow`).

Values are cut short, files become their name, size and type (never bytes),
and a step whose preview is still too big keeps only the names of what it got
and gave. `mask` (the host's own, say its secrets' masking) is applied to every
text, key and number (as its JSON text) before it is cut, so a cut never splits
what it would have hidden.
"""

from __future__ import annotations

import json
import mimetypes
from collections.abc import Callable
from typing import Any

__all__ = [
    "FLOW_STEP_BYTES",
    "FLOW_VALUE_CHARS",
    "FLOW_VALUE_ITEMS",
    "step_flow",
]

FLOW_VALUE_CHARS = 500  # of one text value
FLOW_VALUE_ITEMS = 20  # of one list, or the keys of one object
FLOW_STEP_BYTES = 16_000  # of one step's preview, as JSON
_DEPTH = 6


def _file(value: dict[str, Any], mask: Callable[[str], str] | None) -> dict[str, Any]:
    name = str(value.get("filename") or "")
    kind = value.get("format") or value.get("mime") or mimetypes.guess_type(name)[0]
    shown = mask(name) if mask else name
    out: dict[str, Any] = {"file": shown[:FLOW_VALUE_CHARS]}
    if isinstance(value.get("size"), int):
        out["size"] = value["size"]
    if kind:
        out["type"] = str(kind)
    return out


def _clip(
    value: Any, mask: Callable[[str], str] | None, depth: int = 0
) -> tuple[Any, bool]:
    if isinstance(value, str):
        text = mask(value) if mask else value
        if len(text) > FLOW_VALUE_CHARS:
            return text[:FLOW_VALUE_CHARS], True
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
                return shown[:FLOW_VALUE_CHARS], False
        return value, False
    if depth >= _DEPTH:
        return "…", True
    if isinstance(value, dict):
        if "sha256" in value and "filename" in value:
            return _file(value, mask), False
        out: dict[str, Any] = {}
        cut = len(value) > FLOW_VALUE_ITEMS
        for k, v in list(value.items())[:FLOW_VALUE_ITEMS]:
            v, c = _clip(v, mask, depth + 1)
            key = mask(str(k)) if mask else str(k)
            out[key] = v
            cut = cut or c
        return out, cut
    if isinstance(value, (list, tuple)):
        items = []
        cut = len(value) > FLOW_VALUE_ITEMS
        for v in list(value)[:FLOW_VALUE_ITEMS]:
            v, c = _clip(v, mask, depth + 1)
            items.append(v)
            cut = cut or c
        return items, cut
    return _clip(str(value), mask, depth)


def _names(value: Any) -> Any:
    return (
        {k: "…" for k in list(value)[:FLOW_VALUE_ITEMS]}
        if isinstance(value, dict)
        else None
    )


def step_flow(
    step_executions: list[dict[str, Any]] | None,
    mask: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    """One record's steps (a finished civex run's `step_executions`), each as
    `{step_id, plugin, status, duration_seconds, error, inputs, outputs,
    clipped}` with values cut (`FLOW_VALUE_CHARS`, `FLOW_VALUE_ITEMS`) and at
    most `FLOW_STEP_BYTES` a step; past that only the names are kept and
    `clipped` is "names" ("more not kept")."""
    out: list[dict[str, Any]] = []
    for x in step_executions or []:
        inputs, cut_in = _clip(x.get("inputs") or {}, mask)
        outputs, cut_out = _clip(x.get("outputs"), mask)
        error = x.get("error")
        if isinstance(error, str):
            error, _ = _clip(error, mask)
        one: dict[str, Any] = {
            "step_id": str(x.get("step_id") or ""),
            "plugin": str(x.get("plugin") or ""),
            "status": str(x.get("status") or ""),
            "duration_seconds": float(x.get("duration_seconds") or 0.0),
            "error": error,
            "inputs": inputs,
            "outputs": outputs,
            "clipped": "values" if cut_in or cut_out else None,
        }
        if len(json.dumps(one, default=str)) > FLOW_STEP_BYTES:
            one["inputs"] = _names(inputs) or {}
            one["outputs"] = _names(outputs)
            one["clipped"] = "names"
            if len(json.dumps(one, default=str)) > FLOW_STEP_BYTES:
                one["inputs"], one["outputs"], one["error"] = {}, None, None
        out.append(one)
    return out
