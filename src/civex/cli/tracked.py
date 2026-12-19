"""civex store tracked -- drives whose files Civex uses where they are, read
only (`TrackingService`, the same calls as the app's tracked drive page).
Folders start being tracked with `civex import-files run --track`."""

from __future__ import annotations

import signal
import threading
from typing import Optional

import typer
from rich.markup import escape
from rich.table import Table

from civex.cli.utils import format_bytes, get_ctx
from civex.console import console
from civex.domain.exceptions import CivexError
from civex.services.tracking_service import TrackedDrive

tracked_app = typer.Typer(
    help="Drives whose files Civex uses where they are and never changes",
    no_args_is_help=True,
)

_DRIVE = typer.Argument(help="A tracked drive (its name or key).")


def _fail(e: CivexError | str) -> None:
    console.print(f"[error]{escape(str(e))}[/error]")
    raise typer.Exit(1)


def _state(d: TrackedDrive) -> str:
    if d.status.state == "offline":
        return "[dim]not connected[/dim]"
    if d.status.state == "wrong_drive":
        return "[red]drive not found[/red]"
    return "[green]connected[/green]"


def _say(d: TrackedDrive) -> None:
    console.print(f"[bold]{escape(d.label)}[/bold] ({escape(d.key)}): {_state(d)}")
    console.print(f"  {escape(d.path)}")
    if not d.marker:
        console.print(
            "  [dim]Known by its path: Civex couldn't write its marker.[/dim]"
        )
    for f in d.folders:
        flags = []
        if f.changed:
            flags.append(f"[yellow]{f.changed:,} changed[/yellow]")
        if f.missing:
            flags.append(f"[yellow]{f.missing:,} missing[/yellow]")
        console.print(
            f"  {escape(f.path or '(the whole drive)')}: {f.files:,} files, "
            f"{format_bytes(f.bytes)}" + (f" ({', '.join(flags)})" if flags else "")
        )
    if d.status.state == "wrong_drive":
        console.print(f"  {escape(d.status.reason)}")
        console.print(
            f"  Pick it by hand: [bold]civex store tracked pick {escape(d.key)}[/bold]"
        )


@tracked_app.command("list")
def list_drives() -> None:
    """Every tracked drive and its folders."""
    ctx = get_ctx()
    try:
        drives = ctx.tracking_svc.drives()
        if not drives:
            console.print(
                "[dim]No tracked drives. Track a folder: "
                "civex import-files run <import> <folder> --track[/dim]"
            )
        for d in drives:
            _say(d)
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@tracked_app.command("files")
def files(
    drive: str = _DRIVE,
    state: list[str] = typer.Option(
        [], "--state", help="Only ok, changed or missing; repeat for more."
    ),
    folder: str = typer.Option("", "--folder", help="Only files in this folder."),
    limit: int = typer.Option(
        100, "--limit", min=1, max=1000, help="At most this many files."
    ),
    after: str = typer.Option("", "--after", help="Paths after this one."),
) -> None:
    """The drive's tracked files, in path order."""
    ctx = get_ctx()
    try:
        rows = ctx.tracking_svc.files(drive, state or None, folder, after, limit)
        table = Table(box=None, pad_edge=False, header_style="bold")
        for c in ("Path", "Size", "State"):
            table.add_column(c)
        for r in rows:
            table.add_row(escape(r.path), format_bytes(r.size), r.state)
        console.print(table)
        if len(rows) == limit:
            console.print(f"[dim]More: --after {escape(rows[-1].path)}[/dim]")
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@tracked_app.command("check")
def check(drive: str = _DRIVE) -> None:
    """Look at every tracked file's size and time: changed and missing ones are
    flagged (never removed), ones back as they were are used again. Ctrl-C
    stops it."""
    ctx = get_ctx()
    stop = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        r = ctx.tracking_svc.check(drive, stop.is_set)
        console.print(
            f"{'Stopped' if r.stopped else 'Looked at'} {r.looked:,} files: "
            f"{r.ok:,} as they were, {r.changed:,} changed, {r.missing:,} missing"
            + (f", {r.back:,} back" if r.back else "")
        )
        if r.changed:
            console.print(
                f"Changed: civex store tracked files {escape(drive)} --state changed"
            )
    except CivexError as e:
        _fail(e)
    finally:
        signal.signal(signal.SIGINT, previous)
        ctx.close()


@tracked_app.command("pick")
def pick(
    drive: str = _DRIVE,
    path: Optional[str] = typer.Argument(
        None, help="The connected drive that is this one (leave out to list them)."
    ),
) -> None:
    """Say which connected drive is this tracked drive, when Civex can't find it
    by its marker (deleted, or a share mounted again). Some of its tracked
    files must be there as they were; a sample is read again first."""
    ctx = get_ctx()
    try:
        if path is None:
            found = ctx.tracking_svc.candidates(drive)
            if not found:
                _fail("No drive connected now holds its folders. Connect it first.")
            for c in found:
                console.print(
                    f"{escape(c.path)}  {escape(c.label)}: "
                    f"{c.folders_found} of its folders there"
                )
            console.print(f"Pick one: civex store tracked pick {escape(drive)} <path>")
            return
        d = ctx.tracking_svc.pick(drive, path)
        _say(d)
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@tracked_app.command("accept")
def accept(
    drive: str = _DRIVE,
    paths: list[str] = typer.Argument(help="Changed files, from the drive's root."),
) -> None:
    """Use changed files as they are now: fingerprinted again, and the records
    that used their old content follow them."""
    ctx = get_ctx()
    try:
        r = ctx.tracking_svc.accept(drive, paths)
        console.print(
            f"Accepted {r.accepted:,} files; {r.records_moved:,} records now use them."
        )
        if r.records_kept:
            console.print(
                f"{r.records_kept:,} records kept the old content: it is held "
                "elsewhere too."
            )
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@tracked_app.command("untrack")
def untrack(
    drive: str = _DRIVE,
    folder: str = typer.Argument(help="A tracked folder, from the drive's root."),
    remove_records: bool = typer.Option(
        False,
        "--remove-records",
        help="Also remove the records whose every file is only in this folder "
        "(to Recently deleted).",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask first."),
) -> None:
    """Stop tracking a folder. Civex forgets its files; the files stay where they
    are, untouched."""
    ctx = get_ctx()
    try:
        plan = ctx.tracking_svc.untrack(drive, folder, dry_run=True)
        console.print(
            f"Civex forgets {plan.files:,} files ({format_bytes(plan.bytes)}); "
            "they stay on the drive."
        )
        if plan.records_only_here:
            what = "are removed" if remove_records else "keep missing files"
            console.print(
                f"{plan.records_only_here:,} records have files only here: they {what}."
            )
        if not yes and not typer.confirm("Stop tracking it?"):
            raise typer.Exit(1)
        done = ctx.tracking_svc.untrack(drive, folder, remove_records=remove_records)
        console.print(
            "Stopped tracking it."
            + (
                f" {done.records_removed:,} records removed."
                if done.records_removed
                else ""
            )
        )
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()
