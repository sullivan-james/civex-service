from __future__ import annotations

import sys
import time
from typing import TYPE_CHECKING, Any, Callable

import typer

from civex.config import Config, load_config
from civex.console import console
from civex.domain.dtos import ErrorEnvelope, WorkflowJobDTO
from civex.domain.exceptions import ConfigError, JobCancelled

if TYPE_CHECKING:
    from civex.context import AppContext


def _ensure_container_ready(project_name: str) -> None:
    """
    Pre-flight check for docker-managed projects, called before any CLI
    command that needs a working DB connection. Auto-starts a stopped
    container; prints a clear, actionable message and exits if the
    container — or worse, its data volume — is gone.
    """
    from civex.docker_manager import ContainerRecoveryOutcome, ensure_container_running

    result = ensure_container_running(project_name)
    name = result.container_name

    if result.outcome in (
        ContainerRecoveryOutcome.READY,
        ContainerRecoveryOutcome.DOCKER_UNAVAILABLE,
    ):
        # READY: nothing to do. DOCKER_UNAVAILABLE: let the normal connection
        # attempt surface its own error rather than guessing why.
        return

    if result.outcome == ContainerRecoveryOutcome.START_FAILED:
        console.print(f"[error]Failed to start container '{name}'.[/error]")
        console.print(f"  [error]{result.detail}[/error]")
        raise typer.Exit(1)

    console.print(f"[error]PostgreSQL container '{name}' not found.[/error]")
    if result.outcome == ContainerRecoveryOutcome.MISSING_VOLUME_PRESENT:
        console.print("  Its data volume is still present, though.")
        console.print(
            "  Run [bold]civex db setup-docker[/bold] to recreate the container "
            "— your data will be reattached."
        )
    else:
        console.print(
            "  [bold]Its data volume is gone too — any data in this project's "
            "database is likely unrecoverable.[/bold]"
        )
        console.print(
            "  If you have a separate backup/dump, restore from that instead."
        )
        console.print(
            "  Otherwise, [bold]civex db setup-docker[/bold] will create a "
            "brand-new, EMPTY database at the same settings."
        )
    raise typer.Exit(1)


def print_database_too_new(error) -> None:
    """Lay out a `DatabaseTooNewError` for a person: what was found, then
    what to do about it."""
    from rich.console import Group
    from rich.panel import Panel
    from rich.table import Table

    facts = Table.grid(padding=(0, 2))
    facts.add_column(style="bold")
    facts.add_column(overflow="fold")
    facts.add_row("Database", error.database)
    facts.add_row("Its revision", ", ".join(error.revisions))
    facts.add_row("This civex", error.civex_version)
    facts.add_row("Newest it knows", error.known_head or "unknown")

    steps = (
        "[bold]What to do[/bold]\n"
        "  1. Update this civex: [bold]civex update[/bold] "
        "(or install the same version as the other copy that last opened "
        "this project).\n"
        "  2. Then run your command again.\n\n"
        "[bold]Your data hasn't been changed.[/bold] Don't point an older civex "
        'at this project to "fix" it; restore a backup of the database '
        "only if you need to go back."
    )
    console.print(
        Panel(
            Group(
                "This project was last opened by a [bold]newer[/bold] civex than "
                "the one running now, so it can't be opened safely.\n",
                facts,
                "",
                steps,
            ),
            title="[error]Database is from a newer civex[/error]",
            border_style="red",
            expand=False,
        )
    )


def cli_load_config() -> Config:
    try:
        config = load_config()
    except ConfigError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)

    if config.db.docker_managed:
        _ensure_container_ready(config.project_root.name)

    return config


def stderr_migration_progress() -> Callable[[int, int, str], None]:
    """A `civex.db.migrate` progress callback printing one line a step to
    stderr (so it never mixes into a command's output), with elapsed time."""
    started = time.monotonic()

    def report(step: int, total: int, description: str) -> None:
        elapsed = int(time.monotonic() - started)
        if step == 0:
            line = description
        else:
            line = (
                f"Upgrading this project's database (step {step} of {total}): "
                f"{description} [{elapsed // 60}:{elapsed % 60:02d}]"
            )
        print(line, file=sys.stderr, flush=True)

    return report


def get_ctx() -> AppContext:
    from civex.context import build_local_context
    from civex.db.migrate import reporting_progress
    from civex.domain.exceptions import DatabaseTooNewError

    config = cli_load_config()
    try:
        with reporting_progress(stderr_migration_progress()):
            return build_local_context(config)
    except DatabaseTooNewError as e:
        print_database_too_new(e)
        raise typer.Exit(1)


def run_job(job: WorkflowJobDTO, ctx: AppContext) -> tuple[list[dict], str, Any, bool]:
    """Execute one workflow job. Returns (per-step execution records,
    captured log output, the run's `WorkflowContext`, whether it is held for
    review), for `run.finish_job` to record. Raises on failure -- the
    exception carries whatever per-step records did complete as
    `.step_executions` (CIVEX-117)."""
    import contextlib
    import io
    import logging as _logging

    from civex.workflows.builtins import BUILTINS
    from civex.workflows import executor
    from civex.workflows.may_change import ChangeGate
    from civex.workflows.run import Held, bring_files_here, prepare_context

    config = cli_load_config()

    wf_def = ctx.job_svc.find_workflow(job.workflow_name)
    if wf_def is None:
        raise ValueError(
            f"Workflow '{job.workflow_name}' not found in _civex/workflows/"
        )

    _NOISY = (
        "sqlalchemy",
        "uvicorn",
        "fastapi",
        "httpx",
        "asyncio",
        "urllib3",
        "watchfiles",
        "h11",
    )

    buf = io.StringIO()
    handler = _logging.StreamHandler(buf)
    handler.setLevel(_logging.DEBUG)
    handler.setFormatter(_logging.Formatter("%(levelname)-8s %(name)s: %(message)s"))
    handler.addFilter(
        type(
            "F",
            (_logging.Filter,),
            {
                "filter": staticmethod(
                    lambda r: not any(r.name.startswith(p) for p in _NOISY)
                )
            },
        )()
    )
    root = _logging.getLogger()
    prev_level = root.level
    root.addHandler(handler)
    root.setLevel(min(prev_level, _logging.DEBUG))
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            # job_depth is what ends a chain of workflows that keep triggering
            # each other; without it every hop here would start again at 0.
            wf_ctx = prepare_context(ctx, job)
            bring_files_here(ctx, wf_def, wf_ctx)
            wf_ctx.gate = ChangeGate(wf_def.permissions.data)
            held = False
            try:
                # Whatever the run writes is one event in history, and is
                # kept only if the run gets to the end.
                with (
                    ctx.all_or_nothing(),
                    ctx.history_svc.batch("workflow", job.workflow_name, str(job.id)),
                ):
                    step_executions = executor.run(
                        wf_def,
                        wf_ctx,
                        BUILTINS,
                        initial_outputs=job.input_data or None,
                        default_timeout_seconds=config.workflows.step_timeout,
                        should_stop=lambda: ctx.job_svc.should_stop(job.id),
                    )
                    if wf_def.permissions.review and wf_ctx.gate.ops:
                        # Held for review: undone here, saved when approved.
                        raise Held()
            except Held:
                held = True
            except JobCancelled as e:
                # Stopped on purpose: what it touched before stopping is kept.
                e.affected_records = wf_ctx.affected_records  # type: ignore[attr-defined]
                raise
    finally:
        root.removeHandler(handler)
        root.setLevel(prev_level)

    return step_executions, buf.getvalue(), wf_ctx, held


def drain_jobs(ctx: AppContext) -> None:
    """Run all pending jobs inline. Prints a line per job."""
    from civex.workflows.review import expire_held
    from civex.workflows.run import finish_job

    expire_held(ctx)
    while True:
        job = ctx.job_svc.claim_pending()
        if job is None:
            break
        console.print(
            f"  [dim]→ workflow '{job.workflow_name}' (trigger: {job.trigger})[/dim]"
        )
        failure: Exception | None = None
        step_executions: list[dict] = []
        log = ""
        wf_ctx = None
        held = False
        try:
            step_executions, log, wf_ctx, held = run_job(job, ctx)
        except Exception as e:
            failure = e

        if isinstance(failure, JobCancelled):
            # Stopped on purpose: keep what it got done, and carry on with
            # whatever is still queued (which is nothing after a Stop).
            try:
                ctx.job_svc.mark_cancelled(
                    job.id,
                    step_executions=getattr(failure, "step_executions", None),
                    affected_records=getattr(failure, "affected_records", None),
                )
                ctx.commit()
                console.print(f"    [warning]■ stopped: {failure}[/warning]")
            except Exception as e:
                console.print(f"    [error]✗ failed to record the stop: {e}[/error]")
                break
            continue

        # Persisting the outcome is deliberately outside the try/except
        # above: a DB error here must not be mistaken for this job's own
        # failure, and must not crash the whole drain with a raw traceback
        # -- leaving every other still-pending job unprocessed until the
        # user re-runs the command (CIVEX-296 stability review).
        try:
            if failure is None:
                finish_job(
                    ctx,
                    job.id,
                    wf_ctx,
                    held,
                    log=log or None,
                    step_executions=step_executions,
                )
                ctx.commit()
                if held:
                    console.print("    [warning]⏸ waiting for review[/warning]")
                    continue
                warned = sum(
                    len((x.get("outputs") or {}).get("warnings") or [])
                    for x in step_executions or []
                )
                if warned:
                    console.print(
                        f"    [warning]⚠ done with {warned} warning(s)[/warning]"
                    )
                else:
                    console.print("    [success]✓ done[/success]")
            else:
                envelope = getattr(
                    failure, "envelope", None
                ) or ErrorEnvelope.from_exception(failure)
                ctx.job_svc.mark_failed(
                    job.id,
                    envelope,
                    step_executions=getattr(failure, "step_executions", None),
                    affected_records=getattr(failure, "affected_records", None),
                )
                ctx.commit()
                where = f" [{envelope.step}]" if envelope.step else ""
                console.print(f"    [error]✗{where} {envelope.kind}: {failure}[/error]")
        except Exception as e:
            console.print(
                f"    [error]✗ failed to record this job's outcome: {e}[/error]"
            )
            console.print(
                "[dim]Stopping -- remaining jobs will be picked up on the next run.[/dim]"
            )
            break


def format_bytes(b: float | None) -> str:
    if b is None:
        return "—"
    if b >= 1_073_741_824:
        return f"{b / 1_073_741_824:.1f} GB"
    if b >= 1_048_576:
        return f"{b / 1_048_576:.0f} MB"
    return f"{b / 1024:.0f} KB"


def queue_indexes(ctx: AppContext) -> None:
    """After a command changed which fields are indexed (or which database is
    used): have the indexes brought in step in the background and say so.
    Never builds here: a build on a big table takes minutes."""
    from civex.services import index_jobs as jobs

    try:
        who = jobs.queue_upkeep(ctx)
    except Exception as e:  # noqa: BLE001 - the change is saved; say so and go on
        console.print(
            f"[warning]Couldn't start updating the indexes ({e}); "
            "`civex db indexes --reconcile` does it now.[/warning]"
        )
        return
    if who != jobs.IN_STEP:
        console.print(
            "[dim]Updating the indexes in the background; lists work meanwhile, "
            "only slower. `civex db indexes` shows when they are built.[/dim]"
        )
