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
from collections.abc import Callable
from typing import Any

from civex.workflows.definition import StepDef, WorkflowDef
from civex.workflows.step_contract import Proposal, apply_proposal

APPLY_STEP = "civex.apply@1"


class Pending:
    def __init__(self) -> None:
        self.proposals: list[Proposal] = []
        # What the last `apply` did (saved, not allowed and why, unchanged):
        # the save stage's log, counts only.
        self.said: list[str] = []

    def add(self, proposal: Proposal) -> str | None:
        """Keep `proposal`; what it proposes, for the step's log."""
        if proposal.set or proposal.create or proposal.delete:
            self.proposals.append(proposal)
        return said_of(proposal)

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

    def apply(
        self, ctx: Any, on_progress: Callable[[dict[str, Any]], None] | None = None
    ) -> dict[str, int]:
        """Write everything pending, in the order the steps proposed it.
        `on_progress` is told how far it has got as it goes
        (`progress.SaveProgress`)."""
        from civex.workflows.may_change import said_of_save
        from civex.workflows.progress import SaveProgress

        counts = self.counts()
        proposals, self.proposals = self.proposals, []
        gate = getattr(ctx, "gate", None)
        before = gate.tally() if gate is not None else {}
        going = (
            SaveProgress(sum(_size(p) for p in proposals), on_progress, gate)
            if on_progress is not None and proposals
            else None
        )
        for p in proposals:
            apply_proposal(ctx, p, tick=going.tick if going is not None else None)
        if going is not None:
            going.end()
        said = (
            said_of_save(
                before,
                gate.tally(),
                trial=getattr(ctx, "trial_scope", None) is not None,
            )
            if gate is not None
            else []
        )
        self.said = said or ["Nothing to save"]
        return counts


def _size(p: Proposal) -> int:
    """How many record changes applying `p` makes (`apply_proposal` ticks)."""
    return len(p.set) + len(p.create) + len(p.delete)


def _records(n: int) -> str:
    return f"{n} record" if n == 1 else f"{n} records"


def said_of(proposal: Proposal) -> str | None:
    """What a step proposed, one line for its log (counts and field names,
    never values): "Proposed: 56 fields on 1 record (dc_mean, …)"."""
    parts = []
    n = sum(len(f) for f in proposal.set.values())
    if n:
        names = sorted({k for f in proposal.set.values() for k in f})
        named = ", ".join(names[:5]) + (", …" if len(names) > 5 else "")
        parts.append(
            f"{n} field{'' if n == 1 else 's'} on {_records(len(proposal.set))}"
            + (f" ({named})" if named else "")
        )
    if proposal.create:
        parts.append(f"{_records(len(proposal.create))} to add")
    if proposal.delete:
        parts.append(f"{_records(len(proposal.delete))} to delete")
    return "Proposed: " + "; ".join(parts) if parts else None


def implicit_apply_steps(steps: list[StepDef]) -> list[StepDef]:
    """`steps` of a workflow written before Apply steps, with Apply where its
    code steps' changes used to be written: before a built-in that follows
    code, and at the end when code is last. A workflow that has an Apply step
    is left as written."""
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
        if dirty and not code:
            out.append(apply())
            dirty = False
        out.append(step)
        dirty = dirty or code
    if dirty:
        out.append(apply())
    return out


def with_implicit_apply(wf: WorkflowDef) -> WorkflowDef:
    steps = implicit_apply_steps(list(wf.steps))
    return wf if len(steps) == len(wf.steps) else wf.model_copy(update={"steps": steps})
