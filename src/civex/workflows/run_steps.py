"""Where each step of a run stands, for the run as a whole.

A run page lists every step of the workflow from the start, in the workflow's
order, each waiting, running, done, failed or skipped. A host lists its steps
(`HostRunDetail.steps`); civex adds how each went on the run's records
(`step_totals`), which is all there is to say about a built-in step the host
does not run itself. A run made here is read from its job and from what the
process running it says it is on (`progress.RUNS`).

Pure functions over plain values: the router reads, these decide.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

# A step not reached (yet).
PENDING = "pending"
RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"
SKIPPED = "skipped"


def status_from_records(
    statuses: dict[str, int], *, active: bool, records: int | None
) -> str | None:
    """A step's status for the whole run from how it went on each record
    (`{"success": 12, "failed": 1}`): running while the run is going and the
    step has not been on all `records` yet; then failed if it failed on any,
    done if it did any, else skipped. None: nothing counted."""
    counted = sum(statuses.values())
    if counted == 0:
        return None
    if active and (records is None or counted < records):
        return RUNNING
    if statuses.get("failed"):
        return FAILED
    if statuses.get("success"):
        return COMPLETED
    return SKIPPED


def ended_status(status: str, run_status: str) -> str:
    """A step the host left waiting on a run that has ended: never reached
    (skipped), except that a completed run with nothing more said did it."""
    if status != PENDING:
        return status
    return COMPLETED if run_status == "completed" else SKIPPED


def merge_order(listed: list[str], counted: list[tuple[str, int]]) -> list[str]:
    """The listed steps in their order, with the steps only counted
    (`(id, position)`) put in at their position."""
    out = list(listed)
    for step_id, position in sorted(counted, key=lambda x: x[1]):
        if step_id not in out:
            out.insert(min(max(position, 0), len(out)), step_id)
    return out


@dataclass(frozen=True)
class LocalStep:
    """One step of a run made here, as its page shows it."""

    id: str
    plugin: str
    status: str
    name: str | None = None
    started_at: datetime | None = None


def local_steps(
    defined: list[tuple[str, str, str | None]],
    executed: list[dict[str, Any]],
    *,
    run_status: str,
    current: str | None = None,
    current_since: datetime | None = None,
    saving: bool = False,
) -> list[LocalStep]:
    """Every step of a run made here, in the workflow's order: `defined`
    (`(id, plugin, name)`), `executed` the job's step executions (written when
    it ends), `current` the step the process running it is on. Before it,
    done; after it, waiting; all done once the run is `saving`. Steps it ran that the workflow no longer has keep
    their place among the executed ones."""
    ran = {str(x.get("step_id")): x for x in executed}
    active = run_status in ("pending", "running")
    ids = [d[0] for d in defined]
    order = merge_order(
        ids, [(str(x.get("step_id")), i) for i, x in enumerate(executed)]
    )
    meta = {d[0]: d for d in defined}
    passed = current is not None and current in ids
    out: list[LocalStep] = []
    seen_current = False
    for step_id in order:
        plugin = (
            meta[step_id][1]
            if step_id in meta
            else str(ran[step_id].get("plugin") or "")
        )
        name = meta[step_id][2] if step_id in meta else None
        if step_id in ran:
            status = str(ran[step_id].get("status") or COMPLETED)
            if status == "success":
                status = COMPLETED
            out.append(LocalStep(step_id, plugin, status, name))
            continue
        if active and step_id == current and not saving:
            seen_current = True
            out.append(LocalStep(step_id, plugin, RUNNING, name, current_since))
            continue
        if active:
            status = COMPLETED if saving or passed and not seen_current else PENDING
        else:
            status = ended_status(PENDING, run_status) if not executed else SKIPPED
        out.append(LocalStep(step_id, plugin, status, name))
    return out
