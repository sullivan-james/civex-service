"""How much a step got, saved, left out and gave on one record, as names and
counts: what a host's run page adds up into each step's card (`run_stories`).

Where the host keeps each step's flow itself (`KeepsStepFlow`), civex keeps no
step inputs or outputs in its job rows: only these counts (`stored`), under
`COUNTS_KEY` in the outputs column, never a value the step was given or gave.
The reasons a saving step gives for what it did not save are kept (cut short),
their examples are not.
"""

from __future__ import annotations

from typing import Any

from civex.workflows import not_saved
from civex.workflows.step_flow import GIVEN_KEY

__all__ = [
    "COUNTS_KEY",
    "NOT_GIVEN",
    "WROTE",
    "count_of",
    "counts_of",
    "got_of",
    "items",
    "step_counts",
    "stored",
]

# Not an output name a step can have (letters, digits and '_'), nor one a
# built-in gives.
COUNTS_KEY = "civex:counts"

_REASON_CHARS = 200
_EXAMPLES = not_saved.EXAMPLES

# What a step's outputs carry besides what it gave (the page's `MACHINERY`,
# and every `records_*` count).
NOT_GIVEN = frozenset(
    {
        "ports",
        "log",
        "warnings",
        "notes",
        "undeclared",
        "updates",
        "resolved",
        "environment",
        "exit_code",
        "items",
        "items_failed",
        "ok",
        "error",
        "files_staged",
        "files",
    }
)

WROTE = ("records_created", "records_set", "records_deleted")


def count_of(value: Any) -> int | None:
    """How many items an input was: a list's length, a table's rows."""
    if isinstance(value, list):
        return len(value)
    if isinstance(value, dict) and value.get("kind") in ("table", "files"):
        return int(value.get("count") or 0)  # a port (`ports.summary`)
    if isinstance(value, dict) and value.get("encoding") in ("inline", "ndjson_path"):
        n = value.get("rows")
        if isinstance(n, int):
            return n
        data = value.get("data")
        if isinstance(data, dict) and data:
            return max(
                (len(c) for c in data.values() if isinstance(c, list)), default=0
            )
    return None


def items(value: Any) -> int:
    """How many things a value stands for: a count as itself, a list's or a
    table's length, else 1 when it holds anything."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    n = count_of(value)
    if n is not None:
        return n
    return 1 if value not in (None, "", {}) else 0


def got_of(inputs: Any) -> dict[str, int | None]:
    """What a step got, as counts: `records` and `files` the run handed it
    (`GIVEN_KEY`), then each of its `inputs:` (None when not countable)."""
    if not isinstance(inputs, dict):
        return {}
    got: dict[str, int | None] = {}
    given = inputs.get(GIVEN_KEY)
    if isinstance(given, dict):
        if isinstance(given.get("count"), int):
            got["records"] = given["count"]
        if isinstance(given.get("staged"), int):
            got["files"] = given["staged"]
    for k, v in inputs.items():
        if k != GIVEN_KEY:
            got[str(k)] = count_of(v)
    return got


def step_counts(
    status: str, inputs: Any, outputs: Any, *, examples: bool = True
) -> dict[str, Any]:
    """One step's counts on one record: `got` (input name: how many, None when
    not countable), and when it has them `saved` (a saving step's figures),
    `problems` (why it did not save some, `examples` only when asked), `wrote`
    (records created, set and deleted, for a step that wrote records) and
    `gave` (output name: how many items)."""
    out: dict[str, Any] = {"got": got_of(inputs)}
    if not isinstance(outputs, dict):
        return out
    if not_saved.is_saving(outputs):
        out["saved"] = {
            "created": int(outputs.get("created") or 0),
            "updated": int(outputs.get("updated") or 0),
            "unchanged": int(outputs.get("unchanged") or 0),
            "not_saved": int(outputs.get("skipped") or 0),
            "not_for_step": int(outputs.get("not_for_step") or 0),
            "unit": not_saved.unit_of(outputs),
        }
        if outputs.get("skipped"):
            out["problems"] = [
                {
                    "reason": str(g["reason"])[:_REASON_CHARS],
                    "count": int(g.get("count") or 0),
                    **(
                        {
                            "examples": [str(e) for e in g.get("examples") or [] if e][
                                :_EXAMPLES
                            ]
                        }
                        if examples
                        else {}
                    ),
                }
                for g in not_saved.groups_of(outputs)
            ]
        return out
    if any(items(outputs.get(k)) for k in WROTE):
        out["wrote"] = [items(outputs.get(k)) for k in WROTE]
    if status != "skipped":
        gave = {}
        for k, v in {**outputs, **(outputs.get("ports") or {})}.items():
            if k in NOT_GIVEN or k.startswith("records_"):
                continue
            n = items(v)
            if n:
                gave[str(k)] = n
        if gave:
            out["gave"] = gave
    return out


def stored(step: dict[str, Any]) -> dict[str, Any]:
    """A step as its job row keeps it where the host keeps its flow: status,
    timing, error and the rest, its inputs none and its outputs only its counts."""
    return {
        **step,
        "inputs": None,
        "outputs": {
            COUNTS_KEY: step_counts(
                str(step.get("status") or ""),
                step.get("inputs"),
                step.get("outputs"),
                examples=False,
            )
        },
    }


def counts_of(status: str, inputs: Any, outputs: Any) -> dict[str, Any]:
    """A step row's counts: the kept ones (`stored`), else worked out from what
    the row holds."""
    if isinstance(outputs, dict) and isinstance(outputs.get(COUNTS_KEY), dict):
        return outputs[COUNTS_KEY]
    return step_counts(status, inputs, outputs)
