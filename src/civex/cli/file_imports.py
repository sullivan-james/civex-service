"""`civex import-files`: bring a folder of files in as records, the same
import the app's Bring in files page runs (`FileImportService`)."""

from __future__ import annotations

import signal
import threading
from dataclasses import replace
from typing import Any, Optional

import typer
from rich.markup import escape
from rich.table import Table

from civex.cli.utils import format_bytes, get_ctx
from civex.console import console
from civex.domain import file_import as fi
from civex.domain.exceptions import CivexError
from civex.domain.path_fields import FieldRule
from civex.services.file_import_runs import RunInfo

app = typer.Typer(
    help="Bring a folder of files in as records, with fields read from the "
    "folder and file names. Saved imports run again on another folder with "
    "the same layout.",
    no_args_is_help=True,
)

_CHOICE_HELP = {
    fi.SAME_FILE_SAME_VALUES: "A file already in the collection with the same values: skip or add.",
    fi.SAME_FILE_OTHER_VALUES: "A file already in the collection with other values: leave (out, to decide later) or add.",
    fi.SAME_VALUES_OTHER_FILE: "A record with the same values holds another file (a changed file): leave, replace or add.",
}


def _fail(e: CivexError | str) -> None:
    console.print(f"[error]{escape(str(e))}[/error]")
    raise typer.Exit(1)


def _rules_table(
    rules: list[FieldRule], examples: dict[str, list[Any]] | None = None
) -> Table:
    table = Table(box=None)
    table.add_column("Field")
    table.add_column("Type")
    table.add_column("From")
    if examples is not None:
        table.add_column("Examples")
    for r in rules:
        row = [r.field, r.dtype, r.where or "; ".join(r.patterns)]
        if examples is not None:
            row.append(", ".join(str(v) for v in examples.get(r.field, [])))
        table.add_row(*map(escape, row))
    return table


@app.command("scan")
def scan(folder: str = typer.Argument(help="A folder on this computer.")) -> None:
    """Say what a folder holds (names and sizes only, nothing is opened) and
    the fields its folder and file names suggest."""
    ctx = get_ctx()
    try:
        s = ctx.file_import_svc.scan(folder)
        console.print(
            f"{s.files:,} files in {s.folders:,} folders, {format_bytes(s.bytes)} "
            f"({s.seconds:.1f} s)"
            + (f"; {s.unreadable} could not be read" if s.unreadable else "")
        )
        for g in s.extensions[:8]:
            console.print(
                f"  {g.name or '(none)'}  {g.files:,} files, {format_bytes(g.bytes)}"
            )
        for p in ctx.file_import_svc.propose(s.samples):
            console.print(
                f"\n[bold]{escape(p.shape)}[/bold]  ({p.samples} of the samples)"
            )
            console.print(
                _rules_table(
                    [f.rule for f in p.fields],
                    {f.rule.field: f.examples for f in p.fields},
                )
            )
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


def _parse_pairs(values: list[str], what: str) -> dict[str, str]:
    out = {}
    for v in values:
        key, eq, value = v.partition("=")
        if not eq or not key or not value:
            _fail(f"{what} takes FIELD=VALUE (got '{v}').")
        out[key] = value
    return out


@app.command("new")
def new(
    name: str = typer.Argument(help="What the import is called."),
    folder: str = typer.Argument(help="A folder to learn the layout from."),
    collection: str = typer.Option(
        ...,
        "--collection",
        "-c",
        help="The collection the records go in (it must exist).",
    ),
    kind: str = typer.Option(
        ..., "--kind", "-k", help="The kind of record (made when it isn't there)."
    ),
    file_field: str = typer.Option(
        "file",
        "--file-field",
        help="The file field each file goes in (made when missing).",
    ),
    ext: list[str] = typer.Option(
        [], "--ext", help="Only files with this extension (.tif); repeat for more."
    ),
    only_folder: list[str] = typer.Option(
        [], "--folder", help="Only this top-level folder; repeat for more."
    ),
    drop: list[str] = typer.Option([], "--drop", help="Leave out a proposed field."),
    rename: list[str] = typer.Option(
        [],
        "--rename",
        help="Fill another field: OLD=NEW (KIND.FIELD for a record above).",
    ),
    type_: list[str] = typer.Option(
        [], "--type", help="Read a field as another type: FIELD=integer."
    ),
    set_: list[str] = typer.Option(
        [],
        "--set",
        help="Give every new record a value: FIELD=VALUE, or KIND.FIELD=VALUE "
        "for a record above.",
    ),
    same_file: str = typer.Option(
        fi.SKIP, "--same-file", help=_CHOICE_HELP[fi.SAME_FILE_SAME_VALUES]
    ),
    same_file_other: str = typer.Option(
        fi.LEAVE,
        "--same-file-other-values",
        help=_CHOICE_HELP[fi.SAME_FILE_OTHER_VALUES],
    ),
    changed: str = typer.Option(
        fi.LEAVE, "--changed-file", help=_CHOICE_HELP[fi.SAME_VALUES_OTHER_FILE]
    ),
    track: bool = typer.Option(
        False,
        "--track",
        help="Leave the files where they are: Civex fingerprints them and uses "
        "them from their drive, read only (see `civex store tracked`).",
    ),
) -> None:
    """Make a saved import from what a folder's names show: the fields that
    vary between its files, read from the most common layout. Check them, and
    correct with --drop, --rename and --type."""
    ctx = get_ctx()
    try:
        s = ctx.file_import_svc.scan(folder)
        extensions = [e.lower() if e.startswith(".") else f".{e.lower()}" for e in ext]
        samples = [
            p
            for p in s.samples
            if not extensions or any(p.lower().endswith(e) for e in extensions)
        ]
        proposals = ctx.file_import_svc.propose(samples)
        if not proposals:
            _fail("No files to learn from.")
        renames, types = _parse_pairs(rename, "--rename"), _parse_pairs(type_, "--type")
        rules = []
        for f in proposals[0].fields:
            r = f.rule
            if r.field in drop:
                continue
            r = replace(
                r,
                field=renames.get(r.field, r.field),
                dtype=types.get(r.field, r.dtype),
            )
            rules.append(r)
        given: dict[str, dict[str, dict[str, Any]]] = {}
        for name_, value in _parse_pairs(set_, "--set").items():
            above, field = fi.split_field(name_)
            of = given.setdefault(above or kind, {}).setdefault(fi.ALL, {"values": {}})
            of["values"][field] = value
        spec = fi.FileImportSpec(
            given=given,
            name=name,
            collection=collection,
            kind=kind,
            kind_label=kind.replace("_", " ").capitalize(),
            file_field=file_field,
            create_file_field=True,
            rules=rules,
            extensions=extensions,
            folders=only_folder,
            duplicates={
                fi.SAME_FILE_SAME_VALUES: same_file,
                fi.SAME_FILE_OTHER_VALUES: same_file_other,
                fi.SAME_VALUES_OTHER_FILE: changed,
            },
            last_folder=folder,
            keep=fi.TRACK if track else fi.COPY,
        )
        key = ctx.file_import_svc.save(spec)
        console.print(
            f"Saved as [bold]{key}[/bold], from {escape(proposals[0].shape)}:"
        )
        console.print(_rules_table(rules))
        console.print(f"Next: civex import-files check {key} {escape(folder)}")
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("list")
def list_saved() -> None:
    """The saved imports."""
    ctx = get_ctx()
    try:
        table = Table(box=None)
        for col in ("Key", "Name", "Into", "Runs", "Last folder"):
            table.add_column(col)
        for s in ctx.file_import_svc.list_saved():
            table.add_row(
                s.key,
                escape(s.spec.name),
                escape(f"{s.spec.kind} in {s.spec.collection}"),
                str(s.runs),
                escape(s.spec.last_folder or ""),
            )
        console.print(table)
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("show")
def show(key: str = typer.Argument(help="A saved import.")) -> None:
    """A saved import's rules and choices."""
    ctx = get_ctx()
    try:
        spec = ctx.file_import_svc.get_saved(key)
        console.print(
            f"[bold]{escape(spec.name)}[/bold]: {spec.kind} records in {spec.collection}, file in {spec.file_field}"
        )
        if spec.extensions or spec.folders:
            console.print(f"Only: {', '.join(spec.extensions + spec.folders)}")
        console.print(_rules_table(spec.rules))
        for case, choice in spec.duplicates.items():
            console.print(f"  {case}: {choice}")
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("delete")
def delete(key: str = typer.Argument(help="A saved import.")) -> None:
    """Forget a saved import (its records stay)."""
    ctx = get_ctx()
    try:
        ctx.file_import_svc.delete_saved(key)
        console.print(f"Deleted {key}.")
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("check")
def check(
    key: str = typer.Argument(help="A saved import."),
    folder: str = typer.Argument(help="The folder to bring in."),
) -> None:
    """What running a saved import on a folder would do, before anything is
    copied (or read, for files left where they are)."""
    ctx = get_ctx()
    try:
        c = ctx.file_import_svc.check(ctx.file_import_svc.get_saved(key), folder)
        _say_check(c)
        _say_levels(ctx, key, c)
        if c.problems:
            raise typer.Exit(1)
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


def _say_check(c: Any) -> None:
    verb = "read" if c.track else "copy"
    console.print(f"{c.files:,} files fit, {format_bytes(c.bytes)} at most to {verb}")
    if c.estimate_seconds:
        console.print(
            f"About {_duration(c.estimate_seconds)} at {format_bytes(c.read_rate)}/s"
        )
    if c.room is not None:
        line = f"Room: {format_bytes(c.room.connected_bytes)} on drives connected now"
        if c.room.offline:
            line += f", {format_bytes(c.room.with_offline_bytes)} with those offline"
            if c.room.offline_unknown:
                line += f" (unknown on {', '.join(c.room.offline_unknown)})"
        console.print(line)
    console.print(f"Sent to the host: {format_bytes(c.sends_to_host_bytes)} at most")
    if c.unfit:
        console.print(f"{c.unfit:,} files don't fit the rules:")
        for g in c.unfit_groups[:5]:
            console.print(
                f"  {g.files:,}: {escape(g.reason)}, e.g. {escape(g.examples[0])}"
            )
    for w in c.warnings:
        console.print(f"[warning]{escape(w)}[/warning]")
    for p in c.problems:
        console.print(f"[error]{escape(p)}[/error]")


def _say_levels(ctx: Any, key: str, c: Any) -> None:
    spec = ctx.file_import_svc.get_saved(key)
    for level in c.levels:
        if level.records:
            console.print(f"{level.kind}: {level.new:,} new, {level.there:,} there")
        needs = ctx.file_import_svc.still_needs(spec, level)
        if needs:
            console.print(
                f"[warning]New {level.kind} records need: {', '.join(needs)}[/warning]"
            )


def _duration(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def _confirm(size: int, yes: bool, track: bool = False) -> int | None:
    if size <= fi.CONFIRM_ABOVE:
        return None
    verb = "reads" if track else "copies"
    if not yes and not typer.confirm(f"This {verb} up to {format_bytes(size)}. Start?"):
        raise typer.Exit(1)
    return size


def _tracks(info: RunInfo) -> bool:
    """The run keeps its files where they are (reads, not copies)."""
    return info.spec.get("keep") == fi.TRACK


def _go(ctx: Any, info: RunInfo, yes: bool) -> None:
    """Run in the foreground; Ctrl-C stops at the next chunk, to carry on later.
    The run counts what it will copy first (one walk); a large copy is asked
    about then, and carries on from the count."""
    done = _foreground(ctx, info)
    if done.needs_confirm:
        confirm = _confirm(done.needs_confirm, yes, _tracks(done))
        done = _foreground(
            ctx, ctx.file_import_svc.resume(done.id, confirm_bytes=confirm)
        )
    _said(done)


def _foreground(ctx: Any, info: RunInfo) -> RunInfo:
    from rich.progress import (
        BarColumn,
        DownloadColumn,
        Progress,
        TextColumn,
        TimeRemainingColumn,
    )

    stop = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        with Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            DownloadColumn(),
            TimeRemainingColumn(),
            console=console,
        ) as bar:
            doing = "Reading" if _tracks(info) else "Copying"
            task = bar.add_task(doing, total=max(info.total_bytes, 1))

            def told(i: RunInfo) -> None:
                bar.update(
                    task,
                    description=doing
                    if i.counted
                    else f"Counting: {i.total_files:,} files",
                    total=max(i.total_bytes, 1),
                    completed=i.done_bytes if i.counted else 0,
                )

            done = ctx.file_import_svc.run(
                info.id, should_stop=stop.is_set, progress=told
            )
    finally:
        signal.signal(signal.SIGINT, previous)
    return done


def _said(done: RunInfo) -> None:
    counts = ", ".join(f"{n:,} {state}" for state, n in sorted(done.counts.items()))
    console.print(f"{done.status.capitalize()}: {counts or 'nothing'}")
    if done.error:
        console.print(f"[error]{escape(done.error)}[/error]")
    if done.status == "stopped" and not done.needs_confirm:
        console.print(f"Carry on: civex import-files resume {done.id}")
    if done.counts.get("left"):
        console.print(f"Left for you: civex import-files left {done.id}")


@app.command("run")
def run(
    key: str = typer.Argument(help="A saved import."),
    folder: Optional[str] = typer.Argument(
        None, help="The folder to bring in (default: where it last ran)."
    ),
    try_: Optional[int] = typer.Option(None, "--try", help="Only the first N files."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Don't ask before a large copy."
    ),
    track: bool = typer.Option(
        False,
        "--track",
        help="Leave the files where they are (fingerprinted, used from their "
        "drive, read only), whatever the saved import says.",
    ),
    read_limit: Optional[float] = typer.Option(
        None,
        "--read-limit",
        min=0.1,
        help="Files left where they are are read at most this many MB a second.",
    ),
) -> None:
    """Copy the folder's files into Civex storage, or with --track fingerprint
    them where they are, and make their records. Ctrl-C stops it; `resume`
    carries on where it stopped."""
    ctx = get_ctx()
    try:
        spec = ctx.file_import_svc.get_saved(key)
        if track:
            spec = replace(spec, keep=fi.TRACK)
        where = folder or spec.last_folder
        if not where:
            _fail("Say which folder.")
        assert where is not None
        info = ctx.file_import_svc.start(
            spec,
            where,
            limit=try_,
            saved=key,
            read_limit=int(read_limit * 1_000_000) if read_limit else None,
        )
        _go(ctx, info, yes)
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("resume")
def resume(
    run_id: str = typer.Argument(help="A run that stopped."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Don't ask before a large copy."
    ),
) -> None:
    """Carry on a stopped run where it stopped."""
    ctx = get_ctx()
    try:
        info = ctx.file_import_svc.run_info(run_id)
        confirm = (
            _confirm(info.needs_confirm, yes, _tracks(info))
            if info.needs_confirm
            else None
        )
        _go(ctx, ctx.file_import_svc.resume(run_id, confirm_bytes=confirm), yes)
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("runs")
def runs(
    key: Optional[str] = typer.Argument(None, help="Only this saved import's runs."),
) -> None:
    """The latest runs."""
    ctx = get_ctx()
    try:
        ctx.file_import_svc.offered()
        table = Table(box=None)
        for col in ("Run", "Import", "Folder", "Status", "Files"):
            table.add_column(col)
        for r in ctx.file_import_svc.runs.list(saved=key):
            counts = ", ".join(f"{n:,} {s}" for s, n in sorted(r.counts.items()))
            table.add_row(r.id, r.saved or "", escape(r.folder), r.status, counts)
        console.print(table)
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("left")
def left(
    run_id: str = typer.Argument(help="A run."),
    case: Optional[str] = typer.Option(
        None, "--case", help="Only files left out in this case."
    ),
) -> None:
    """The files a run left out for you, and those that didn't fit or couldn't be read."""
    ctx = get_ctx()
    try:
        after = ""
        while True:
            page = ctx.file_import_svc.left_out(run_id, case, after)
            for row in page:
                console.print(
                    f"{row.state:7} {row.case or '':24} {escape(row.path)}  {escape(row.reason or '')}"
                )
            if len(page) < 100:
                break
            after = page[-1].path
    except CivexError as e:
        _fail(e)
    finally:
        ctx.close()


@app.command("decide")
def decide(
    run_id: str = typer.Argument(help="A run."),
    case: str = typer.Argument(
        help=f"{fi.SAME_FILE_OTHER_VALUES} or {fi.SAME_VALUES_OTHER_FILE}."
    ),
    choice: str = typer.Argument(
        help="add, replace (a changed file), or leave (out for good)."
    ),
) -> None:
    """Do one thing with every file a run left out for you in a case."""
    ctx = get_ctx()
    stop = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        got = ctx.file_import_svc.decide(run_id, case, choice, stop.is_set)
        if stop.is_set():
            console.print("Stopped: run it again to do the rest.")
        console.print(
            ", ".join(f"{n:,} {s}" for s, n in sorted(got.items()))
            or "Nothing to decide."
        )
    except CivexError as e:
        _fail(e)
    finally:
        signal.signal(signal.SIGINT, previous)
        ctx.close()
