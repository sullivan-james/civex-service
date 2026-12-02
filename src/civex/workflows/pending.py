"""What a run's code steps would change, held until the run saves it.

A code step (`run:`, `uses: ./folder`) never writes to the project: what it
leaves in `changes.json` (and its other answers) is checked when it ends and
kept here as a `Proposal`. The run saves them (an internal Apply step the
executor adds, `implicit_apply_steps`; never one the workflow lists) in order through the run's context, so validation, history and triggers
apply as for any change. A later code step is handed its records with what is
pending laid over them (`overlay`); records an earlier step would create, and
`civex records find`, see only what has been applied.

A run that fails before it saves keeps nothing of what is pending.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from civex.workflows.definition import StepDef, WorkflowDef
from civex.workflows.step_contract import Proposal, apply_proposal

APPLY_STEP = "civex.apply@1"


class Pending:
    def __init__(self) -> None:
        self.proposals: list[Proposal] = []
        # What the last `apply` saved, a line per step that proposed it: the
        # Apply step's log (counts and field names, never values).
        self.said: list[str] = []

    def add(self, proposal: Proposal) -> None:
        if proposal.set or proposal.create or proposal.delete:
            self.proposals.append(proposal)

    def __bool__(self) -> bool:
        return bool(self.proposals)

    def counts(self) -> dict[str, int]:
        """What applying would do: records whose fields change, made, deleted."""
        changed: set[str] = set()
        gone: set[str] = set()
        made = 0
        for p in self.proposals:
            changed |= set(p.set)
            gone |= set(p.delete)
            made += len(p.create)
        return {
            "records_set": len(changed - gone),
            "records_created": made,
            "records_deleted": len(gone),
        }

    def overlay(self, records: list[Any]) -> list[Any]:
        """`records` as a later step should see them: pending fields laid over
        their data, records about to be deleted left out."""
        if not self.proposals:
            return records
        sets: dict[str, dict[str, Any]] = {}
        gone: set[str] = set()
        for p in self.proposals:
            for rid, fields in p.set.items():
                sets.setdefault(rid, {}).update(fields)
            gone |= set(p.delete)
        seen = []
        for r in records:
            rid = str(r.id)
            if rid in gone:
                continue
            if rid in sets:
                data = {**(r.data or {}), **sets[rid]}
                data = {k: v for k, v in data.items() if v is not None}
                r = dataclasses.replace(r, data=data)
            seen.append(r)
        return seen

    def apply(self, ctx: Any) -> dict[str, int]:
        """Write everything pending, in the order the steps proposed it."""
        counts = self.counts()
        proposals, self.proposals = self.proposals, []
        for p in proposals:
            apply_proposal(ctx, p)
        self.said = said_of(proposals) or ["Nothing to save"]
        return counts


def _records(n: int) -> str:
    return f"{n} record" if n == 1 else f"{n} records"


def said_of(proposals: list[Proposal]) -> list[str]:
    """A line per step that proposed changes: how many records it changed
    (and which fields), made and deleted."""
    out: list[str] = []
    for p in proposals:
        parts = []
        if p.set:
            fields = sorted({k for f in p.set.values() for k in f})
            named = ", ".join(fields[:5]) + (
                f" and {len(fields) - 5} more" if len(fields) > 5 else ""
            )
            parts.append(
                f"changed {_records(len(p.set))}" + (f" ({named})" if named else "")
            )
        if p.create:
            parts.append(f"made {_records(len(p.create))}")
        if p.delete:
            parts.append(f"deleted {_records(len(p.delete))}")
        if parts:
            out.append(f"Saved from {p.step or 'a step'}: " + "; ".join(parts))
    return out


def implicit_apply_steps(steps: list[StepDef], children: bool = False) -> list[StepDef]:
    """`steps` of a workflow written before Apply steps, with Apply where its
    code steps' changes used to be written: before a built-in that follows
    code, before a code step that is handed child records (read from the
    project) after code, and at the end when code is last. A workflow that
    has an Apply step is left as written. `children`: the workflow gives
    child records to every code step that names none (`children:` at the top)."""
    if any(s.plugin == APPLY_STEP for s in steps):
        return steps
    ids = {s.id for s in steps}
    out: list[StepDef] = []
    dirty = False
    n = 0

    def apply() -> StepDef:
        nonlocal n
        n += 1
        name = "apply" if n == 1 else f"apply_{n}"
        while name in ids:  # as the builder names it
            n += 1
            name = f"apply_{n}"
        ids.add(name)
        return StepDef(id=name, plugin=APPLY_STEP)

    for step in steps:
        code = step.run is not None
        given = code and bool(step.run.children or children)  # type: ignore[union-attr]
        if dirty and (not code or given):
            out.append(apply())
            dirty = False
        out.append(step)
        dirty = dirty or code
    if dirty:
        out.append(apply())
    return out


def with_implicit_apply(wf: WorkflowDef) -> WorkflowDef:
    steps = implicit_apply_steps(list(wf.steps), bool(wf.children))
    return wf if len(steps) == len(wf.steps) else wf.model_copy(update={"steps": steps})
