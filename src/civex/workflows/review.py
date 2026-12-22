"""Runs held for review (`review: true`): approving, rejecting, letting lapse.

A run of such a workflow ends "Waiting for review" (status `review`): nothing it
would change is saved, and what its Saves came to is kept on the run
(`WorkflowJob.saving["held"]`, see `run.saving_of`). Approving saves those
changes as the run's own event in history, each checked against the permissions
of whoever approves (the context's project) as any save is; one that no longer
passes, or whose record is gone, is left out and listed as not allowed.
Rejecting saves nothing. Held changes lapse after `REVIEW_DAYS` days
(`expire_held`).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from civex.domain.dtos import WorkflowJobDTO
from civex.domain.exceptions import (
    CivexError,
    NotFoundError,
    ValidationError,
)
from civex.workflows.definition import WorkflowDef
from civex.workflows.workflow_context import WorkflowContext

if TYPE_CHECKING:
    from civex.context import AppContext


#: How long held changes wait for someone to review them.
REVIEW_DAYS = 14
REVIEW_FOR = timedelta(days=REVIEW_DAYS)
#: Changes left out that are kept by name; all are counted.
MAX_LEFT = 200


def _held_job(ctx: AppContext, job_id: str | uuid.UUID) -> WorkflowJobDTO:
    job = ctx.job_svc.get_job(uuid.UUID(str(job_id)))
    if job is None:
        raise NotFoundError("Run not found")
    if job.status != "review":
        raise ValidationError("This run isn't waiting for review.")
    if _lapsed(job):
        expire(ctx, job)
        ctx.commit()
        raise ValidationError(
            "The changes this run held have expired; run it again to review new ones."
        )
    return job


def _lapsed(job: WorkflowJobDTO, now: datetime | None = None) -> bool:
    until = (job.saving or {}).get("held_until")
    if not until:
        return False
    return datetime.fromisoformat(until) <= (now or datetime.now(timezone.utc))


def _without_held(saving: dict[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (saving or {}).items() if k not in ("held", "held_until")}


def _replay(
    wctx: WorkflowContext, ops: list[dict[str, Any]]
) -> tuple[int, list[dict[str, Any]]]:
    """Save `ops` (`Changes.ops`): how many were, and what was left out and
    why: a change refused, or about a record now gone. A record to be made is
    named "@n"; what is about one that wasn't is neither."""
    made: dict[str, str | None] = {}
    left: list[dict[str, Any]] = []
    saved = 0

    def resolve(ref: str | None) -> str | None:
        return made.get(ref) if ref is not None and ref.startswith("@") else ref

    for op in ops:
        making = op["op"] == "create"
        about = op.get("parent") if making else op["record"]
        try:
            if about is not None and resolve(about) is None:
                continue  # its record was not made: said once, there
            if making:
                rec = wctx.create_record(
                    op["collection"], op["kind"], op["fields"], resolve(about)
                )
                made[op["ref"]] = str(rec.id)
            else:
                wctx.patch_record(str(resolve(about)), op["fields"])
            saved += 1
        except CivexError as e:
            gone = isinstance(e, NotFoundError)
            left.append(
                {
                    "record_id": None if making else resolve(about),
                    "kind": op.get("kind"),
                    "collection": op.get("collection"),
                    "op": "add" if making else "update",
                    "reason": "was deleted since the run" if gone else str(e),
                }
            )
    return saved, left


def approve(
    ctx: AppContext,
    job_id: str | uuid.UUID,
    find_workflow: Callable[[str], WorkflowDef | None],
    place: str | None = "device",
) -> WorkflowJobDTO:
    """Save what a held run holds (see the module doc), as the run's own event
    in history, and commit. `place`: where its followers are queued (None: a
    host starts them itself)."""
    job = _held_job(ctx, job_id)
    wf = find_workflow(job.workflow_name)
    if wf is None:
        raise ValidationError(
            f"The workflow '{job.workflow_name}' no longer exists, so its changes "
            "can't be checked; reject them instead."
        )
    held = (job.saving or {}).get("held") or []
    wctx = WorkflowContext(
        record=None,
        dataset=None,
        _app_ctx=ctx,
        job_depth=job.depth,
        job_id=str(job.id),
        workflow_name=job.workflow_name,
    )
    with (
        ctx.all_or_nothing(),
        ctx.history_svc.batch("workflow", job.workflow_name, str(job.id)),
    ):
        saved, left = _replay(wctx, held)
    saving = _without_held(job.saving)
    saving["approved_count"] = saved
    saving["save"] = wctx.changes.save_stage()
    if left:
        saving["not_allowed"] = left[:MAX_LEFT]
        saving["not_allowed_count"] = len(left)
    ctx.job_svc.set_saving(
        job.id,
        saving,
        status="completed",
        affected_records=wctx.affected_records,
        place=place,
    )
    ctx.commit()
    return ctx.job_svc.get_job(job.id) or job


def reject(ctx: AppContext, job_id: str | uuid.UUID) -> WorkflowJobDTO:
    """Drop what a held run holds; nothing is saved. Commits."""
    job = _held_job(ctx, job_id)
    saving = _without_held(job.saving)
    saving["rejected_count"] = len((job.saving or {}).get("held") or [])
    ctx.job_svc.set_saving(job.id, saving, status="rejected")
    ctx.commit()
    return ctx.job_svc.get_job(job.id) or job


def expire(ctx: AppContext, job: WorkflowJobDTO) -> None:
    saving = _without_held(job.saving)
    saving["expired_count"] = len((job.saving or {}).get("held") or [])
    ctx.job_svc.set_saving(job.id, saving, status="expired")


def expire_held(ctx: AppContext, now: datetime | None = None) -> int:
    """Let every held run older than `REVIEW_DAYS` lapse; how many did. Commits."""
    now = now or datetime.now(timezone.utc)
    n = 0
    for job_id in ctx.job_svc.held_before(now - REVIEW_FOR):
        job = ctx.job_svc.get_job(job_id)
        if job is not None and job.status == "review":
            expire(ctx, job)
            n += 1
    if n:
        ctx.commit()
    return n


def _held_jobs_of(ctx: AppContext, job_ids: list[str]) -> list[WorkflowJobDTO]:
    jobs = [ctx.job_svc.get_job(uuid.UUID(str(j))) for j in job_ids]
    return [j for j in jobs if j is not None and j.status == "review"]


def approve_for_host(
    project: Any,
    job_ids: list[str],
    workflows: Mapping[str, WorkflowDef],
) -> list[WorkflowJobDTO]:
    """`approve` each held civex run of a host's run, on `project` (whose
    permissions are what the saving may do: the host's to set, capped by
    whoever approves). Followers are the host's to start."""
    from civex.context import build_context

    ctx = build_context(project)
    known = {**workflows, **{wf.name: wf for wf in workflows.values()}}
    try:
        return [
            approve(ctx, job.id, known.get, place=None)
            for job in _held_jobs_of(ctx, job_ids)
        ]
    finally:
        ctx.close()


def reject_for_host(project: Any, job_ids: list[str]) -> list[WorkflowJobDTO]:
    """`reject` each held civex run of a host's run."""
    from civex.context import build_context

    ctx = build_context(project)
    try:
        return [reject(ctx, job.id) for job in _held_jobs_of(ctx, job_ids)]
    finally:
        ctx.close()


def expire_for_host(project: Any, now: datetime | None = None) -> int:
    """`expire_held` on a host's project."""
    from civex.context import build_context

    ctx = build_context(project)
    try:
        return expire_held(ctx, now)
    finally:
        ctx.close()
