from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from civex.context import ContextFactory


def run_pending_jobs(make_context: ContextFactory | None = None) -> None:
    """Drain the job queue of the project `make_context` opens (the one in the
    current directory when None). Safe to call as a FastAPI BackgroundTask;
    a route passes `context_factory(ctx.project)` so the drain works on the
    project the request was about. Nothing runs where the host doesn't run
    workflows (`LOCAL_WORKFLOWS`)."""
    from civex.config import ConfigError
    from civex.context import local_context
    from civex.domain.features import LOCAL_WORKFLOWS

    try:
        ctx = (make_context or local_context)()
    except ConfigError:
        return
    if LOCAL_WORKFLOWS not in ctx.features:
        ctx.close()
        return
    from civex.workflows.review import expire_held
    from civex.workflows.run import process_job

    try:
        expire_held(ctx)
        while True:
            job = ctx.job_svc.claim_pending()
            if job is None:
                break
            if not process_job(ctx, job, ctx.job_svc.find_workflow):
                break
    finally:
        ctx.close()
