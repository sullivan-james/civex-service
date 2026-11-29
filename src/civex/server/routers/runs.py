"""Reading the runs of workflows: when, how long, what they touched.

Read-only and small on purpose: this is what a host shows about the runs it
makes (the full job, with every step's input and output, stays under `/jobs`).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query

from civex.context import AppContext
from civex.server.deps import get_read_ctx, reads_whole_project
from civex.server.models import WorkflowRunResponse

# A run's log holds the records it was about: for someone who can see everything.
router = APIRouter(prefix="/runs", tags=["jobs"], dependencies=[reads_whole_project()])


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
    """Newest first."""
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
    try:
        job = ctx.job_svc.get_job(uuid.UUID(run_id))
    except ValueError:
        raise HTTPException(400, detail="Invalid run ID")
    if job is None:
        raise HTTPException(404, detail=f"Run '{run_id}' not found")
    return WorkflowRunResponse.from_dto(job, detail=True)
