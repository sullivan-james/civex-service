"""Reading the runs of workflows: when, how long, what they touched.

Read-only and small on purpose: this is what a host shows about the runs it
makes (the full job, with every step's input and output, stays under `/jobs`).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query

from civex.context import AppContext
from civex.server.deps import get_ctx, get_read_ctx, reads_whole_project
from civex.domain.features import HOSTED_RUNS
from civex.server.models import (
    BatchRevertRequest,
    BatchRevertResponse,
    RerunRunRequest,
    RunChangesResponse,
    RunStepDetailResponse,
    WorkflowRunResponse,
    WorkflowRunStepResponse,
)
from civex.workflows.hosted_runs import (
    CancelsRuns,
    HostedRuns,
    HostRunDetail,
    ListsRunJobs,
    RerunOptions,
    RerunsRuns,
)
from civex.workflows.trial import clip_value

# A run's log holds the records it was about: for someone who can see everything.
router = APIRouter(prefix="/runs", tags=["jobs"], dependencies=[reads_whole_project()])


def _hosted(ctx: AppContext) -> HostedRuns | None:
    """The host's own runs, when it makes them (`workflows.hosted_runs`): then
    this machine has none to list."""
    project = ctx.project
    if HOSTED_RUNS in project.features and project.hosted_runs is not None:
        return project.hosted_runs
    return None


@router.get("", response_model=list[WorkflowRunResponse])
def list_runs(
    workflow: str | None = Query(
        default=None, description="Only runs of this workflow."
    ),
    status: str | None = None,
    record_id: str | None = Query(
        default=None, description="Only runs started for this record."
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    ctx: AppContext = Depends(get_read_ctx),
):
    """Newest first. Where the host makes the runs, they are the host's, listed
    by workflow and status only (the others name records the host may not
    track)."""
    hosted = _hosted(ctx)
    if hosted is not None:
        runs = hosted.list_runs(workflow, offset + limit)
        if status:
            runs = [r for r in runs if r.status == status]
        return [WorkflowRunResponse.from_host(r) for r in runs[offset : offset + limit]]
    jobs = ctx.job_svc.list_jobs(
        workflow=workflow,
        status=status,
        record_id=record_id,
        offset=offset,
        limit=limit,
    )
    return [WorkflowRunResponse.from_dto(j) for j in jobs]


@router.get("/{run_id}", response_model=WorkflowRunResponse)
def get_run(run_id: str, ctx: AppContext = Depends(get_read_ctx)):
    """One run with its steps (what each did, how long, on how many records)
    and its log."""
    hosted = _hosted(ctx)
    if hosted is not None:
        found = _host_run(hosted, run_id)
        out = WorkflowRunResponse.from_host(
            found.run, found.log, found.artifacts, found
        )
        jobs = _host_jobs(hosted, run_id, found)
        if jobs:
            _add_step_totals(out, ctx.job_svc.step_totals(jobs))
        return out
    return WorkflowRunResponse.from_dto(_local_job(ctx, run_id), detail=True)


def _host_run(hosted: HostedRuns, run_id: str) -> HostRunDetail:
    found = hosted.get_run(run_id)
    if found is None:
        raise HTTPException(404, detail=f"Run '{run_id}' not found")
    return found


def _host_jobs(
    hosted: HostedRuns, run_id: str, found: HostRunDetail
) -> list[uuid.UUID] | None:
    """The civex runs the host made for a run, when it says and the caller may
    see what they did."""
    if not found.may_see_details or not isinstance(hosted, ListsRunJobs):
        return None
    ids = hosted.jobs_of(run_id) or []
    out = []
    for i in ids:
        try:
            out.append(uuid.UUID(str(i)))
        except ValueError:
            continue
    return out


def _local_job(ctx: AppContext, run_id: str):
    try:
        job = ctx.job_svc.get_job(uuid.UUID(run_id))
    except ValueError:
        raise HTTPException(400, detail="Invalid run ID")
    if job is None:
        raise HTTPException(404, detail=f"Run '{run_id}' not found")
    return job


def _add_step_totals(out: WorkflowRunResponse, totals: list[dict]) -> None:
    """A host's steps, with how each went on the run's records (the host keeps
    the logs; civex's own runs say per record)."""
    steps = {st.step_id: st for st in out.steps or []}
    for t in totals:
        st = steps.get(t["step_id"])
        if st is None:
            statuses = t["statuses"]
            st = WorkflowRunStepResponse(
                step_id=t["step_id"],
                plugin=t["plugin"],
                status="failed"
                if statuses.get("failed")
                else "success"
                if statuses.get("success")
                else "skipped",
                duration_seconds=t["seconds"],
            )
            steps[st.step_id] = st
        if not st.plugin:
            st.plugin = t["plugin"]
        st.records = dict(t["statuses"])
        st.longest_seconds = t["longest"]
        st.error = st.error or t["error"]
    order = {t["step_id"]: t["position"] for t in totals}
    out.steps = sorted(steps.values(), key=lambda st: order.get(st.step_id, len(order)))


def _run_jobs(
    ctx: AppContext, run_id: str
) -> tuple[list[uuid.UUID], HostRunDetail | None]:
    """The civex runs behind a run (itself, here), refused when the host keeps
    what they did from the caller."""
    hosted = _hosted(ctx)
    if hosted is None:
        return [_local_job(ctx, run_id).id], None
    found = _host_run(hosted, run_id)
    jobs = _host_jobs(hosted, run_id, found)
    if jobs is None:
        raise HTTPException(403, detail="You can't see what this run did.")
    return jobs, found


@router.get("/{run_id}/changes", response_model=RunChangesResponse)
def run_changes(run_id: str, ctx: AppContext = Depends(get_read_ctx)):
    """What a run wrote: records added, changed and deleted per kind, the
    fields it set and how often, and the first records with their fields'
    before and after. A failed run wrote nothing (it rolls back)."""
    jobs, _ = _run_jobs(ctx, run_id)
    batches = ctx.history_svc.batches_of_runs([str(j) for j in jobs])
    return RunChangesResponse(**ctx.history_svc.run_changes([b.id for b in batches]))


@router.get("/{run_id}/steps/{step_id}", response_model=RunStepDetailResponse)
def run_step(
    run_id: str,
    step_id: str,
    record: str | None = Query(
        default=None,
        description="On a run of many records: this record's (default: a failed "
        "one, else the first).",
    ),
    ctx: AppContext = Depends(get_read_ctx),
):
    """What one step took in and gave, long values cut."""
    jobs, _ = _run_jobs(ctx, run_id)
    record_id = None
    if record:
        try:
            record_id = uuid.UUID(record)
        except ValueError:
            raise HTTPException(400, detail="Invalid record ID")
    job_id = ctx.job_svc.job_with_step(jobs, step_id, record_id) if jobs else None
    job = ctx.job_svc.get_job(job_id) if job_id else None
    step = (
        next(
            (x for x in (job.step_executions or []) if x.get("step_id") == step_id),
            None,
        )
        if job
        else None
    )
    if job is None or step is None:
        raise HTTPException(404, detail=f"Step '{step_id}' did not run here.")
    inputs, cut_in = clip_value(step.get("inputs") or {})
    outputs, cut_out = clip_value(step.get("outputs"))
    return RunStepDetailResponse(
        job_id=str(job.id),
        record_id=str(job.record_id) if job.record_id else None,
        step_id=step_id,
        plugin=step.get("plugin") or "",
        status=step.get("status") or "",
        duration_seconds=step.get("duration_seconds") or 0.0,
        inputs=inputs,
        outputs=outputs,
        error=step.get("error"),
        clipped=cut_in or cut_out,
    )


def _undo_chunks(ctx: AppContext, run_id: str, force: bool, dry_run: bool):
    """Undoing a run: its one batch here; on a host, every batch of the civex
    runs it made, as one event (the host says whether it may be asked)."""
    hosted = _hosted(ctx)
    if hosted is None:
        try:
            uuid.UUID(run_id)
        except ValueError:
            raise HTTPException(400, detail="Invalid run ID")
        batch = ctx.history_svc.batch_of_run(run_id)
        if batch is None:
            raise HTTPException(
                404, detail="This run changed nothing, so there is nothing to undo."
            )
        return ctx.history_svc.revert_batch_chunks(
            batch.id, force=force, dry_run=dry_run
        )
    found = _host_run(hosted, run_id)
    if not found.can_undo:
        raise HTTPException(403, detail="You can't undo this run.")
    jobs = _host_jobs(hosted, run_id, found)
    if not jobs:
        raise HTTPException(
            404, detail="This run changed nothing, so there is nothing to undo."
        )
    return ctx.history_svc.revert_run_chunks(
        [str(j) for j in jobs],
        f"Undo {found.run.workflow} run",
        force=force,
        dry_run=dry_run,
        undoes={"job_id": run_id, "workflow": found.run.workflow},
    )


@router.get("/{run_id}/undo", response_model=BatchRevertResponse)
def plan_undo_run(
    run_id: str,
    force: bool = Query(
        default=False, description="Count fields edited since as undone too."
    ),
    ctx: AppContext = Depends(get_ctx),
):
    """What undoing a run would do, changing nothing: how many of its changes
    would be undone, how many met a later edit, and which can't be undone and why
    (`batch_id` lists each record's changed fields at
    `GET /audit/batches/{batch_id}`)."""
    result = None
    for result in _undo_chunks(ctx, run_id, force, dry_run=True):
        pass
    assert result is not None
    return BatchRevertResponse(**result.to_dict())


@router.post("/{run_id}/undo", response_model=BatchRevertResponse)
def undo_run(
    run_id: str,
    body: BatchRevertRequest | None = None,
    ctx: AppContext = Depends(get_ctx),
):
    """Undo everything a run wrote, as one new event in history (which can itself
    be undone). Changes that can't be undone are left and reported."""
    body = body or BatchRevertRequest()
    result = None
    with ctx.chunked_writes() as turn:
        for result in _undo_chunks(ctx, run_id, body.force, dry_run=False):
            turn()
    ctx.commit()
    assert result is not None
    return BatchRevertResponse(**result.to_dict())


@router.post("/{run_id}/cancel", response_model=WorkflowRunResponse)
def cancel_run(run_id: str, ctx: AppContext = Depends(get_ctx)):
    """Stop a run the host made. The host decides who may, and says no with the
    reason; a host that cannot stop runs answers 501."""
    hosted = _hosted(ctx)
    if hosted is None or not isinstance(hosted, CancelsRuns):
        raise HTTPException(501, detail="Runs here cannot be stopped from this page.")
    run = hosted.cancel(run_id)
    return WorkflowRunResponse.from_host(run)


@router.post("/{run_id}/rerun", response_model=WorkflowRunResponse, status_code=202)
def rerun_run(
    run_id: str,
    body: RerunRunRequest | None = None,
    ctx: AppContext = Depends(get_ctx),
):
    """Run a run again as the host allows: on every record again, only on the
    ones it did not get done, and/or fresh. Answers the new run."""
    hosted = _hosted(ctx)
    if hosted is None or not isinstance(hosted, RerunsRuns):
        raise HTTPException(501, detail="Runs here cannot be run again from this page.")
    body = body or RerunRunRequest()
    run = hosted.rerun(
        run_id,
        RerunOptions(
            only_failed=body.only_failed, fresh=body.fresh, actor=ctx.project.actor
        ),
    )
    return WorkflowRunResponse.from_host(run)
