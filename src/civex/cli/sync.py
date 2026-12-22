"""`civex sync`: follow an authority, and (on the machine that is one) invite
devices. The work is in SyncService / DeviceKeys; these commands only ask for
it and say what happened."""

from __future__ import annotations

from datetime import datetime
import json
import os
import shutil
import uuid
from pathlib import Path

import typer

from civex import __version__
from rich.markup import escape
from rich.table import Table

from civex import keys
from civex.cli.db import _size
from civex.cli.library import app as library_app
from civex.cli.utils import cli_load_config, get_ctx as _ctx
from civex.console import console
from civex.domain.exceptions import CivexError
from civex.domain.rates import eta_seconds
from civex.services import link_state
from civex.services.sync_lock import SyncBusy
from civex.services.sync_service import HoldChange
from civex.domain.sync import (
    COPYING,
    FILLING,
    FORGETTING,
    INVITE_HOURS,
    LoginStarted,
    PREPARING,
    PULLING,
    PUSHING,
    SENDING,
    SIGN_IN_REQUIRED,
    SyncError,
    SyncProgress,
    WAITING,
)

app = typer.Typer(
    help="Keep this project in step with an authority: another civex that holds "
    "the project's shared copy.",
    invoke_without_command=True,
)
authority_app = typer.Typer(help="Act as the authority for this project.")
device_app = typer.Typer(help="Devices allowed to follow this authority.")
app.add_typer(authority_app, name="authority")
app.add_typer(device_app, name="device")
app.add_typer(library_app, name="library")


_PHASES = {
    COPYING: "Copying from the server",
    FILLING: "Filling the server",
    PULLING: "Getting changes from the server",
    PREPARING: "Preparing changes to send",
    PUSHING: "Sending changes to the server",
    WAITING: "Waiting for the sync already running to finish",
    FORGETTING: "Preparing to connect",
}
_KINDS = {"dataset": "collections"}


def _progress_label(p: SyncProgress) -> str:
    """One line for a step: what it is on, and bytes that have arrived."""
    kind = _KINDS.get(p.kind or "", f"{p.kind}s" if p.kind else "")
    label = f"{_PHASES.get(p.phase, p.phase)}  {kind}".rstrip()
    if p.bytes_done:
        label += f"  ({_size(p.bytes_done)})"
    left = eta_seconds(p.rate, p.bytes_done, p.bytes_total)
    if left:
        label += f"  about {link_state.span(left)} left"
    note = link_state.note(p.phase == SENDING, p.rate, p.bytes_done, p.bytes_total)
    if note:
        label += f"\n{note}"
    return label


def _show_code(started: LoginStarted, no_browser: bool) -> None:
    """Show how to approve this computer. With the server's page, open it in
    the browser when there is one (`cli/browser.py`) and print the link and
    code as well, for when it doesn't open or another device is easier."""
    from civex.cli.browser import may_open_browser, open_browser

    until = datetime.fromtimestamp(started.expires_at).strftime("%H:%M")
    code = escape(started.user_code)
    if not started.verify_url:
        console.print(
            "This computer has asked to join. On the server, approve it with\n\n"
            f"  civex sync device approve {code} <name>\n\n"
            f"(or in Settings → Sync). Waiting until {until}; Ctrl+C stops."
        )
        return
    url = escape(started.verify_url)
    opening = may_open_browser(no_browser)
    if opening:
        console.print(
            "Opening your browser to approve this computer. If it doesn't open, go to"
        )
    else:
        console.print("To approve this computer, go to (on any device)")
    console.print(f"\n  {url}\n", soft_wrap=True)
    console.print(f"and enter the code  {code}\n\nWaiting until {until}; Ctrl+C stops.")
    if opening:
        open_browser(started.verify_url)


def _connect_showing_progress(
    c, url: str, invite: str | None, no_browser: bool = False
) -> str:
    """Connect, with a live bar while things are copied either way, then fetch
    the history from before joining with a bar of its own. Stopping that part
    (Ctrl+C) loses nothing: the project is already usable, and whatever syncs
    it next (the server, `civex sync watch`) carries on from where it got to."""
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn

    columns = (
        TextColumn("{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
    )
    with Progress(*columns, console=console, transient=True) as bar:
        task = bar.add_task("Connecting", total=None)

        def show(p: SyncProgress) -> None:
            bar.update(
                task,
                description=_progress_label(p),
                completed=p.done,
                total=p.total,
            )

        def approve(started: LoginStarted) -> None:
            bar.update(task, description="Waiting to be approved")
            _show_code(started, no_browser)

        mode = c.sync_svc.connect(url, invite, progress=show, on_code=approve)
        c.commit()
    _files_owed(c)
    return mode


_NO_BROWSER_HELP = (
    "Don't open the browser to approve this computer: only print the link and code."
)


def _fail(e: Exception) -> typer.Exit:
    console.print(f"[error]{escape(str(e))}[/error]")
    if detail := getattr(e, "detail", ""):
        console.print(f"[dim]{escape(detail)}[/dim]")
    return typer.Exit(1)


def _describe(report) -> None:  # noqa: ANN001 — SyncReport
    console.print(f"Received {report.pulled}, sent {report.pushed}")
    if report.server_version:
        console.print(
            f"[dim]civex {__version__} here, {report.server_version} on the "
            "server[/dim]"
        )
    if report.notice:
        console.print(f"[warning]{report.notice}[/warning]")
    if report.conflicts:
        console.print(
            f"[warning]{report.conflicts} value(s) did not go in as made; "
            "see `civex sync conflicts`.[/warning]"
        )
    if report.rejected:
        console.print(f"[warning]{report.rejected} change(s) were refused.[/warning]")
    if report.retried:
        console.print(
            f"[dim]{report.retried} change(s) refused earlier for permission "
            "were sent again.[/dim]"
        )
    if report.open_rejected:
        console.print(
            f"[warning]{report.open_rejected} refused change(s) are still "
            "waiting. After fixing the cause (a permission, a value), "
            "`civex sync resolve --all --take retry --kind rejected` sends them "
            "again; `civex sync conflicts` shows why.[/warning]"
        )
    if report.waiting:
        console.print(
            f"[dim]{report.waiting} change(s) are waiting; they go on the next sync.[/dim]"
        )


@app.callback()
def _default(ctx: typer.Context) -> None:
    """Run a sync now when no subcommand is given."""
    if ctx.invoked_subcommand is None:
        now(no_browser=False)


def _sync_showing_progress(c):  # noqa: ANN001, ANN202 - AppContext, SyncReport
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn

    # A bar with a count where the total is known, a moving one with a
    # running count where it is not.
    with Progress(
        TextColumn("{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        console=console,
        transient=True,
    ) as bar:
        task = bar.add_task("Syncing", total=None)

        def show(p: SyncProgress) -> None:
            if p.phase == PREPARING:
                bar.update(
                    task,
                    description=f"Preparing {p.total:,} changes to send"
                    if p.total
                    else _progress_label(p),
                    completed=0,
                    total=None,
                )
                return
            bar.update(
                task,
                description=_progress_label(p),
                completed=p.done,
                total=p.total,
            )

        return c.sync_svc.sync(show)


@app.command("now")
def now(
    no_browser: bool = typer.Option(False, "--no-browser", help=_NO_BROWSER_HELP),
) -> None:
    """Send this project's changes and bring in everyone else's.

    Records only: files go on their own, so a large file never holds up a
    change. The app and `civex sync watch` send them in the background;
    `civex sync send` sends them now. When the server asks this computer to
    sign in again (it acts for nobody there yet), a link and code are shown,
    and the sync runs again once it is approved.
    """
    c = _ctx()
    try:
        if not c.sync_svc.configured:
            console.print(
                "[error]No authority is set. Use `civex sync connect`.[/error]"
            )
            raise typer.Exit(1)
        try:
            report = _sync_showing_progress(c)
        except SyncError as e:
            if e.code != SIGN_IN_REQUIRED:
                raise
            # Only a refusal that says so: a person who may not write is told
            # that, not asked to sign in.
            console.print("The server needs this computer to sign in before it syncs.")
            c.sync_svc.sign_in_again(lambda started: _show_code(started, no_browser))
            report = _sync_showing_progress(c)  # once: a second refusal is shown
        _describe(report)
        _files_owed(c)
    except SyncBusy as e:
        console.print(f"[warning]{escape(str(e))}[/warning]")
    except (SyncError, CivexError) as e:
        raise _fail(e)
    finally:
        c.close()


def _files_owed(c) -> None:  # noqa: ANN001 — AppContext
    status = c.sync_svc.status()
    owed = status.files_to_send
    if owed:
        console.print(
            f"[dim]{owed} file(s) aren't on the server yet: `civex sync send` "
            "sends them now (the app and `civex sync watch` send them in the "
            "background).[/dim]"
        )


@app.command("send")
def send(
    shas: list[str] = typer.Argument(
        None,
        help="Cancelled uploads to send again (by hash). Without any, a "
        "cancelled upload stays cancelled.",
    ),
    cancelled: bool = typer.Option(
        False, "--cancelled", help="Send every cancelled upload again too."
    ),
    everything: bool = typer.Option(
        False,
        "--check-all",
        help="Ask the server about every file again, not only those it hasn't "
        "said it holds (in case one it held has gone).",
    ),
) -> None:
    """Upload the files this project's records cite that the server lacks,
    now, with a progress bar. Uploads cancelled with `civex sync cancel`
    stay cancelled unless named, or --cancelled is given. Records sync separately (`civex sync now`); stopping (Ctrl+C)
    keeps what has gone up, and the rest goes later."""
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn

    from civex.cli.utils import format_bytes

    c = _ctx()
    try:
        if not c.sync_svc.fetches_files:
            raise _fail(ValueError("This project doesn't follow an authority."))
        _lifted(c.sync_svc.send_again(None if cancelled else list(shas or [])))
        with Progress(
            TextColumn("Sending files"),
            BarColumn(),
            MofNCompleteColumn(),
            TextColumn("{task.fields[sent]}"),
            console=console,
            transient=True,
        ) as bar:
            task = bar.add_task("files", total=None, sent="")

            def told(p) -> None:  # noqa: ANN001 — SyncProgress
                rate = f", {format_bytes(int(p.rate))}/s" if p.rate else ""
                of = f" of {format_bytes(p.bytes_total)}" if p.bytes_total else ""
                unread = f", {p.owed} not readable here" if p.owed else ""
                left = eta_seconds(p.rate, p.bytes_done, p.bytes_total)
                time_left = f", about {link_state.span(left)} left" if left else ""
                note = link_state.note(True, p.rate, p.bytes_done, p.bytes_total)
                bar.update(
                    task,
                    total=p.total,
                    completed=p.done,
                    sent=f"{format_bytes(p.bytes_done or 0)}{of}{rate}"
                    f"{time_left}{unread}" + (f"  {note}" if note else ""),
                )

            try:
                report = c.sync_svc.send_files(everything=everything, progress=told)
            except KeyboardInterrupt:
                console.print("Stopped; what went up is kept.")
                return
    except (SyncError, CivexError) as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(f"[success]Sent {report.sent} file(s).[/success]")
    if report.owed:
        console.print(
            f"[warning]{len(report.owed)} can't be read on this computer right now "
            "(a drive that isn't plugged in?); they go once they can.[/warning]"
        )


@app.command("user")
def user(
    name: str = typer.Argument(None, help="The name to record on your changes."),
    reset: bool = typer.Option(False, "--reset", help="Go back to the default."),
) -> None:
    """Show or set the author name recorded on changes in this project. It is
    saved in this project's config.toml; the default is your operating-system
    user."""
    from civex.config import FileConfigStore
    from civex.identity import choose_name, local_actor

    config = cli_load_config()
    if reset or name:
        config = choose_name(
            FileConfigStore(config.project_root), None if reset else name
        )
    console.print(
        f"Recorded as {escape(local_actor(config.identity.name) or '(unknown)')}"
    )


@app.command("interval")
def interval(
    value: str = typer.Argument(help="Seconds between automatic syncs, or 'never'."),
) -> None:
    """Set how often the background sync runs. With 'never' it syncs only when
    you ask (`civex sync now`, or Sync now in the app)."""
    try:
        seconds = 0 if value.lower() == "never" else int(value)
    except ValueError:
        raise _fail(ValueError("Give a number of seconds, or 'never'"))
    c = _ctx()
    try:
        c.sync_svc.set_interval(seconds)
    except CivexError as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(
        "Sync only when asked." if seconds == 0 else f"Every {seconds} seconds."
    )


@app.command("files")
def files(
    mode: str = typer.Argument(
        None,
        help="Set the project's default: 'all' keeps a copy of every file, "
        "'opened' fetches a file only when it is opened or exported. Leave out "
        "to see where each collection's files are.",
    ),
) -> None:
    """See, per collection, how many files are on this computer and how many are
    not on this computer, and whether it keeps a copy here. With a mode, set the
    default for collections that haven't their own (`civex sync keep`)."""
    c = _ctx()
    try:
        if mode is not None:
            c.sync_svc.set_download_files(mode)
        s = c.sync_svc.status()
        rows = c.sync_svc.collection_files()
    except CivexError as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(
        "By default, keeps every file."
        if s.download_files == "all"
        else "By default, fetches a file when it is opened."
    )
    if not rows:
        return
    table = Table()
    table.add_column("Collection")
    table.add_column("Keeps")
    table.add_column("On this computer", justify="right")
    table.add_column("Not on this computer", justify="right")
    for r in rows:
        table.add_row(
            escape(r.name),
            ("every file" if r.mode == "keep" else "files opened")
            + ("" if r.chosen else " [dim](default)[/dim]"),
            f"{r.files_here} ({_size(r.bytes_here)})",
            str(r.files_on_server),
        )
    console.print(table)
    if s.files_to_fetch:
        console.print(
            f"{s.files_to_fetch} kept file(s) not downloaded yet "
            "(`civex sync fetch` downloads them now)."
        )
    if s.files_damaged:
        console.print(
            f"{s.files_damaged} file(s) couldn't be downloaded intact; the server "
            "is checking them and they are asked for again later."
        )
    if s.files_missing:
        console.print(
            f"{s.files_missing} file(s) are missing everywhere: the server hasn't "
            "got them either (`civex files missing` lists them)."
        )


@app.command("keep")
def keep(
    collection: str = typer.Argument(help="The collection, by name or id."),
    opened: bool = typer.Option(
        False, "--opened", help="Fetch its files only when opened instead."
    ),
    reset: bool = typer.Option(
        False, "--reset", help="Follow the project's default again."
    ),
) -> None:
    """Keep a collection's files on this computer: what is missing is
    downloaded in the background while civex runs (or now, with `civex sync
    fetch`). With --opened, fetch them only when opened or exported."""
    c = _ctx()
    try:
        now = c.sync_svc.set_collection_mode(
            collection, None if reset else ("opened" if opened else "keep")
        )
    except CivexError as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(
        f"{escape(collection)}: "
        + ("keeps every file." if now == "keep" else "fetches files when opened.")
    )


@app.command("free")
def free(
    collection: str = typer.Argument(help="The collection, by name or id."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask first."),
) -> None:
    """Free space: remove this computer's copies of a collection's files; they
    are fetched again when opened or exported. Only files the server confirms
    it holds are removed, never one another collection kept here uses, and the
    collection is set to fetch files when opened."""
    c = _ctx()
    try:
        counted = c.sync_svc.free_up(collection, dry_run=True)
        kept = []
        if counted.kept_shared:
            kept.append(f"{counted.kept_shared} also used by a collection kept here")
        if counted.not_on_server:
            kept.append(f"{counted.not_on_server} the server hasn't got yet")
        if not counted.files:
            console.print(
                "Nothing to remove" + (f" (kept: {'; '.join(kept)})." if kept else ".")
            )
            return
        console.print(
            f"Removes {counted.files} file(s), {_size(counted.bytes)}"
            + (f"; keeps {'; '.join(kept)}" if kept else "")
            + "."
        )
        if not yes and not typer.confirm("Remove them?"):
            return
        done = c.sync_svc.free_up(collection, dry_run=False)
    except (CivexError, SyncError) as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(
        f"[success]Freed {_size(done.bytes)} ({done.files} file(s)).[/success]"
    )


@app.command("fetch")
def fetch(
    shas: list[str] = typer.Argument(
        None,
        help="Cancelled downloads to fetch again (by hash). Without any, a "
        "cancelled download stays cancelled.",
    ),
    cancelled: bool = typer.Option(
        False, "--cancelled", help="Fetch every cancelled download again too."
    ),
) -> None:
    """Download every file this project's records cite that isn't on this
    computer yet, now, with a progress bar. Downloads cancelled with `civex
    sync cancel` stay cancelled unless named, or --cancelled is given. Stopping (Ctrl+C) keeps what has arrived; the
    rest comes later."""
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn

    c = _ctx()
    try:
        if not c.sync_svc.fetches_files:
            raise _fail(ValueError("This project doesn't follow an authority."))
        _lifted(c.sync_svc.fetch_again(None if cancelled else list(shas or [])))
        total = c.sync_svc.files_to_try()
        if not total:
            missing = c.sync_svc.files_missing()
            here = sum(r.files_here for r in c.sync_svc.collection_files())
            elsewhere = c.sync_svc.files_not_here()
            parts = []
            if elsewhere:
                parts.append(
                    f"{here} file(s) are on this computer and {elsewhere} are "
                    "not: this project fetches a file when it is opened. To keep "
                    "them here, run `civex sync keep <collection>` (or "
                    "`civex sync files all`), then `civex sync fetch`."
                )
            else:
                parts.append(f"Every file the server has is here ({here}).")
            if missing:
                parts.append(
                    f"{missing} more are missing everywhere (`civex files missing`)."
                )
            console.print(" ".join(parts))
            return
        with Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            console=console,
            transient=True,
        ) as bar:
            task = bar.add_task("Downloading files", total=total)
            arrived = [0]

            def count(done: int) -> None:
                bar.update(
                    task,
                    completed=done,
                    description=f"Downloading files  ({_size(arrived[0])})",
                )

            def bytes_in(n: int) -> None:
                arrived[0] += n
                bar.update(
                    task, description=f"Downloading files  ({_size(arrived[0])})"
                )

            try:
                report = c.sync_svc.fetch_files(progress=count, on_bytes=bytes_in)
            except KeyboardInterrupt:
                console.print("Stopped; what arrived is kept.")
                return
    except (SyncError, CivexError) as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(f"[success]Downloaded {report.fetched} file(s).[/success]")
    if report.absent:
        console.print(
            f"[warning]{len(report.absent)} haven't reached the server yet: the "
            "device that added them hasn't sent them.[/warning]"
        )


@app.command("watch")
def watch() -> None:
    """Keep syncing in this terminal until stopped (Ctrl+C): after edits, on the
    interval, and backing off when the authority can't be reached."""
    import logging
    import threading

    from civex.context import build_local_context
    from civex.services.sync_worker import SyncWorker

    config = cli_load_config()
    if not config.sync.remote:
        console.print("[error]No authority is set. Use `civex sync connect`.[/error]")
        raise typer.Exit(1)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    console.print(f"Syncing with {config.sync.remote} (Ctrl+C to stop).")
    stop = threading.Event()
    worker = SyncWorker(cli_load_config, build_local_context)
    try:
        worker.run(stop)
    except KeyboardInterrupt:
        stop.set()


@app.command("status")
def status() -> None:
    """Show where this project stands with its authority."""
    c = _ctx()
    try:
        s = c.sync_svc.status()
    finally:
        c.close()
    if not s.configured:
        console.print("Not following an authority.")
        return
    console.print(f"Authority   {s.remote}")
    console.print(f"civex       {__version__} on this computer")
    console.print(f"Project     {s.project_id}")
    console.print(f"Paused      {'yes' if s.paused else 'no'}")
    console.print(f"Unsent      {s.pending}")
    if s.seeding:
        console.print(
            f"[warning]First upload interrupted: {s.seeding} changes still to go; "
            "the next sync finishes it[/warning]"
        )
    console.print(f"Conflicts   {s.open_conflicts}")
    console.print(
        f"Files       keeps {'every file' if s.download_files == 'all' else 'files opened'}"
        + (f"; {s.files_to_fetch} not downloaded yet" if s.files_to_fetch else "")
    )
    console.print(f"Last synced {s.last_synced_at or 'never'}")
    if s.last_error:
        console.print(f"[warning]Last problem  {escape(s.last_error)}[/warning]")
    if s.files_arriving:
        console.print(
            f"Arriving    {s.files_arriving} file(s) aren't on the server yet: "
            "the device that added them hasn't uploaded them"
        )
    if s.files_cancelled_up or s.files_cancelled_down:
        console.print(
            f"Cancelled   {s.files_cancelled_up} upload(s), "
            f"{s.files_cancelled_down} download(s): `civex sync send` / "
            "`civex sync fetch` to move them again"
        )
    if s.files_kept:
        console.print(
            f"Kept        {s.files_kept} file(s) stay on the devices that hold "
            "them (their field doesn't upload to the host)"
        )
    if s.files_missing:
        console.print(
            f"Missing     {s.files_missing} file(s) the server hasn't got either "
            "(`civex files missing`)"
        )
    if s.files_ignored:
        console.print(
            f"Ignored     {s.files_ignored} missing file(s) "
            "(`civex files missing --unignore all` warns again)"
        )


@app.command("connect")
def connect(
    url: str = typer.Argument(
        help="The authority's address: https://civex.example.com, or "
        "ssh://you@lab-machine/~/projects/birds to reach a project on a machine "
        "you can SSH into (nothing needs to be running there)."
    ),
    invite: str | None = typer.Option(
        None,
        "--invite",
        envvar="CIVEX_SYNC_INVITE",
        help="An invite for this project, if you have one. Leave out to sign in: "
        "a link and code are shown to approve this computer.",
    ),
    no_browser: bool = typer.Option(False, "--no-browser", help=_NO_BROWSER_HELP),
) -> None:
    """Point this project at an authority. An empty project becomes a copy of
    it; a project with data fills an empty authority. Two projects that both
    hold data are refused. Without an invite, this computer asks to join and
    waits until it is approved with the code it shows."""
    c = _ctx()
    try:
        mode = _connect_showing_progress(c, url, invite, no_browser)
    except (SyncError, CivexError) as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(f"[success]Connected ({mode}).[/success]")


@app.command("ssh-serve", hidden=True)
def ssh_serve(
    project: str = typer.Argument(help="The project's folder on this machine."),
    socket: str = typer.Option(..., "--socket", help="Where to listen."),
) -> None:
    """Serve one device that reached this project over SSH. Started by that
    device for an ssh:// address; not run by hand."""
    from civex.server.ssh_end import serve_over_ssh

    raise typer.Exit(serve_over_ssh(project, socket))


@app.command("disconnect")
def disconnect() -> None:
    """Stop following the authority. The data here stays as it is."""
    c = _ctx()
    try:
        c.sync_svc.disconnect(
            on_wait=lambda: console.print(
                "Waiting for the sync already running to finish..."
            )
        )
        c.commit()
    finally:
        c.close()
    console.print("Disconnected.")


@app.command("pause")
def pause() -> None:
    """Stop syncing until resumed. Changes keep being recorded."""
    c = _ctx()
    try:
        c.sync_svc.set_paused(True)
    finally:
        c.close()
    console.print("Sync paused.")


@app.command("resume")
def resume() -> None:
    """Start syncing again."""
    c = _ctx()
    try:
        c.sync_svc.set_paused(False)
    finally:
        c.close()
    console.print("Sync resumed.")


@app.command("conflicts")
def conflicts(
    all_: bool = typer.Option(False, "--all", help="Include ones already settled."),
    record: str = typer.Option(
        None, "--record", help="Only those about this record (its id)."
    ),
) -> None:
    """List values that did not go in as made, with both sides."""
    entity = None
    if record:
        try:
            entity = uuid.UUID(record)
        except ValueError:
            raise _fail(ValueError("That is not a record id"))
    c = _ctx()
    try:
        found = c.sync_svc.conflicts(None if all_ else "open", entity_id=entity)
    finally:
        c.close()
    if not found:
        console.print("No conflicts.")
        return
    table = Table()
    for col in ("Id", "Kind", "What", "Field", "Yours", "Theirs", "State"):
        table.add_column(col)
    for f in found:
        table.add_row(
            str(f.id),
            f.kind,
            escape(f.record_name or f"{f.entity_type} {str(f.entity_id)[:8]}"),
            escape(f.field_label or f.field or (f.message or "")),
            escape(str(f.yours)),
            escape(
                str(f.theirs)
                + (f" ({f.theirs_actor}" if f.theirs_actor else "")
                + (
                    f" via {f.theirs_device}"
                    if f.theirs_actor
                    and f.theirs_device
                    and f.theirs_device != f.theirs_actor
                    else ""
                )
                + (")" if f.theirs_actor else "")
            ),
            f.resolution or f.status,
        )
    console.print(table)


@app.command("resolve")
def resolve(
    conflict_id: str = typer.Argument(None, help="The conflict's id (not with --all)."),
    take: str = typer.Option(
        ...,
        "--take",
        help="'theirs' keeps what the authority has; 'mine' puts your value back as "
        "a new edit; 'value' puts the one given with --value; 'delete' deletes a "
        "record that was deleted there; 'retry' sends a refused change again from "
        "the record as it is now; 'restore_above' brings back the deleted records "
        "a refused record sits under, then sends it again.",
    ),
    value: str = typer.Option(
        None,
        "--value",
        help="With --take value: the value to put in, as JSON (a number, true, a "
        'list, "quoted text"), or plain text.',
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Put your value back even though the record's value has changed again "
        "since the conflict was recorded.",
    ),
    all_: bool = typer.Option(
        False,
        "--all",
        help="Settle every open conflict that offers this way (narrow it with "
        "--kind), not one. Those that don't, or fail their checks, stay open.",
    ),
    kind: str = typer.Option(
        None,
        "--kind",
        help="With --all: only this kind (conflict, rejected, edit_vs_delete or unfit).",
    ),
) -> None:
    """Settle a conflict, or with --all every open one."""
    if all_ == (conflict_id is not None):
        raise _fail(ValueError("Give a conflict id, or --all"))
    if kind and not all_:
        raise _fail(ValueError("--kind goes with --all"))
    if (take == "value") != (value is not None):
        raise _fail(ValueError("--value goes with --take value, and it needs one"))
    if take == "value" and all_:
        raise _fail(ValueError("One value can't settle every conflict: give an id"))
    if all_:
        c = _ctx()
        try:
            report = c.sync_svc.resolve_many(take, kind=kind, force=force)
        except CivexError as e:
            raise _fail(e)
        finally:
            c.close()
        console.print(f"Settled {report.done}.")
        if report.not_offered:
            console.print(
                f"{report.not_offered} left open: they can't be settled with '{take}'."
            )
        for cid, message in report.failed:
            console.print(f"Left open {cid}: {escape(message)}")
        if report.failed:
            raise typer.Exit(1)
        return
    try:
        cid = uuid.UUID(conflict_id)
    except ValueError:
        raise _fail(ValueError("That is not a conflict id"))
    c = _ctx()
    try:
        c.sync_svc.resolve_conflict(cid, take, value=_read_value(value), force=force)
        if take in ("retry", "restore_above"):
            # Settled by the authority's answer, so ask for it now (as the app
            # does): it goes in, or it is refused again and says why.
            try:
                c.sync_svc.sync()
            except SyncError as e:
                console.print(f"Sent again; it goes with the next sync ({e}).")
                return
            left = [x for x in c.sync_svc.conflicts() if x.id == cid]
            console.print(
                f"Refused again: {escape(left[0].message or '')}"
                if left
                else "Sent again, and it went in."
            )
            return
    except CivexError as e:
        raise _fail(e)
    finally:
        c.close()
    console.print("Settled.")


@app.command("reopen")
def reopen(
    conflict_ids: list[str] = typer.Argument(
        ..., help="The ids of conflicts settled by keeping theirs."
    ),
) -> None:
    """Take back 'keep theirs': the conflicts are open again. (Putting your
    value back, deleting or sending again made an edit; undo that from history
    instead.)"""
    try:
        ids = [uuid.UUID(i) for i in conflict_ids]
    except ValueError:
        raise _fail(ValueError("That is not a conflict id"))
    c = _ctx()
    try:
        n = c.sync_svc.reopen_conflicts(ids)
    finally:
        c.close()
    console.print(f"Opened {n} again.")
    if n < len(ids):
        console.print(
            f"{len(ids) - n} not: only conflicts settled by keeping theirs can be."
        )


def _read_value(text: str | None) -> object:
    """A value given on the command line: JSON if it reads as JSON, else the
    text itself."""
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


@authority_app.command("enable")
def authority_enable() -> None:
    """Let invited devices follow this project. Serve them with `civex serve
    --sync-only` behind HTTPS."""
    c = _ctx()
    try:
        c.sync_svc.set_serving(True)
    finally:
        c.close()
    console.print(
        "This project now accepts devices. Invite one with "
        "`civex sync device invite <name>`."
    )


@authority_app.command("library")
def authority_library(
    mode: str = typer.Argument(
        help="off, workflows, or all (a workflow's own files too: code that whoever installs "
        "them runs)."
    ),
) -> None:
    """Say what devices allowed to publish may share through the library."""
    c = _ctx()
    try:
        c.sync_svc.set_library(mode)
    except CivexError as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(f"The library takes: {escape(mode)}.")


@authority_app.command("disable")
def authority_disable() -> None:
    """Stop accepting devices. The devices stay on record."""
    c = _ctx()
    try:
        c.sync_svc.set_serving(False)
    finally:
        c.close()
    console.print("This project no longer accepts devices.")


@device_app.command("invite")
def device_invite(
    name: str = typer.Argument(help="What to call the device."),
    hours: int = typer.Option(INVITE_HOURS, "--hours", help="How long it works."),
) -> None:
    """Invite a device. The invite works once; it is shown once and can't be
    read back. On the device: `civex sync connect <address> --invite <invite>`."""
    c = _ctx()
    try:
        invite, code = c.device_keys.invite(name, hours)
        fingerprint = c.device_keys.fingerprint()
        c.commit()
    except CivexError as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(
        f"Invite for {escape(name)} (shown once, works until {invite.expires_at}):"
        f"\n\n  {code}\n\nThis authority's key: {fingerprint}"
    )


@device_app.command("approve")
def device_approve(
    code: str = typer.Argument(help="The code the device shows (like ABCD-2345)."),
    name: str = typer.Argument(help="What to call the device."),
) -> None:
    """Let in a device that asked to join (`civex sync connect` without an
    invite shows the code). It is a device from now on, as if invited."""
    c = _ctx()
    try:
        device = c.device_keys.approve_login(code, name)
        c.commit()
    except CivexError as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(
        f"[success]{escape(device.name)} may follow this project[/success] "
        f"(key {keys.fingerprint(device.public_key)})."
    )


@device_app.command("deny")
def device_deny(
    code: str = typer.Argument(help="The code the device shows."),
) -> None:
    """Turn away a device that asked to join."""
    c = _ctx()
    try:
        ok = c.device_keys.deny_login(code)
        c.commit()
    finally:
        c.close()
    if not ok:
        raise _fail(ValueError(f"No device is waiting with the code {code}"))
    console.print(f"Denied {escape(code)}.")


@device_app.command("list")
def device_list() -> None:
    """List the devices that joined, the invites waiting, and the devices
    asking to join."""
    c = _ctx()
    try:
        devices = c.device_keys.list_devices()
        invites = c.device_keys.pending_invites()
        logins = c.device_keys.pending_logins()
    finally:
        c.close()
    table = Table()
    for col in ("Name", "Key", "Joined", "Last seen", "State", "Publishes"):
        table.add_column(col)
    for d in devices:
        table.add_row(
            d.name,
            keys.fingerprint(d.public_key),
            d.created_at,
            d.last_seen_at or "never",
            "revoked" if d.revoked_at else "active",
            "yes" if d.may_publish and not d.revoked_at else "",
        )
    for i in invites:
        table.add_row(i.name, "", "", "", f"invited, until {i.expires_at}", "")
    for r in logins:
        table.add_row(
            f"code {r.user_code}",
            keys.fingerprint(r.public_key),
            "",
            "",
            f"asking to join, until {r.expires_at}",
            "",
        )
    console.print(table)


@device_app.command("cancel")
def device_cancel(name: str = typer.Argument(help="The device's name.")) -> None:
    """Cancel a device's invite before it is used."""
    c = _ctx()
    try:
        ok = c.device_keys.cancel_invite(name)
        c.commit()
    finally:
        c.close()
    if not ok:
        raise _fail(ValueError(f"No invite waiting for {name}"))
    console.print(f"Cancelled the invite for {escape(name)}.")


@device_app.command("revoke")
def device_revoke(name: str = typer.Argument(help="The device's name.")) -> None:
    """Stop a device syncing, at once."""
    c = _ctx()
    try:
        ok = c.device_keys.revoke_device(name)
        c.commit()
    finally:
        c.close()
    if not ok:
        raise _fail(ValueError(f"No active device named {name}"))
    console.print(f"Revoked {escape(name)}.")


@device_app.command("allow-publish")
def device_allow_publish(name: str = typer.Argument(help="The device's name.")) -> None:
    """Let a device publish to the library (`civex sync authority library` says
    what it may publish)."""
    _set_publish(name, True)


@device_app.command("deny-publish")
def device_deny_publish(name: str = typer.Argument(help="The device's name.")) -> None:
    """Stop a device publishing to the library. What it published stays."""
    _set_publish(name, False)


def _set_publish(name: str, allowed: bool) -> None:
    c = _ctx()
    try:
        ok = c.device_keys.allow_publish(name, allowed)
        c.commit()
    finally:
        c.close()
    if not ok:
        raise _fail(ValueError(f"No active device named {name}"))
    console.print(
        f"{escape(name)} {'may' if allowed else 'may no longer'} publish to the library."
    )


def _clone_release(
    url: str, release: str, path: Path | None, token: str | None, writable: bool
) -> None:
    """`civex clone <repo-url> --release NAME`: download the release's bundle
    (records and files, to a temporary file in chunks), then read it into a
    new project. The project is left read-only unless `writable`."""
    import tempfile

    from rich.progress import (
        BarColumn,
        DownloadColumn,
        Progress,
        TextColumn,
        TransferSpeedColumn,
    )

    from civex.cli.init import _init_working
    from civex.config import load_config, save_config
    from civex.domain.bundle import BundleError
    from civex.services.release_fetch import fetch_release_bundle

    parts = [p for p in url.rstrip("/").split("/") if p]
    if parts and parts[-1] == "data" and len(parts) > 1:
        parts.pop()  # a hub's address ends in /data: name the repository
    target = (path or Path(f"{(parts or ['civex-project'])[-1]}-{release}")).resolve()
    if (target / "_civex").exists():
        raise _fail(
            ValueError(f"{target} is already a civex project: clone into a new folder")
        )
    with tempfile.TemporaryDirectory(prefix="civex-release-") as scratch:
        bundle = Path(scratch) / "release.civex.zip"
        try:
            with Progress(
                TextColumn("Downloading"),
                BarColumn(),
                DownloadColumn(),
                TransferSpeedColumn(),
                console=console,
            ) as bar:
                task = bar.add_task("download", total=None)

                def advance(done: int, total: int | None) -> None:
                    bar.update(task, completed=done, total=total)

                fetch_release_bundle(url, release, bundle, token, advance)
        except SyncError as e:
            raise _fail(e)
        made = not target.exists()
        origin = Path.cwd()
        try:
            target.mkdir(parents=True, exist_ok=True)
            _init_working(target, use_sqlite=True)
            os.chdir(target)
            c = _ctx()
            try:
                # Code from a stranger is not installed: the data is what a
                # release is.
                result = c.bundle_svc.import_bundle(
                    bundle, install_code=False, copy=True
                )
                c.commit()
            finally:
                c.close()
        except BaseException as e:
            os.chdir(origin)
            # Leave nothing half made (whatever stopped it, an interrupt
            # included): a retry into the same place must work.
            shutil.rmtree(target / "_civex", ignore_errors=True)
            if made:
                shutil.rmtree(target, ignore_errors=True)
            if isinstance(e, (BundleError, CivexError)):
                raise _fail(e)
            raise
    if not writable:
        os.chdir(target)
        config = load_config()
        config.project.read_only = True
        save_config(config)
    from civex.cli.bundle import _print_result

    _print_result(result)
    console.print(
        f"[success]Release {escape(release)} cloned into {target}"
        f"{'' if writable else ' (read-only)'}.[/success]"
    )


def clone(
    url: str = typer.Argument(help="The authority's address."),
    path: Path = typer.Argument(
        None, help="Where to put the copy (default: a new folder here)."
    ),
    invite: str | None = typer.Option(
        None,
        "--invite",
        envvar="CIVEX_SYNC_INVITE",
        help="An invite for this project, if you have one. Leave out to sign in: "
        "a link and code are shown to approve, and the copy starts once it is.",
    ),
    no_browser: bool = typer.Option(False, "--no-browser", help=_NO_BROWSER_HELP),
    release: str | None = typer.Option(
        None,
        "--release",
        help="Instead of following the repository, make a new project from one "
        "of its releases: its bundle, with the files, is downloaded and read in. "
        "Nothing is connected and nothing syncs.",
    ),
    token: str | None = typer.Option(
        None,
        "--token",
        envvar="CIVEX_TOKEN",
        help="With --release: the host's access token, for a private repository.",
    ),
    writable: bool = typer.Option(
        False,
        "--writable",
        help="With --release: allow changes to the new project (it starts "
        "read-only, a copy to read and cite).",
    ),
) -> None:
    """Make a new project that is a copy of an authority's, and keep it in step.
    Without an invite, this computer signs in as a device: it shows a code (and
    the page to enter it at, when the server has one), waits for approval, then
    copies. With --release NAME, make a new project from that release of the
    repository instead: a frozen copy, read-only by default, never in step with
    anything (over plain HTTPS the same as downloading the bundle and running
    `civex bundle import`)."""
    from civex.cli.init import _init_working

    if release is not None:
        _clone_release(url, release, path, token, writable)
        return

    target = (
        path or Path(url.rstrip("/").rsplit("/", 1)[-1] or "civex-project")
    ).resolve()
    target.mkdir(parents=True, exist_ok=True)
    resuming = (target / "_civex").exists()  # an earlier attempt stopped part way
    if not resuming:
        _init_working(target, use_sqlite=True)
    os.chdir(target)
    c = _ctx()
    try:
        if resuming:
            # Only pick up a copy that holds nothing of its own and isn't
            # following another authority: never connect live data to a stranger.
            followed = c.sync_svc.status().remote
            if (followed and followed.rstrip("/") != url.strip().rstrip("/")) or (
                not followed and c.schema_svc.list_all()
            ):
                raise _fail(
                    ValueError(
                        f"{target} is already a civex project: clone into a new folder"
                    )
                )
        _connect_showing_progress(c, url, invite, no_browser)
    except (SyncError, CivexError) as e:
        raise _fail(e)
    finally:
        c.close()
    console.print(f"[success]Cloned into {target}.[/success]")


auth_app = typer.Typer(help="This computer's sign-in to the project's authority.")


@auth_app.command("status")
def auth_status() -> None:
    """Show the authority this project follows, this device's name and id,
    whether it has joined, and the last sync error."""
    c = _ctx()
    try:
        who = c.sync_svc.identity()
    finally:
        c.close()
    if not who.remote:
        console.print("Not following an authority.")
        return
    console.print(f"Authority   {escape(who.remote)}")
    console.print(f"Device      {escape(who.device_name or 'unknown')}")
    console.print(f"Device id   {who.device_id or 'none yet'}")
    console.print(f"Joined      {'yes' if who.joined else 'no'}")
    if who.last_error:
        console.print(
            f"[warning]Last sync error  {escape(who.last_error)}"
            + (f" ({who.last_error_at})" if who.last_error_at else "")
            + "[/warning]"
        )
    else:
        console.print("Last sync error  none")


@app.command("cancel")
def cancel(
    shas: list[str] = typer.Argument(
        None, help="The files whose transfer to cancel (by hash)."
    ),
    every: bool = typer.Option(
        False, "--all", help="Cancel every upload and download queued now."
    ),
    direction: str | None = typer.Option(
        None,
        "--direction",
        help="up or down. Without it, a file on this computer is an upload "
        "and one not here a download.",
    ),
) -> None:
    """Cancel file transfers: an upload stops at its next part and the file
    stays on this computer, a download stops and the file stays on the
    server. They stay that way until sent or fetched again (`civex sync send`,
    `civex sync fetch`, or opening the file). With --all, everything queued
    now is cancelled; files added later move as usual. Nothing is deleted."""
    if not shas and not every:
        raise _fail(ValueError("Name the files to cancel, or use --all."))
    if direction not in (None, "up", "down"):
        raise _fail(ValueError("--direction is up or down."))
    c = _ctx()
    try:
        if not c.sync_svc.fetches_files:
            raise _fail(ValueError("This project doesn't follow an authority."))
        if every:
            up, down = c.sync_svc.stop_all_files()
            console.print(f"Cancelled {up} upload(s) and {down} download(s).")
        else:
            change = c.sync_svc.cancel_files(list(shas), direction)
            console.print(f"Cancelled {change.changed} transfer(s).")
            _unknown(change.unknown, "no record here cites")
    except (ValueError, CivexError) as e:
        raise _fail(e)
    finally:
        c.close()


def _lifted(change: HoldChange) -> None:
    if change.changed:
        console.print(f"{change.changed} cancelled file(s) go again.")
    _unknown(change.unknown, "weren't cancelled")


def _unknown(shas: list[str], why: str) -> None:
    if shas:
        console.print(
            f"[warning]{len(shas)} hash(es) {why}: "
            f"{', '.join(s[:12] for s in shas[:5])}"
            f"{' …' if len(shas) > 5 else ''}[/warning]"
        )
