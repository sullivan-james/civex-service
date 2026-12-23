"""Why a saving step left rows or files out, grouped by reason.

A step that saves records (`civex/save`) reports each row or file it
did not save once per reason (`not_saved`: `[{reason, count, examples}]`), so
a run's warning and its page can say which ones and why ("8 files not saved:
no name matched `page_(\\d+)`" and the eight names), not a bare count.
"""

from __future__ import annotations

import re
from typing import Any

#: Names kept per reason (all of them, up to this); the count stays exact.
EXAMPLES = 100
#: Reasons named in a warning; the rest are counted.
SHOWN_REASONS = 10
#: A quoted value in a row's reason ('x0'), kept as its example.
_QUOTED = re.compile(r"'[^']*'")


class NotSaved:
    """Rows or files left out, by reason, in the order first met."""

    def __init__(self) -> None:
        self._groups: dict[str, dict[str, Any]] = {}

    def add(self, reason: str, row: str, why: str | None = None) -> None:
        """`reason`, for `row` (a file's name, or "Row 3"). Quoted values in it
        are taken out, so rows that fail the same way are one reason
        ("number: … is not a whole number"), and kept with the example
        ("row 3 ('x')")."""
        example = row.lower() if row.startswith("Row ") else row
        values = _QUOTED.findall(why or reason) if row.startswith("Row ") else []
        if values and why == reason:
            example += f" ({', '.join(values)})"
            reason = _QUOTED.sub("…", reason)
        group = self._groups.setdefault(
            reason, {"reason": reason, "count": 0, "examples": []}
        )
        group["count"] += 1
        if len(group["examples"]) < EXAMPLES:
            group["examples"].append(example)

    def __len__(self) -> int:
        return sum(g["count"] for g in self._groups.values())

    def to_list(self) -> list[dict[str, Any]]:
        return [dict(g, examples=list(g["examples"])) for g in self._groups.values()]


def unit_of(outputs: dict[str, Any]) -> str:
    """What the step saved from: "row" or "file"."""
    return str(outputs.get("unit") or "row")


def _plural(n: int, unit: str) -> str:
    return f"{n:,} {unit}{'' if n == 1 else 's'}"


def group_line(group: dict[str, Any], alone: bool) -> str:
    """One reason and what it left out, one per line:
    "no name matched `x`:\n  a.jpg\n  b.jpg" (with "… and N more" past the
    names kept)."""
    count = int(group.get("count") or 0)
    examples = [e for e in group.get("examples") or [] if e]
    text = str(group["reason"])
    if not alone:
        text += f" ({count:,})"
    if examples:
        text += ":" + "".join(f"\n  {e}" for e in examples)
        if count > len(examples):
            text += f"\n  … and {count - len(examples):,} more"
    return text


def summary(outputs: dict[str, Any]) -> str | None:
    """The warning a step that left things out gets: how many, and why. None
    when it left nothing out."""
    n = outputs.get("skipped")
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        return None
    unit = unit_of(outputs)
    groups = outputs.get("not_saved") or []
    head = f"{_plural(n, unit)} not saved"
    if not groups:
        return f"{head}; the step gave no reason"
    shown = groups[:SHOWN_REASONS]
    alone = len(groups) == 1
    parts = [group_line(g, alone=alone) for g in shown]
    more = len(groups) - len(shown)
    tail = f"\nand {more} other reason{'' if more == 1 else 's'}" if more > 0 else ""
    if alone:
        return f"{head}: {parts[0]}{tail}"
    return f"{head}:\n" + "\n".join(parts) + tail


def is_saving(outputs: dict[str, Any] | None) -> bool:
    """Whether a step's outputs are a saving step's counts."""
    o = outputs or {}
    return all(
        isinstance(o.get(k), int) and not isinstance(o.get(k), bool)
        for k in ("created", "updated", "skipped")
    )


def saved_nothing(steps: list[dict[str, Any]]) -> dict[str, int] | None:
    """For a run's steps (each `{outputs: ...}`): when it has saving steps
    that were given something and none of them saved anything (made, changed
    or found already as given), the most any of them was given
    (`given`) and whether every one was passed over as not for that step
    (`passed_over`, 1 or 0). None otherwise: a run with no saving step,
    or one that saved, or found everything already saved, is not a problem."""
    saving = [s.get("outputs") or {} for s in steps if is_saving(s.get("outputs"))]
    if not saving:
        return None
    saved = sum(
        int(o.get("created") or 0)
        + int(o.get("updated") or 0)
        + int(o.get("unchanged") or 0)
        for o in saving
    )
    given = max(
        int(o.get("skipped") or 0) + int(o.get("not_for_step") or 0) for o in saving
    )
    if saved or not given:
        return None
    passed_over = all(not o.get("skipped") for o in saving)
    return {"given": given, "passed_over": int(passed_over)}


def with_nothing_saved(step_executions: list[dict[str, Any]]) -> None:
    """A run whose saving steps were given something and saved none of it is
    not a plain success: when no step said so already, the last saving step
    gains a warning saying nothing was saved."""
    nothing = saved_nothing(step_executions)
    if nothing is None or any(
        (x.get("outputs") or {}).get("warnings") for x in step_executions
    ):
        return
    n = nothing["given"]
    things = f"{n:,} file{'' if n == 1 else 's'}"
    message = (
        f"Nothing was saved: none of the {things} is of a type these steps take"
        if nothing["passed_over"]
        else "Nothing was saved"
    )
    last = next(x for x in reversed(step_executions) if is_saving(x.get("outputs")))
    outputs = dict(last.get("outputs") or {})
    outputs["warnings"] = [
        *(outputs.get("warnings") or []),
        {"level": "warn", "message": message},
    ]
    last["outputs"] = outputs
