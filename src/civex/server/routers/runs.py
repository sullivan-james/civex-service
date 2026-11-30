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
from civex.domain.dtos import BatchRevertDTO
from civex.server.models import (
    BatchRevertRequest,
    BatchRevertResponse,
    RerunRunRequest,
    WorkflowRunResponse,
)
from civex.workflows.hosted_runs import (
    CancelsRuns,
    HostedRuns,
    RerunOptions,
    RerunsRuns,
)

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
    """One run with its steps (what each did, how long) and its log."""
    hosted = _hosted(ctx)
    if hosted is not None:
        found = hosted.get_run(run_id)
        if found is None:
            raise HTTPException(404, detail=f"Run '{run_id}' not found")
        return WorkflowRunResponse.from_host(
            found.run, found.log, found.artifacts, found
        )
    try:
        job = ctx.job_svc.get_job(uuid.UUID(run_id))
    except ValueError:
        raise HTTPException(400, detail="Invalid run ID")
    if job is None:
        raise HTTPException(404, detail=f"Run '{run_id}' not found")
    return WorkflowRunResponse.from_dto(job, detail=True)


def _run_batch(ctx: AppContext, run_id: str):
    if _hosted(ctx) is not None:
        raise HTTPException(422, detail="A host's runs are undone on the host.")
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(400, detail="Invalid run ID")
    batch = ctx.history_svc.batch_of_run(run_id)
    if batch is None:
        raise HTTPException(
            404, detail="This run changed nothing, so there is nothing to undo."
        )
    return batch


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
    batch = _run_batch(ctx, run_id)
    return BatchRevertResponse(
        **ctx.history_svc.revert_batch(batch.id, force).to_dict()
    )


@router.post("/{run_id}/undo", response_model=BatchRevertResponse)
def undo_run(
    run_id: str,
    body: BatchRevertRequest | None = None,
    ctx: AppContext = Depends(get_ctx),
):
    """Undo everything a run wrote, as one new event in history (which can itself
    be undone). Changes that can't be undone are left and reported."""
    batch = _run_batch(ctx, run_id)
    body = body or BatchRevertRequest()
    result = BatchRevertDTO(batch.id)
    with ctx.chunked_writes() as turn:
        for result in ctx.history_svc.revert_batch_chunks(
            batch.id, force=body.force, dry_run=False
        ):
            turn()
    ctx.commit()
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
