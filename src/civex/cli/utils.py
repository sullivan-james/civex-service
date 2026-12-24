from __future__ import annotations

import sys
import time
from typing import TYPE_CHECKING, Any, Callable, NoReturn

import typer
from rich.markup import escape
from typer.core import TyperGroup

from civex.config import Config, load_config
from civex.console import console
from civex.domain.dtos import WorkflowJobDTO
from civex.domain.exceptions import CivexError

if TYPE_CHECKING:
    from rich.progress import Progress, ProgressColumn

    from civex.context import AppContext


def fail(message: str) -> NoReturn:
    """End the command, saying why, as written: brackets in it are not markup."""
    console.print(f"[error]{escape(message)}[/error]")
    raise typer.Exit(1)


#: The projects the running command opened, closed when it ends.
_open: list[AppContext] = []


class CivexGroup(TyperGroup):
    """The root command: what any command below it refuses is said once, here,
    so a command only handles an error it does something else about."""

    def invoke(self, ctx: Any) -> object:
        from civex.domain.bundle import BundleError
        from civex.domain.sync import SyncError

        already = len(_open)
        try:
            return super().invoke(ctx)
        except (CivexError, SyncError, BundleError) as e:
            console.print(f"[error]{escape(str(e))}[/error]")
            if detail := getattr(e, "detail", ""):
                console.print(f"[dim]{escape(str(detail))}[/dim]")
            raise typer.Exit(1) from e
        finally:
            while len(_open) > already:
                _open.pop().close()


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
    config = load_config()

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
    """This folder's project, open until the command ends."""
    from civex.context import build_local_context
    from civex.db.migrate import reporting_progress
    from civex.domain.exceptions import DatabaseTooNewError

    config = cli_load_config()
    try:
        with reporting_progress(stderr_migration_progress()):
            ctx = build_local_context(config)
    except DatabaseTooNewError as e:
        print_database_too_new(e)
        raise typer.Exit(1)
    _open.append(ctx)
    return ctx


def work_job(ctx: AppContext, job: WorkflowJobDTO) -> bool:
    """Run one claimed job (`run.process_job`) and print how it went. False
    when its outcome could not be recorded: it is tried again next time."""
    from civex.workflows.run import process_job

    console.print(
        f"  [dim]→ workflow '{job.workflow_name}' (trigger: {job.trigger})[/dim]"
    )
    if not process_job(ctx, job, ctx.job_svc.find_workflow):
        console.print("    [error]✗ failed to record how this job went[/error]")
        return False
    done = ctx.job_svc.get_job(job.id) or job
    if done.status == "review":
        console.print("    [warning]⏸ waiting for review[/warning]")
    elif done.status == "cancelled":
        console.print("    [warning]■ stopped[/warning]")
    elif done.status == "failed":
        why = done.error_details or {}
        where = escape(f" [{why['step']}]") if why.get("step") else ""
        retry_hint = " [dim](retryable)[/dim]" if why.get("retryable") else ""
        said = escape(f"{why.get('kind', 'error')}: {done.error}")
        console.print(f"    [error]✗{where} {said}[/error]{retry_hint}")
    elif warned := sum(
        len((x.get("outputs") or {}).get("warnings") or [])
        for x in done.step_executions or []
    ):
        console.print(f"    [warning]⚠ done with {warned} warning(s)[/warning]")
    else:
        console.print("    [success]✓ done[/success]")
    return True


def drain_jobs(ctx: AppContext) -> None:
    """Run all pending jobs inline. Prints a line per job."""
    from civex.workflows.review import expire_held

    expire_held(ctx)
    while (job := ctx.job_svc.claim_pending()) is not None:
        if not work_job(ctx, job):
            break


def counting_bar(what: str = "{task.description}", *more: ProgressColumn) -> Progress:
    """A bar with how many of how many, gone from the screen once done."""
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn

    return Progress(
        TextColumn(what),
        BarColumn(),
        MofNCompleteColumn(),
        *more,
        console=console,
        transient=True,
    )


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
