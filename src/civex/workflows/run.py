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

import logging
import shutil
import uuid
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from civex.domain.dtos import ErrorEnvelope, WorkflowJobDTO
from civex.domain.exceptions import JobCancelled, NotFoundError
from civex.workflows.workflow_context import PluginTier, WorkflowContext
from civex.workflows.definition import WorkflowDef
from civex.workflows.logs import capture_output

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.plugins.registry import PluginRegistration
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
        dataset = ctx.dataset_svc.get_by_id(records[0].dataset_id)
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


def _local_keeper(ctx: AppContext, run_id: str) -> Callable[[Path], None]:
    from civex.workflows.artifacts import local_root

    def keep(store: Path) -> None:
        dest = local_root(ctx.config.civex_dir, run_id)
        shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(store, dest)

    return keep


def _with_nothing_kept(log_text: str, wf_ctx: WorkflowContext | None) -> str | None:
    """A failed run's log, saying that what it changed was undone."""
    if wf_ctx is not None and wf_ctx.affected_records:
        log_text += (
            f"Nothing this run changed was kept: its {len(wf_ctx.affected_records)} "
            "record change(s) were undone when it failed.\n"
        )
    return log_text or None


def process_job(
    ctx: AppContext,
    job: WorkflowJobDTO,
    find_workflow: Callable[[str], WorkflowDef | None],
    plugins: Callable[[], Mapping[str, PluginRegistration]],
    *,
    place: str = "device",
) -> bool:
    """Run one claimed job to the end and record how it went (completed,
    failed or cancelled), committing. False when that record could not be
    written (the caller stops draining: the job is retried next time)."""
    from civex.workflows import executor

    wf_ctx: WorkflowContext | None = None
    step_executions = None
    failure: Exception | None = None
    with capture_output() as buf:
        try:
            # `plugins()` runs inside the capture so a broken plugin file's
            # warning lands in this run's log (CIVEX-112).
            available = plugins()
            wf_def = find_workflow(job.workflow_name)
            if wf_def is None:
                raise ValueError(f"Workflow '{job.workflow_name}' not found")
            if wf_def.runs_on != place:
                raise ValueError(
                    f"'{wf_def.name}' runs on a {wf_def.runs_on}, not here."
                )
            wf_ctx = prepare_context(ctx, job)
            wf_ctx.place = place
            if wf_ctx.step_runner is None and ctx.project.step_runner is None:
                # Run here: what its jobs leave as artifacts stays here, beside
                # this run's record. (A host's own runner keeps its own.)
                wf_ctx.keep_artifacts = _local_keeper(ctx, str(job.id))
            # Whatever the run writes is one event in history, and is kept
            # only if the run gets to the end.
            with (
                ctx.all_or_nothing(),
                ctx.history_svc.batch("workflow", job.workflow_name, str(job.id)),
            ):
                step_executions = executor.run(
                    wf_def,
                    wf_ctx,
                    dict(available),
                    initial_outputs=job.input_data or None,
                    default_timeout_seconds=ctx.config.plugins.default_timeout_seconds,
                    should_stop=lambda: ctx.job_svc.should_stop(job.id),
                )
        except Exception as e:  # recorded on the job below
            failure = e

    # Recording the outcome is its own try: a database error here is not this
    # run's failure, and must not end the drain with a traceback (CIVEX-296).
    try:
        text = buf.getvalue()
        if isinstance(failure, JobCancelled):
            ctx.job_svc.mark_cancelled(
                job.id,
                log=text or None,
                step_executions=getattr(failure, "step_executions", None),
                affected_records=wf_ctx.affected_records if wf_ctx else None,
            )
        elif failure is None:
            ctx.job_svc.mark_completed(
                job.id,
                log=text or None,
                step_executions=step_executions,
                affected_records=wf_ctx.affected_records if wf_ctx else [],
            )
        else:
            envelope = getattr(
                failure, "envelope", None
            ) or ErrorEnvelope.from_exception(failure)
            ctx.job_svc.mark_failed(
                job.id,
                envelope,
                log=_with_nothing_kept(text, wf_ctx),
                step_executions=getattr(failure, "step_executions", None),
                affected_records=[] if wf_ctx else None,  # rolled back with the run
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


def builtin_plugins() -> dict[str, PluginRegistration]:
    """Only civex's own steps: what a host that runs other people's workflows
    offers (a plugin file in a folder is code the host didn't choose)."""
    from civex.plugins import registry

    return {
        k: v for k, v in registry.all_plugins().items() if v.tier == PluginTier.BUILTIN
    }


def run_pending(
    project: Project,
    *,
    workflows: Mapping[str, WorkflowDef] | None = None,
    place: str = "device",
    max_jobs: int | None = None,
    job_ids: Collection[str | uuid.UUID] | None = None,
) -> list[WorkflowJobDTO]:
    """Drain the waiting runs of `project` and return them as finished.

    The execution entry for a host: no local project folder or
    `LOCAL_WORKFLOWS` needed. `workflows` maps a run's workflow name to its
    definition (None: read `_civex/workflows` of the project, and discover its
    plugins, as the local drain does); only runs of workflows that run in
    `place` (`runs_on`) are executed. A paused project (`[automation] paused`)
    runs nothing. `max_jobs` bounds one call so a host can interleave
    projects. With `job_ids`, only those runs are claimed, whatever else is
    waiting (a host runs exactly what it queued, with this project's
    `step_runner`); a name filter can't take another run's job.
    """
    from civex.context import build_context

    wanted = None if job_ids is None else [uuid.UUID(str(j)) for j in job_ids]

    ctx = build_context(project)
    names: list[str] | None = None  # None: the project's own folder decides
    done: list[WorkflowJobDTO] = []
    try:
        if workflows is None:

            def find(name: str) -> WorkflowDef | None:
                return ctx.job_svc.find_workflow(name)

            def plugins() -> Mapping[str, PluginRegistration]:
                from civex.plugins import registry

                registry.discover_user_plugins(ctx.config.civex_dir / "plugins")
                return registry.all_plugins()

        else:
            known = {**workflows, **{wf.name: wf for wf in workflows.values()}}
            # Only runs of the workflows this host was given, that run here.
            names = [wf.name for wf in known.values() if wf.runs_on == place]

            def find(name: str) -> WorkflowDef | None:
                return known.get(name)

            plugins = builtin_plugins
        while max_jobs is None or len(done) < max_jobs:
            job = ctx.job_svc.claim_pending(place, names, wanted)
            if job is None:
                break
            ctx.commit()  # the claim: other drainers must see it as running
            if not process_job(ctx, job, find, plugins, place=place):
                break
            finished = ctx.job_svc.get_job(job.id)
            done.append(finished or job)
    finally:
        ctx.close()
    return done


def run_job(
    project: Project,
    job_id: str | uuid.UUID,
    *,
    workflows: Mapping[str, WorkflowDef] | None = None,
    place: str = "server",
) -> WorkflowJobDTO | None:
    """Run exactly the run `job_id` (if it is waiting) and return it finished;
    None when it was not waiting (already taken, cancelled, or paused)."""
    done = run_pending(
        project, workflows=workflows, place=place, max_jobs=1, job_ids=[job_id]
    )
    return done[0] if done else None
