"""Why a saving step left rows or files out, grouped by reason.

A step that saves records (`civex.save_records`) reports each row or file it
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

    def add(self, reason: str, example: str) -> None:
        group = self._groups.setdefault(
            reason, {"reason": reason, "count": 0, "examples": []}
        )
        group["count"] += 1
        if len(group["examples"]) < EXAMPLES:
            group["examples"].append(example)

    def add_row(self, line: str) -> None:
        """A "Row 3: number: 'x' is not a whole number" line: grouped by what
        follows the row with the quoted values taken out, so rows that fail
        the same way are one reason ("number: … is not a whole number", e.g.
        "row 3 ('x')")."""
        head, sep, reason = str(line).partition(": ")
        if not (sep and reason and head.lower().startswith("row ")):
            self.add(str(line), "")
            return
        values = _QUOTED.findall(reason)
        example = head.lower() + (f" ({', '.join(values)})" if values else "")
        self.add(_QUOTED.sub("…", reason), example)

    def __len__(self) -> int:
        return sum(g["count"] for g in self._groups.values())

    def to_list(self) -> list[dict[str, Any]]:
        return [dict(g, examples=list(g["examples"])) for g in self._groups.values()]


def from_row_reasons(rows: list[str]) -> list[dict[str, Any]]:
    """`skipped_rows` lines ("Row 3: no number to match it by") grouped by
    what follows the row; a line without a row number is its own reason."""
    out = NotSaved()
    for text in rows:
        out.add_row(text)
    return out.to_list()


def groups_of(outputs: dict[str, Any]) -> list[dict[str, Any]]:
    """A step's reasons, grouped: its own `not_saved` when it gives one, else
    worked out from the lists older steps leave (`skipped_rows`, `unmatched`,
    `ambiguous`)."""
    given = outputs.get("not_saved")
    if isinstance(given, list) and given:
        return [g for g in given if isinstance(g, dict) and g.get("reason")]
    groups = from_row_reasons(list(outputs.get("skipped_rows") or []))
    for name, reason in (
        ("unmatched", "no key in its name"),
        ("ambiguous", "another file has the same key"),
    ):
        items = [str(x) for x in outputs.get(name) or []]
        if items:
            groups.append(
                {"reason": reason, "count": len(items), "examples": items[:EXAMPLES]}
            )
    return groups


def unit_of(outputs: dict[str, Any]) -> str:
    """ "file" for a step that saved files, else "row"."""
    if "unmatched" in outputs or "not_for_step" in outputs:
        return "file"
    return "row"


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
    groups = groups_of(outputs)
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


def with_skip_warning(outputs: dict[str, Any]) -> dict[str, Any]:
    """A step that skipped rows is never a silent success: its outputs gain a
    warning naming how many and why, once per reason ("8 files not saved: no
    name matched `...` · e.g. a.wav (and 7 more)")."""
    message = summary(outputs)
    if message is None:
        return outputs
    note = {"level": "warn", "message": message}
    return {**outputs, "warnings": [*(outputs.get("warnings") or []), note]}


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
