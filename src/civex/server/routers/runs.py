"""Reading the runs of workflows: when, how long, what they touched.

Read-only and small on purpose: this is what a host shows about the runs it
makes (the full job, with every step's input and output, stays under `/jobs`).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from civex.context import AppContext
from civex.server.deps import get_ctx, get_read_ctx, reads_whole_project
from civex.domain.features import HOSTED_RUNS
from civex.server.downloads import new_temp_path, serve, temp_paths
from civex.server.models import (
    BatchRevertRequest,
    BatchRevertResponse,
    RerunRunRequest,
    SavingProgressResponse,
    RunChangesResponse,
    RunHeldChangeResponse,
    RunKeptResponse,
    RunNotAllowedResponse,
    SaveStageResponse,
    RunRecordChangeBrief,
    RunRecordRowResponse,
    RunRecordsResponse,
    RunChainLinkResponse,
    RunStepDetailResponse,
    WorkflowRunResponse,
    WorkflowRunStepResponse,
)
from civex.server.routers.files import serve_stored
from civex.services.archive import write_zip
from civex.workflows.hosted_runs import (
    CancelsRuns,
    HostedRuns,
    HostRunDetail,
    KeepsStepFlow,
    ListsRunJobs,
    MAX_STEP_LOG_LINES,
    RerunOptions,
    RerunsRuns,
    ReviewsRuns,
    STAGE_QUEUED,
    STAGE_RUNNING,
)
from civex.workflows import run_steps
from civex.workflows.progress import RUNS
from civex.domain.dtos import FileRef
from civex.domain.exceptions import CivexError
from civex.domain.file_access import safe_segment
from civex.domain.permissions import WRITE_RECORDS
from civex.workflows import review
from civex.server.models import run_stories
from civex.workflows.step_counts import COUNTS_KEY
from civex.workflows.logs import in_step_order, is_step_mark, step_lines
from civex.workflows.step_flow import step_flow
from civex.workflows.trial import clip_value

# The records a run's step cards are read from (what each got, saved and gave).
MAX_STORY_RECORDS = 500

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
        out = WorkflowRunResponse.from_host(found.run, found.log, found)
        jobs = _host_jobs(hosted, run_id, found)
        if jobs:
            sizes = _batch_sizes(ctx, jobs)
            _add_step_totals(out, _record_totals(ctx, jobs, sizes))
            out.kept = _kept(ctx, jobs)
            _add_stories(out, ctx.job_svc.step_outputs(jobs[:MAX_STORY_RECORDS]), sizes)
            if len(jobs) > MAX_STORY_RECORDS:
                for st in out.steps or []:
                    st.stories_partial = True
        _ended_steps(out)
        _whole_log(out)
        return out
    return _local_run(ctx, run_id)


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


def _batch_sizes(ctx: AppContext, jobs: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many records each run of many (a batch) held, by its id."""
    return {
        r["job_id"]: len(r["record_ids"])
        for r in ctx.job_svc.run_rows(jobs)
        if r.get("record_ids")
    }


def _record_totals(
    ctx: AppContext, jobs: list[uuid.UUID], batches: dict[uuid.UUID, int]
) -> list[dict]:
    """`step_totals` counted in records: a run of many records (a batch) is
    one step execution, which stands for each of its records."""
    totals = ctx.job_svc.step_totals(jobs)
    if not batches:
        return totals
    by_step = {t["step_id"]: t for t in totals}
    for jid, n in batches.items():
        for one in ctx.job_svc.step_totals([jid]):
            t = by_step.get(one["step_id"])
            if t is None:
                continue
            for status, count in one["statuses"].items():
                t["statuses"][status] = t["statuses"].get(status, 0) + count * (n - 1)
    return totals


def _whole_log(out: WorkflowRunResponse) -> None:
    """A host's whole log in the order of the run's steps, every line kept,
    and the log of a step the host does not run itself (saving, a
    built-in) from what the run printed under it."""
    if out.log is None:
        return
    lines = in_step_order(out.log.splitlines(), [st.step_id for st in out.steps or []])
    out.log = "\n".join(lines)
    for st in out.steps or []:
        if not st.log:
            said = [x for x in step_lines(lines, st.step_id) if not x.startswith("✓")]
            st.log = said[-MAX_STEP_LOG_LINES:]


def _add_step_totals(out: WorkflowRunResponse, totals: list[dict]) -> None:
    """A host's steps, with how each went on the run's records (the host keeps
    the logs; civex's own runs say per record). The host's order stands; a
    step it left waiting (a built-in it does not run itself) takes its status
    from the records, as does one only counted."""
    active = out.status in ("pending", "running")
    records = out.total if out.total is not None else (out.batch_size or None)
    steps = {st.step_id: st for st in out.steps or []}
    for t in totals:
        st = steps.get(t["step_id"])
        derived = run_steps.status_from_records(
            dict(t["statuses"]), active=active, records=records
        )
        if st is None:
            st = WorkflowRunStepResponse(
                step_id=t["step_id"],
                plugin=t["plugin"],
                status=derived or run_steps.SKIPPED,
                duration_seconds=t["seconds"],
            )
            steps[st.step_id] = st
        elif st.status == run_steps.PENDING and derived is not None:
            st.status = derived
            st.duration_seconds = st.duration_seconds or t["seconds"]
        if not st.plugin:
            st.plugin = t["plugin"]
        st.records = dict(t["statuses"])
        st.longest_seconds = t["longest"]
        st.error = st.error or t["error"]
    order = run_steps.merge_order(
        [st.step_id for st in out.steps or []],
        [(t["step_id"], t["position"]) for t in totals],
    )
    out.steps = [steps[i] for i in order]


def _ended_steps(out: WorkflowRunResponse) -> None:
    """On a run that has ended, a step still waiting was never reached."""
    if out.status in ("pending", "running"):
        return
    for st in out.steps or []:
        st.status = run_steps.ended_status(st.status, out.status)


def _local_run(ctx: AppContext, run_id: str) -> WorkflowRunResponse:
    """A run made here: every step of its workflow, in order, where each
    stands (the job's steps once it has ended; while it runs, the step the
    process running it says it is on), and the chain it is in."""
    job = _local_job(ctx, run_id)
    out = WorkflowRunResponse.from_dto(job, detail=True)
    out.kept = _kept(ctx, [job.id])
    wf = ctx.job_svc.find_workflow(job.workflow_name)
    defined = [(s.id, s.uses or "run", s.name) for s in wf.steps] if wf else []
    out.has_setup = any(s.run is not None for s in wf.steps) if wf else False
    current = next(iter(RUNS.of([str(job.id)])), None)
    since = (
        datetime.fromtimestamp(current.started, UTC) if current is not None else None
    )
    listed = run_steps.local_steps(
        defined,
        job.step_executions or [],
        run_status=job.status,
        current=current.step if current is not None else None,
        current_since=since,
        saving=current is not None and current.saving is not None,
    )
    have = {st.step_id: st for st in out.steps or []}
    out.steps = [
        have.get(x.id)
        or WorkflowRunStepResponse(
            step_id=x.id,
            plugin=x.plugin,
            status=x.status,
            duration_seconds=0.0,
            name=x.name,
            started_at=x.started_at,
        )
        for x in listed
    ]
    for x in listed:
        if x.name and have.get(x.id) is not None:
            have[x.id].name = x.name
    if job.status == "pending":
        out.stage, out.stage_since = STAGE_QUEUED, job.created_at
    elif job.status == "running":
        out.stage, out.stage_since = STAGE_RUNNING, since or job.started_at
        if current is not None and current.saving is not None:
            out.saving_progress = SavingProgressResponse.of(current.saving)
    after, then = ctx.job_svc.chain_of(job)
    out.after = RunChainLinkResponse(**after) if after else None
    out.then = [RunChainLinkResponse(**x) for x in then]
    return out


def _add_stories(
    out: WorkflowRunResponse, rows: list, sizes: dict[uuid.UUID, int]
) -> None:
    """A host's steps, with what each got, saved, left out and gave."""
    stories = run_stories(rows, sizes)
    for st in out.steps or []:
        story = stories.get(st.step_id)
        if story is None:
            continue
        st.got = story["got"]
        st.saved = story["saved"]
        st.problems = story["problems"]
        st.gave = story["gave"]


def _summary(log: str | None) -> str | None:
    """The last line a run printed, short: never the engine's own line about
    how a step went (that is the log's)."""
    for line in reversed((log or "").splitlines()):
        line = line.strip()
        if line and not is_step_mark(line):
            return line[:200]
    return None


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


def _kept(ctx: AppContext, jobs: list[uuid.UUID]) -> list[RunKeptResponse]:
    """What those runs keep, one row per output however many records."""
    out: dict[str, RunKeptResponse] = {}
    for _, kept in ctx.job_svc.kept_of(jobs):
        for k in kept:
            row = out.setdefault(
                k["port"],
                RunKeptResponse(
                    step=k["step"], port=k["port"], kind=k["kind"], files=0, size=0
                ),
            )
            row.files += len(k["files"])
            row.size += sum(f["size"] for f in k["files"])
    return list(out.values())


@router.get("/{run_id}/kept/{port}")
def download_kept(
    run_id: str, port: str, request: Request, ctx: AppContext = Depends(get_read_ctx)
):
    """An output a run keeps: its file, or a zip of them when there are more
    (with a folder per record, for a run that was about several)."""
    jobs, _ = _run_jobs(ctx, run_id)
    found = [
        (record, k["files"])
        for record, kept in ctx.job_svc.kept_of(jobs)
        for k in kept
        if k["port"] == port and k["files"]
    ]
    if not found:
        raise HTTPException(404, detail=f"This run keeps no '{port}'.")
    try:
        if len(found) == 1 and len(found[0][1]) == 1:
            (only,) = found[0][1]
            name = only["filename"].rpartition("/")[2]
            return serve_stored(ctx, only["sha256"], name, request)
        with temp_paths() as tmp:
            zip_path = new_temp_path(".zip")
            tmp.append(zip_path)
            write_zip(zip_path, ctx.file_svc, _kept_entries(ctx, found))
            tmp.remove(zip_path)
            return serve(zip_path, "application/zip", f"{port}.zip")
    except FileNotFoundError:
        raise HTTPException(404, detail=f"The files of '{port}' are no longer here.")


def _kept_entries(
    ctx: AppContext, found: list[tuple[uuid.UUID | None, list[dict[str, Any]]]]
) -> Iterator[tuple[str, FileRef]]:
    names: dict[str, str] = {}
    if len(found) > 1:
        for r in ctx.record_svc.labels([str(rid) for rid, _ in found if rid]):
            names[str(r.id)] = safe_segment(r.natural_name)
    used: set[str] = set()
    for record, files in found:
        folder = ""
        if len(found) > 1:
            name = names.get(str(record)) or str(record or "run")
            folder, n = name, 1
            while folder.casefold() in used:
                n += 1
                folder = f"{name}-{n}"
            used.add(folder.casefold())
            folder += "/"
        for f in files:
            yield folder + f["filename"], FileRef(f["sha256"], f["filename"], f["size"])


@router.get("/{run_id}/changes", response_model=RunChangesResponse)
def run_changes(run_id: str, ctx: AppContext = Depends(get_read_ctx)):
    """What a run wrote: records added, changed and deleted per kind, the
    fields it set and how often, and the first records with their fields'
    before and after. A failed run wrote nothing (it rolls back)."""
    jobs, _ = _run_jobs(ctx, run_id)
    batches = ctx.history_svc.batches_of_runs([str(j) for j in jobs])
    out = RunChangesResponse(**ctx.history_svc.run_changes([b.id for b in batches]))
    _add_saving(ctx, out, jobs)
    return out


MAX_NOT_ALLOWED_SHOWN = 200
MAX_HELD_SHOWN = 50
_HELD_ACTION = {"set": "changed", "create": "added"}


def _add_saving(
    ctx: AppContext, out: RunChangesResponse, jobs: list[uuid.UUID]
) -> None:
    """What the runs saved, what approving one left out, and what one waiting
    for review holds."""
    saves: list[dict[str, Any]] = []
    for status, saving in ctx.job_svc.savings_of(jobs):
        if saving.get("save"):
            saves.append(saving["save"])
        out.not_allowed_count += int(saving.get("not_allowed_count") or 0)
        for n in saving.get("not_allowed") or []:
            if len(out.not_allowed) < MAX_NOT_ALLOWED_SHOWN:
                out.not_allowed.append(RunNotAllowedResponse(**n))
        if status != "review":
            continue
        held = saving.get("held") or []
        out.held_count += len(held)
        for op in held:
            if len(out.held) >= MAX_HELD_SHOWN:
                break
            out.held.append(_held_change(ctx, op))
    out.save = SaveStageResponse.merged(saves)


def _held_change(ctx: AppContext, op: dict) -> RunHeldChangeResponse:
    rid = op.get("record")
    current = None
    if rid and not str(rid).startswith("@"):
        try:
            current = ctx.record_svc.get(str(rid))
        except CivexError:
            current = None
    before = (current.data or {}) if current is not None else {}
    after = op.get("fields") or {}
    fields = [
        {
            "name": k,
            "before": clip_value(before.get(k))[0],
            "after": clip_value(v)[0],
        }
        for k, v in after.items()
    ]
    return RunHeldChangeResponse(
        action=_HELD_ACTION.get(str(op.get("op")), "changed"),
        record_id=str(current.id) if current is not None else None,
        name=current.natural_name if current is not None else None,
        kind=current.schema_name if current is not None else op.get("kind"),
        collection=op.get("collection"),
        fields=fields[:8],
        more_fields=max(0, len(fields) - 8),
    )


@router.post("/{run_id}/approve", response_model=WorkflowRunResponse)
def approve_run(run_id: str, ctx: AppContext = Depends(get_ctx)):
    """Save what a run waiting for review holds: each change checked
    against the caller's rights (one that does not pass is left out and listed
    as not allowed)."""
    hosted = _hosted(ctx)
    if hosted is not None:
        if not isinstance(hosted, ReviewsRuns):
            raise HTTPException(501, detail="Runs here cannot be reviewed.")
        return WorkflowRunResponse.from_host(hosted.approve(run_id))
    ctx.project.permissions.require_somewhere(WRITE_RECORDS)
    job = review.approve(ctx, _local_job(ctx, run_id).id, ctx.job_svc.find_workflow)
    return WorkflowRunResponse.from_dto(job)


@router.post("/{run_id}/reject", response_model=WorkflowRunResponse)
def reject_run(run_id: str, ctx: AppContext = Depends(get_ctx)):
    """Drop what a run waiting for review holds; nothing is saved."""
    hosted = _hosted(ctx)
    if hosted is not None:
        if not isinstance(hosted, ReviewsRuns):
            raise HTTPException(501, detail="Runs here cannot be reviewed.")
        return WorkflowRunResponse.from_host(hosted.reject(run_id))
    ctx.project.permissions.require_somewhere(WRITE_RECORDS)
    job = review.reject(ctx, _local_job(ctx, run_id).id)
    return WorkflowRunResponse.from_dto(job)


@router.get("/{run_id}/records", response_model=RunRecordsResponse)
def run_records(
    run_id: str,
    status: str | None = Query(default=None, description="Only records that ended so."),
    changed: bool = Query(
        default=False, description="Only records the run changed or that failed."
    ),
    sort: str = Query(
        default="order",
        pattern="^(order|status|slowest)$",
        description="order (as run), status (failed first) or slowest.",
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    ctx: AppContext = Depends(get_read_ctx),
):
    """A run's records, a page at a time: each with its name, how it went, how
    long it took, the last line it printed and what it changed."""
    jobs, found = _run_jobs(ctx, run_id)
    rows = _per_record(ctx.job_svc.run_rows(jobs), found)
    statuses: dict[str, int] = {}
    for r in rows:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    runs_changed, pairs = ctx.history_svc.changed_by_runs(
        list({str(r["job_id"]) for r in rows})
    )

    def did_change(r: dict) -> bool:
        job = str(r["job_id"])
        if r["batch"]:
            return (job, str(r["record_id"] or "")) in pairs
        return job in runs_changed

    worth = [r for r in rows if r["status"] == "failed" or did_change(r)]
    if changed:
        rows = worth
    if status:
        rows = [r for r in rows if r["status"] == status]
    if sort == "status":
        rows.sort(key=lambda r: r["status"] != "failed")
    elif sort == "slowest":
        rows.sort(key=lambda r: -(r["seconds"] or 0.0))
    page = rows[offset : offset + limit]
    ids = list(dict.fromkeys(r["job_id"] for r in page))
    logs = ctx.job_svc.run_logs(ids)
    alone = [str(r["job_id"]) for r in page if not r["batch"]]
    together = [r for r in page if r["batch"]]
    changes = ctx.history_svc.changes_of_runs(alone) if alone else {}
    batch_changes = (
        ctx.history_svc.changes_of_records(
            list({str(r["job_id"]) for r in together}),
            [str(r["record_id"]) for r in together],
        )
        if together
        else {}
    )
    notes = (
        ctx.job_svc.run_notes(
            list({r["job_id"] for r in together}),
            [str(r["record_id"]) for r in together],
        )
        if together
        else {}
    )
    names = {
        str(r.id): r
        for r in ctx.record_svc.labels(
            [str(r["record_id"]) for r in page if r["record_id"]]
        )
    }
    out = []
    for r in page:
        rid = str(r["record_id"]) if r["record_id"] else None
        rec = names.get(rid) if rid else None
        error, log = logs.get(r["job_id"], (None, None))
        if r["batch"]:
            ch = batch_changes.get((str(r["job_id"]), rid or ""), {})
            said = notes.get((r["job_id"], rid or ""))
            error = r["error"] or (error if r["status"] == "failed" else None)
        else:
            ch = changes.get(str(r["job_id"]), {})
            said = _summary(log)
            error = r["error"] or error
        out.append(
            RunRecordRowResponse(
                job_id=str(r["job_id"]),
                record_id=rid,
                name=rec.natural_name if rec else None,
                kind=rec.schema_name if rec else None,
                status=r["status"],
                seconds=r["seconds"],
                batch=r["batch"],
                error=error,
                summary=said,
                changes=[RunRecordChangeBrief(**c) for c in ch.get("records", [])],
                more_changes=ch.get("more", 0),
            )
        )
    return RunRecordsResponse(
        rows=out,
        total=len(rows),
        statuses=statuses,
        changed=len(worth),
        offset=offset,
        limit=limit,
    )


def _per_record(rows: list[dict], found: HostRunDetail | None) -> list[dict]:
    """A run's civex runs as one row per record: a run of many records (a
    batch) gives each of them a row, with no time of its own (only the batch's
    is known), failed where the host says that record failed."""
    failed = (
        {f.record_id: f.error for f in (found.failed_records or [])} if found else {}
    )
    out: list[dict] = []
    for r in rows:
        many = r.get("record_ids")
        if not many:
            out.append({**r, "batch": None, "error": None})
            continue
        for rid in many:
            why = failed.get(rid)
            out.append(
                {
                    "job_id": r["job_id"],
                    "record_id": rid,
                    "status": "failed" if why is not None else r["status"],
                    "seconds": None,
                    "batch": len(many),
                    "error": why or None,
                }
            )
    return out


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
    """What one step took in and gave, long values cut. Where the host keeps
    it for a while (`KeepsStepFlow`), from the host: gone once it is not kept."""
    jobs, found = _run_jobs(ctx, run_id)
    hosted = _hosted(ctx)
    if (
        found is not None
        and found.flow_hours is not None
        and isinstance(hosted, KeepsStepFlow)
    ):
        return _kept_step(hosted, run_id, step_id, record, found.flow_hours)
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
    if isinstance(step.get("outputs"), dict) and COUNTS_KEY in step["outputs"]:
        # Only counts kept: the host kept what it took in and gave.
        raise HTTPException(410, detail="Step details are not kept here.")
    (kept,) = step_flow([step])
    return RunStepDetailResponse(
        job_id=str(job.id),
        record_id=str(job.record_id) if job.record_id else None,
        step_id=step_id,
        plugin=kept["plugin"],
        status=kept["status"],
        duration_seconds=kept["duration_seconds"],
        inputs=kept["inputs"] or {},
        outputs=kept["outputs"],
        error=kept["error"],
        clipped=bool(kept["clipped"]),
        names_only=kept["clipped"] == "names",
    )


def _kept_step(
    hosted: KeepsStepFlow,
    run_id: str,
    step_id: str,
    record: str | None,
    hours: float,
) -> RunStepDetailResponse:
    kept = hosted.step_flow(run_id, step_id, record)
    if kept is None:
        raise HTTPException(410, detail=f"Step details are kept for {hours:g} hours.")
    return RunStepDetailResponse(
        job_id=str(kept.get("job_id") or ""),
        record_id=kept.get("record_id"),
        step_id=step_id,
        plugin=str(kept.get("plugin") or ""),
        status=str(kept.get("status") or ""),
        duration_seconds=float(kept.get("duration_seconds") or 0.0),
        inputs=kept.get("inputs") or {},
        outputs=kept.get("outputs"),
        error=kept.get("error"),
        clipped=bool(kept.get("clipped")),
        names_only=kept.get("clipped") == "names",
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
