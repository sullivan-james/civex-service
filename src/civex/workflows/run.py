"""Running queued workflow runs: the one execution path.

`process_job` runs one claimed job on a context and records its outcome; the
local drain (`server.background`) and a host (`run_pending`) both use it. A host
that runs workflows for many projects calls `run_pending(project, ...)`: it
needs no folder on a machine and no `LOCAL_WORKFLOWS` feature, takes its
definitions from the caller, and every write the run makes is checked against
`project.permissions` and recorded as `project.actor`, like any other write
through that project.
"""

from __future__ import annotations

import dataclasses
import logging
import uuid
from datetime import datetime, timezone
from collections.abc import Callable, Collection, Mapping
from typing import TYPE_CHECKING

from civex.domain.dtos import ErrorEnvelope, WorkflowJobDTO
from civex.domain.exceptions import JobCancelled, NotFoundError
from civex.workflows.review import REVIEW_FOR
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows.definition import WorkflowDef, can_run_in
from civex.workflows.hosted_runs import host_keeps_step_flow
from civex.workflows.logs import capture_output, concise

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.project import Project

log = logging.getLogger(__name__)


def prepare_context(ctx: AppContext, job: WorkflowJobDTO) -> WorkflowContext:
    """The context a claimed job runs in: its record (the first of a batch
    run's, with the rest in `batch`) and collection. ValueError, in words a
    person can read, when they are gone."""
    if job.record_id is None:  # a scheduled run that is about no record
        return WorkflowContext(
            record=None,
            dataset=None,
            _app_ctx=ctx,
            job_depth=job.depth,
            job_id=str(job.id),
            workflow_name=job.workflow_name,
        )
    ids = (job.trigger_detail or {}).get("record_ids") or [str(job.record_id)]
    # One bulk read; a record deleted since the run was queued is left out.
    records = ctx.record_svc.get_many(ids)
    if not records:
        raise ValueError(
            f"The record this run was for ({str(ids[0])[:8]}…) is deleted or no "
            "longer exists, so the run can't start."
        )
    try:
        dataset = ctx.collection_svc.get_by_id(records[0].dataset_id)
    except NotFoundError:
        raise ValueError("Dataset for record not found") from None
    return WorkflowContext(
        record=records[0],
        dataset=dataset,
        _app_ctx=ctx,
        job_depth=job.depth,
        job_id=str(job.id),
        workflow_name=job.workflow_name,
        batch=records if len(records) > 1 else None,
    )


def saving_of(wf_ctx: WorkflowContext) -> dict:
    """What `WorkflowJob.saving` keeps of a run: how long saving took and what
    was saved per kind and field or, for a run held for review, what it holds."""
    changes = wf_ctx.changes
    out: dict = {"seconds": round(changes.seconds, 3)}
    if wf_ctx.held:
        out["held"] = changes.ops
        out["held_count"] = len(changes.ops)
        out["held_until"] = (datetime.now(timezone.utc) + REVIEW_FOR).isoformat()
    else:
        out["save"] = changes.save_stage()
    return out


def finish_job(
    ctx: AppContext,
    job_id: uuid.UUID,
    wf_ctx: WorkflowContext,
    *,
    log: str | None,
    step_executions: list[dict] | None,
    place: str = "device",
) -> None:
    """Record a run that got to the end: held for review, or
    completed with how its saving went."""
    if wf_ctx.held:
        ctx.job_svc.mark_held(
            job_id,
            saving_of(wf_ctx),
            log=log,
            step_executions=step_executions,
        )
        return
    if wf_ctx.pending.saves:
        ctx.job_svc.set_saving(job_id, saving_of(wf_ctx))
    ctx.job_svc.mark_completed(
        job_id,
        log=log,
        step_executions=step_executions,
        affected_records=wf_ctx.affected_records,
        place=place,
    )


def process_job(
    ctx: AppContext,
    job: WorkflowJobDTO,
    find_workflow: Callable[[str], WorkflowDef | None],
    *,
    place: str = "device",
    ran: Callable[[list[dict] | None], None] | None = None,
    on_saving: Callable[[dict], None] | None = None,
) -> bool:
    """Run one claimed job to the end and record how it went (completed,
    failed or cancelled), committing. False when that record could not be
    written (the caller stops draining: the job is retried next time).
    `ran` is told what each step took in and gave, as the run made it (not
    as kept: a host that keeps it itself keeps none in the run). `on_saving`
    is told how far the run's save has got as it goes (`progress.SaveProgress`)."""
    from civex.workflows import executor

    wf_ctx: WorkflowContext | None = None
    step_executions = None
    failure: Exception | None = None
    with capture_output() as buf:
        try:
            wf_def = find_workflow(job.workflow_name)
            if wf_def is None:
                raise ValueError(f"Workflow '{job.workflow_name}' not found")
            if not can_run_in(wf_def, place):
                from civex.services.workflow_job_service import _not_here

                raise ValueError(_not_here(wf_def, place))
            wf_ctx = prepare_context(ctx, job)
            wf_ctx.place = place
            wf_ctx.on_saving = on_saving
            step_executions = executor.run(
                wf_def,
                wf_ctx,
                job.input_data,
                default_timeout_seconds=ctx.config.workflows.step_timeout,
                should_stop=lambda: ctx.job_svc.should_stop(job.id),
                review=wf_def.permissions.review,
            )
        except Exception as e:  # recorded on the job below
            failure = e

    # Recording the outcome is its own try: a database error here is not this
    # run's failure, and must not end the drain with a traceback (CIVEX-296).
    try:
        text = concise(buf.getvalue()) or ""
        if ran is not None:
            ran(
                step_executions
                if failure is None
                else getattr(failure, "step_executions", None)
            )
        if wf_ctx is not None and wf_ctx.kept:
            ctx.job_svc.set_kept(job.id, wf_ctx.kept)
        if isinstance(failure, JobCancelled):
            ctx.job_svc.mark_cancelled(
                job.id,
                log=text or None,
                step_executions=getattr(failure, "step_executions", None),
                affected_records=[],  # stopped before its end: it saved nothing
            )
        elif failure is None and wf_ctx is not None:
            finish_job(
                ctx,
                job.id,
                wf_ctx,
                log=text or None,
                step_executions=step_executions,
                place=place,
            )
        elif failure is not None:
            envelope = getattr(
                failure, "envelope", None
            ) or ErrorEnvelope.from_exception(failure)
            ctx.job_svc.mark_failed(
                job.id,
                envelope,
                log=text or None,
                step_executions=getattr(failure, "step_executions", None),
                affected_records=[],  # a run that fails has saved nothing
                place=place,
            )
        ctx.commit()
    except Exception:
        log.exception(
            "Failed to persist the outcome of job %s -- stopping this drain "
            "pass. The job will be retried on the next drain.",
            job.id,
        )
        return False
    return True


def run_pending(
    project: Project,
    *,
    workflows: Mapping[str, WorkflowDef] | None = None,
    place: str = "device",
    max_jobs: int | None = None,
    job_ids: Collection[str | uuid.UUID] | None = None,
    on_saving: Callable[[dict], None] | None = None,
) -> list[WorkflowJobDTO]:
    """Drain the waiting runs of `project` and return them as finished.

    The execution entry for a host: no local project folder or
    `LOCAL_WORKFLOWS` needed. `workflows` maps a run's workflow name to its
    definition (None: read `_civex/workflows` of the project, as the local
    drain does); only runs of workflows that run in
    `place` (`definition.can_run_in`) are executed. A paused project (`[automation] paused`)
    runs nothing. `max_jobs` bounds one call so a host can interleave
    projects. With `job_ids`, only those runs are claimed, whatever else is
    waiting (a host runs exactly what it queued, with this project's
    `step_runner`); a name filter can't take another run's job. Where the host
    keeps each step's flow itself (`Project.keeps_step_flow`), the runs keep
    none and each returned run carries its steps as they ran. `on_saving` is
    told how far each run's save has got while it saves
    (`progress.SaveProgress.report`: `done` of `total` rows and the
    save stage so far), about once a second: progress only, the save still
    commits all or nothing.
    """
    from civex.context import build_context

    wanted = None if job_ids is None else [uuid.UUID(str(j)) for j in job_ids]

    ctx = build_context(project)
    keeps_flow = host_keeps_step_flow(project)
    names: list[str] | None = None  # None: the project's own folder decides
    done: list[WorkflowJobDTO] = []
    try:
        if workflows is None:

            def find(name: str) -> WorkflowDef | None:
                return ctx.job_svc.find_workflow(name)

        else:
            known = {**workflows, **{wf.name: wf for wf in workflows.values()}}
            # Only runs of the workflows this host was given, that run here.
            names = [wf.name for wf in known.values() if can_run_in(wf, place)]

            def find(name: str) -> WorkflowDef | None:
                return known.get(name)

        while max_jobs is None or len(done) < max_jobs:
            job = ctx.job_svc.claim_pending(place, names, wanted)
            if job is None:
                break
            ctx.commit()  # the claim: other drainers must see it as running
            steps: list[list[dict] | None] = []
            if not process_job(
                ctx, job, find, place=place, ran=steps.append, on_saving=on_saving
            ):
                break
            finished = ctx.job_svc.get_job(job.id) or job
            if keeps_flow and steps:
                # Kept by the host, not in the run: it has them from here.
                finished = dataclasses.replace(finished, step_executions=steps[0])
            done.append(finished)
    finally:
        ctx.close()
    return done


def run_job(
    project: Project,
    job_id: str | uuid.UUID,
    *,
    workflows: Mapping[str, WorkflowDef] | None = None,
    place: str = "server",
    on_saving: Callable[[dict], None] | None = None,
) -> WorkflowJobDTO | None:
    """Run exactly the run `job_id` (if it is waiting) and return it finished;
    None when it was not waiting (already taken, cancelled, or paused).
    `on_saving`: as for `run_pending`."""
    done = run_pending(
        project,
        workflows=workflows,
        place=place,
        max_jobs=1,
        job_ids=[job_id],
        on_saving=on_saving,
    )
    return done[0] if done else None
