from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import typer
from rich.markup import escape
from rich.table import Table

from civex.cli.utils import format_bytes, get_ctx
from civex.console import console
from civex.domain.sync import SyncError
from civex.domain.exceptions import CivexError
from civex.domain.file_access import (
    EXPORT_MODES,
    FilePlan,
    FileSelection,
    FilesUnavailableError,
    LAYOUT_TREE,
    LAYOUTS,
    LinksNotPossibleError,
)
from civex.domain.query import RecordQuery
from civex.domain.tables import FORMATS, TableSpec

app = typer.Typer(
    help="Reach stored files by name and folder, the way the records are arranged",
    no_args_is_help=True,
)


def _selection(
    collection: Optional[str],
    schema: Optional[str],
    under: Optional[str],
    fields: Optional[list[str]],
    where: Optional[list[str]],
    search: Optional[str],
    view: Optional[str] = None,
    layout: Optional[str] = None,
    export: Optional[str] = None,
    table: Optional[str] = None,
    columns: Optional[list[str]] = None,
    no_files: bool = False,
) -> FileSelection:
    selection = _files_selection(
        collection, schema, under, fields, where, search, view, layout, export
    )
    if table:
        if table not in FORMATS:
            console.print(
                f"[error]--table must be one of: {', '.join(FORMATS)}[/error]"
            )
            raise typer.Exit(1)
        selection.tables = [TableSpec(table, columns or None)]
    elif columns:
        console.print("[error]--column needs --table FORMAT.[/error]")
        raise typer.Exit(1)
    if no_files:
        if not selection.tables:
            console.print("[error]--no-files needs --table FORMAT.[/error]")
            raise typer.Exit(1)
        selection.files = False
    return selection


def _files_selection(
    collection: Optional[str],
    schema: Optional[str],
    under: Optional[str],
    fields: Optional[list[str]],
    where: Optional[list[str]],
    search: Optional[str],
    view: Optional[str] = None,
    layout: Optional[str] = None,
    export: Optional[str] = None,
) -> FileSelection:
    if export:
        # An export saved with a schema: its kind, fields, filter and layout. The
        # collection (--in) and/or record (--under) it is run on are given here.
        if "/" not in export:
            console.print("[error]--export is `schema/name`, e.g. site/photos.[/error]")
            raise typer.Exit(1)
        schema_name, _, export_name = export.partition("/")
        ctx = get_ctx()
        try:
            definition = ctx.export_def_svc.get(schema_name, export_name)
            run = ctx.export_def_svc.selection(
                definition, collection=collection, within=under
            )
        except CivexError as e:
            console.print(f"[error]{escape(str(e))}[/error]")
            raise typer.Exit(1)
        finally:
            ctx.close()
        if layout:
            run.layout = layout
        return run
    if view:
        # A saved view is a preset: its filter, its file columns and its layout.
        if "/" not in view:
            console.print("[error]--view is `schema/view`, e.g. sample/photos.[/error]")
            raise typer.Exit(1)
        schema_name, _, view_name = view.partition("/")
        ctx = get_ctx()
        try:
            selection = ctx.view_svc.file_selection(schema_name, view_name)
        except CivexError as e:
            console.print(f"[error]{escape(str(e))}[/error]")
            raise typer.Exit(1)
        finally:
            ctx.close()
        if selection is None:
            console.print(
                f"[error]The view '{escape(view)}' has no file columns.[/error]"
            )
            raise typer.Exit(1)
        selection.query.collection = collection
        selection.query.within = under
        if layout:
            selection.layout = layout
        return selection
    if not (collection or schema or under):
        console.print(
            "[error]Say which files: give --in, --schema, --under, --view or "
            "--export.[/error]"
        )
        raise typer.Exit(1)
    return FileSelection(
        query=RecordQuery(
            collection=collection,
            schema=schema,
            within=under,
            where=where or [],
            search=search,
        ),
        fields=fields or None,
        layout=layout or LAYOUT_TREE,
    )


_IN = typer.Option(None, "--in", "-c", help="Only this collection")
_SCHEMA = typer.Option(None, "--schema", "-s", help="Only records of this schema")
_UNDER = typer.Option(
    None,
    "--under",
    "-u",
    help="A record (id or prefix): its files and those of everything beneath it. "
    "Paths start below it. With --schema, only that schema's records.",
)
_FIELD = typer.Option(
    None, "--field", "-f", help="Only this file field (repeat for several)"
)
_WHERE = typer.Option(None, "--where", "-w", help="Filter: field=value (repeatable)")
_SEARCH = typer.Option(None, "--search", help="Text to find in the records' values")
_VIEW = typer.Option(
    None,
    "--view",
    help="A saved view, as schema/view: its filter, its file columns and its "
    "layout (--in/--under still narrow it).",
)
_EXPORT = typer.Option(
    None,
    "--export",
    "-e",
    help="An export saved with a schema, as schema/name (see `civex schema "
    "exports`): its kind, file fields, filter and layout. Run it in a collection "
    "(--in) and/or within a record (--under).",
)
_TABLE = typer.Option(
    None,
    "--table",
    "-t",
    help=f"Also make a table of the records, one per kind of record, named for the "
    f"kind (Samples.csv). One of: {', '.join(FORMATS)}.",
)
_COLUMN = typer.Option(
    None,
    "--column",
    "-C",
    help="A column of the table (repeat for several, in order): a field, a "
    "ref_field.target_field join, or id/schema/created_at/updated_at. Default: "
    "the id and every field.",
)
_NO_FILES = typer.Option(
    False, "--no-files", help="Make the table alone, without the files."
)
_ON = typer.Option(
    None,
    "--on",
    help="Only files in this place: a drive's name, 'server' (only on the "
    "server), 'missing', 'here' (on a drive that can be read now) or "
    "'unreachable'",
)
_NAME = typer.Option(
    None, "--name", help="Only files whose name, or whose record's name, has this"
)
_LAYOUT = typer.Option(
    None,
    "--layout",
    help="tree: a folder per record above each file (default); grouped: the "
    "folders above, but the records holding the files gathered into one folder "
    "named for their kind (Site/Visit/Samples); flat: every file in "
    f"one folder. One of: {', '.join(LAYOUTS)}.",
)


def _print_unreachable(plan: FilePlan) -> None:
    console.print(f"[warning]{escape(plan.summary())}[/warning]")
    for g in plan.unavailable:
        where = f"'{escape(g.label or g.volume)}'" if g.volume else "no known drive"
        console.print(
            f"  • {g.files} file(s) on {where}: {escape(g.reason or g.state)}"
        )
        if g.fix:
            console.print(f"    {escape(g.fix)}")
        if g.records:
            console.print(f"    records: {escape(', '.join(g.records))}")


@app.command("list")
def files_list(
    collection: Optional[str] = _IN,
    schema: Optional[str] = _SCHEMA,
    under: Optional[str] = _UNDER,
    field: Optional[list[str]] = _FIELD,
    where: Optional[list[str]] = _WHERE,
    search: Optional[str] = _SEARCH,
    view: Optional[str] = _VIEW,
    export: Optional[str] = _EXPORT,
    layout: Optional[str] = _LAYOUT,
    on: Optional[str] = _ON,
    name: Optional[str] = _NAME,
    paths: bool = typer.Option(
        False,
        "--paths",
        help="Print where each reachable file is on disk, one per line, for scripts",
    ),
) -> None:
    """List the files of some records by the path they would have as folders.

    Shows what can be reached now. A file on a drive that isn't connected is
    listed with the drive's name instead of a path.
    """
    selection = _selection(
        collection, schema, under, field, where, search, view, layout, export
    )
    ctx = get_ctx()
    try:
        plan = ctx.file_access_svc.plan(selection, with_sources=paths)
        label = ctx.config.store_config.label_of
        if on or name:
            picked = ctx.file_access_svc.chosen(selection, on, name)
            keep = {(i.record_id, i.field, i.sha256) for i in picked}
            plan.items = [
                i for i in plan.items if (i.record_id, i.field, i.sha256) in keep
            ]
    except CivexError as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()

    if paths:
        for item in plan.items:
            if item.source:
                typer.echo(item.source)
        if not plan.complete:
            _print_unreachable(plan)
        return
    if not plan.items:
        console.print("[dim]No files.[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    table.add_column("Path")
    table.add_column("Size", justify="right")
    table.add_column("Where")
    for item in plan.items:
        drive = label(item.volume) if item.volume else ""
        where_text = (
            escape(drive)
            if item.available
            else f"[warning]{escape(drive or 'not stored')} (unavailable)[/warning]"
        )
        table.add_row(escape(item.path), format_bytes(item.size), where_text)
    console.print(table)
    console.print(f"[dim]{plan.total} file(s), {format_bytes(plan.bytes)}[/dim]")
    if not plan.complete:
        _print_unreachable(plan)


def _missing_picked(pool: list[str], pick: str | None) -> list[str]:
    """The files an option names: `all`, or one by hash (or the start of it)."""
    if pick == "all":
        return pool
    found = [s for s in pool if pick and s.startswith(pick)]
    if not found:
        console.print(f"[error]No such missing file: '{escape(pick or '')}'.[/error]")
        raise typer.Exit(1)
    if len(found) > 1:
        console.print(
            f"[error]'{escape(pick or '')}' starts {len(found)} missing files: "
            "give more of the hash, or `all`.[/error]"
        )
        raise typer.Exit(1)
    return found


@app.command("missing")
def files_missing(
    ignore: Optional[str] = typer.Option(
        None,
        "--ignore",
        help="Stop warning about a missing file: its hash (or the start of it), "
        "or `all`. The records keep citing it. Reversible with --unignore.",
    ),
    unignore: Optional[str] = typer.Option(
        None, "--unignore", help="Warn about an ignored file again: hash, or `all`."
    ),
    remove: Optional[str] = typer.Option(
        None,
        "--remove",
        help="Clear a missing file (hash, or `all`) from the records citing it, "
        "as an ordinary edit (history, sync) that Activity can undo.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="With --remove: say what would change, and change nothing.",
    ),
) -> None:
    """List files records cite that this project never stored and nothing can
    supply (not on any drive here, nor on the server), by collection and field.

    Only these are ever ignored or removed: never a file that exists here or on
    the server. A record whose required field would be left empty is left as it
    is and named.
    """
    if sum(o is not None for o in (ignore, unignore, remove)) > 1:
        console.print("[error]Give one of --ignore, --unignore, --remove.[/error]")
        raise typer.Exit(1)
    if dry_run and remove is None:
        console.print("[error]--dry-run goes with --remove.[/error]")
        raise typer.Exit(1)
    ctx = get_ctx()
    try:
        svc = ctx.sync_svc
        if unignore is not None:
            held = sorted(svc.ignored_missing())
            n = svc.unignore_missing(_missing_picked(held, unignore))
            console.print(f"Warning again about {n} file(s).")
            return
        report = svc.missing_files(include_ignored=remove is not None)
        if not report.server_checked:
            console.print(
                "[warning]The server couldn't be asked, so this is only what is "
                "missing here.[/warning]"
            )
        if ignore is not None:
            n = svc.ignore_missing(_missing_picked(report.shas, ignore))
            console.print(f"Ignoring {n} file(s).")
            return
        if remove is not None:
            pool = sorted(set(report.shas) | set(report.ignored))
            result = svc.remove_missing(_missing_picked(pool, remove), dry_run=dry_run)
            verb = "Would clear" if dry_run else "Cleared"
            console.print(f"{verb} the files from {result.changed} record(s).")
            for g in result.groups:
                console.print(
                    f"  {escape(g.collection or '-')} / "
                    f"{escape(g.schema)}.{escape(g.field)}: "
                    f"{g.records} record(s), {g.files} file(s)"
                )
            if result.skipped_count:
                console.print(
                    f"[warning]{result.skipped_count} record(s) left as they are:"
                    "[/warning]"
                )
                for sk in result.skipped:
                    name = sk.name or str(sk.record_id)
                    console.print(f"  {escape(name)}: {escape(sk.reason)}")
            if not dry_run and result.changed:
                console.print("[dim]Undo it from Activity (one event).[/dim]")
            return
    except CivexError as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()
    if not report.shas and not report.ignored:
        console.print("[dim]No missing files.[/dim]")
        return
    if report.shas:
        table = Table(show_header=True, header_style="bold")
        table.add_column("Collection")
        table.add_column("Field")
        table.add_column("Records", justify="right")
        table.add_column("Files", justify="right")
        for g in report.groups:
            table.add_row(
                escape(g.collection or "-"),
                escape(f"{g.schema}.{g.field}"),
                str(g.records),
                str(g.files),
            )
        console.print(table)
        for sha in report.shas:
            console.print(f"[dim]{sha}[/dim]")
        console.print(
            "[dim]--ignore <hash|all> stops the warning; --remove <hash|all> "
            "[--dry-run] clears them from the records.[/dim]"
        )
    if report.ignored:
        console.print(f"[dim]{len(report.ignored)} ignored (--unignore all).[/dim]")


@app.command("export")
def files_export(
    dest: Optional[Path] = typer.Argument(
        None,
        help="Advanced: a folder to build in (empty, or an earlier export). "
        "Leave out to use civex's own exports folder, which `civex files "
        "exports` can list and clean up.",
    ),
    collection: Optional[str] = _IN,
    schema: Optional[str] = _SCHEMA,
    under: Optional[str] = _UNDER,
    field: Optional[list[str]] = _FIELD,
    where: Optional[list[str]] = _WHERE,
    search: Optional[str] = _SEARCH,
    view: Optional[str] = _VIEW,
    export: Optional[str] = _EXPORT,
    layout: Optional[str] = _LAYOUT,
    table: Optional[str] = _TABLE,
    column: Optional[list[str]] = _COLUMN,
    no_files: bool = _NO_FILES,
    mode: str = typer.Option(
        "link",
        "--mode",
        help="link: hard links in a folder on the drive that holds the files, so "
        "nothing is copied (refused if the files are on several drives); copy: "
        "real copies on one drive (--to). A link is the stored file itself, so "
        "don't edit it in place.",
    ),
    to: Optional[str] = typer.Option(
        None,
        "--to",
        help="With --mode copy: the drive (volume name) to copy onto. Default: "
        "the project folder.",
    ),
    name: Optional[str] = typer.Option(
        None, "--name", help="Name of the export folder (default: from the selection)"
    ),
    allow_partial: bool = typer.Option(
        False,
        "--allow-partial",
        help="Go ahead without the files that can't be reached (they are listed "
        "in MISSING.txt)",
    ),
) -> None:
    """Build a folder of the files, named and arranged by their records.

    With --table FORMAT the folder also holds a table of those records (one per
    kind, named for it: Samples.csv, or .tsv .xlsx .json .jsonl), whose file
    columns say where each file is in the folder; --column picks its columns and
    --no-files makes the table alone.

    Prints what can't be reached first. If anything can't (a drive that isn't
    connected) nothing is made unless you agree, or pass --allow-partial.
    With --mode link, files spread over more than one drive can't be gathered
    into one linked folder; use --mode copy --to <drive> for those. Running it
    again on the same folder updates it: new files are added and ones no
    longer selected are removed. A folder holding other files is refused, so
    nothing of yours is touched. Remove exports with `civex files exports
    remove`.
    """
    if mode not in EXPORT_MODES:
        console.print(
            f"[error]--mode must be one of: {', '.join(EXPORT_MODES)}[/error]"
        )
        raise typer.Exit(1)
    selection = _selection(
        collection,
        schema,
        under,
        field,
        where,
        search,
        view,
        layout,
        export,
        table,
        column,
        no_files,
    )
    folder_name = name or (
        "-".join(p for p in (collection, schema, under and under[:8]) if p) or "files"
    )
    ctx = get_ctx()
    try:
        svc = ctx.file_access_svc
        plan = svc.plan(selection, fetch=True)
        if not plan.items and not plan.tables:
            console.print("[dim]Nothing to export.[/dim]")
            return
        if not plan.complete:
            _print_unreachable(plan)
            go = allow_partial or (
                sys.stdin.isatty()
                and typer.confirm(f"Export the {plan.available} available file(s)?")
            )
            if not go:
                console.print("[error]Nothing was exported.[/error]")
                raise typer.Exit(1)
        if dest is not None:
            result = svc.export(selection, dest, mode, allow_partial=True, plan=plan)
        else:
            result = svc.export_managed(
                selection, folder_name, mode, to, allow_partial=True, plan=plan
            )
    except (LinksNotPossibleError, FilesUnavailableError, CivexError) as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()

    where_text = f" on {result.location}" if result.location else ""
    console.print(
        f"[success]{result.dest}[/success]{where_text}: {result.copied} copied, "
        f"{result.linked} linked, {result.unchanged} already there, "
        f"{result.removed} removed"
        + (f", {result.tables} table(s) written." if result.tables else ".")
    )
    if result.linked:
        console.print(
            "[dim]Linked files are the stored files themselves, so they are "
            "read-only (use --mode copy for files you will change).[/dim]"
        )
    if result.missing:
        console.print(
            f"[warning]{len(result.missing)} file(s) left out; see MISSING.txt.[/warning]"
        )
        raise typer.Exit(2)


@app.command("download")
def files_download(
    output: Path = typer.Argument(
        ..., help="Where to write it: a .zip, or the table's own file"
    ),
    collection: Optional[str] = _IN,
    schema: Optional[str] = _SCHEMA,
    under: Optional[str] = _UNDER,
    field: Optional[list[str]] = _FIELD,
    where: Optional[list[str]] = _WHERE,
    search: Optional[str] = _SEARCH,
    view: Optional[str] = _VIEW,
    export: Optional[str] = _EXPORT,
    layout: Optional[str] = _LAYOUT,
    table: Optional[str] = _TABLE,
    column: Optional[list[str]] = _COLUMN,
    no_files: bool = _NO_FILES,
    allow_partial: bool = typer.Option(
        False,
        "--allow-partial",
        help="Go ahead without the files that can't be reached (MISSING.txt lists them)",
    ),
) -> None:
    """Write the selection as one file: a zip of the files and their tables, or,
    when it is a single table and nothing else, that table.

    The same paths and tables as `civex files export`, for taking elsewhere.
    """
    import shutil
    import tempfile

    from civex.services.archive import build_download

    selection = _selection(
        collection,
        schema,
        under,
        field,
        where,
        search,
        view,
        layout,
        export,
        table,
        column,
        no_files,
    )
    ctx = get_ctx()
    scratch = Path(tempfile.mkdtemp(prefix="civex-download-"))
    try:
        plan = ctx.file_access_svc.plan(selection, fetch=True)
        if not plan.complete:
            _print_unreachable(plan)
            if not allow_partial:
                console.print("[error]Nothing was written.[/error]")
                raise typer.Exit(1)
        download = build_download(
            ctx.file_access_svc, ctx.file_svc, selection, plan, scratch, output.stem
        )
        shutil.move(str(download.path), output)
    except FileNotFoundError as e:
        console.print(f"[error]A file is no longer stored: {escape(str(e))}[/error]")
        raise typer.Exit(1)
    except CivexError as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        ctx.close()
    console.print(f"[success]Wrote {output}[/success]")


@app.command("gather")
def files_gather(
    to: str = typer.Option(
        ..., "--to", help="The drive (volume name) to gather the files onto"
    ),
    collection: Optional[str] = _IN,
    schema: Optional[str] = _SCHEMA,
    under: Optional[str] = _UNDER,
    field: Optional[list[str]] = _FIELD,
    where: Optional[list[str]] = _WHERE,
    search: Optional[str] = _SEARCH,
    view: Optional[str] = _VIEW,
    export: Optional[str] = _EXPORT,
    on: Optional[str] = _ON,
    name: Optional[str] = _NAME,
    include_shared: bool = typer.Option(
        False,
        "--include-shared",
        hidden=True,
        help="No longer needed: every file picked moves. Kept so old scripts run.",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would move and stop."
    ),
) -> None:
    """Move just these files onto one drive.

    Only the files you select move, not the rest of their collections; pick
    them by records (the usual options), by place (--on: e.g. everything still
    on the field SSD) and by name. Files only on the server are downloaded
    first. It is an ordinary move (checked before the original is removed, safe
    to stop at any moment, queued behind any other). Use `civex files list`
    with the same options first to see what you are selecting.
    """
    from civex.cli.transfers import _start
    from civex.services.file_access_service import FileAccessService

    selection = _selection(
        collection, schema, under, field, where, search, view, None, export
    )
    ctx = get_ctx()
    try:
        svc = ctx.file_access_svc
        to = svc.drive_key(to)  # a key or a label: the key from here on
        shown = svc.volume_label(to)
        items = svc.chosen(selection, on, name)
        if dry_run:  # the move's usual preview; nothing is downloaded or moved
            p = svc.plan_move(items, to)
            shas = svc.shas_to_move(items, to)
            if p.from_server:
                console.print(
                    f"{p.from_server} file(s) would be downloaded from the server "
                    f"straight onto '{escape(shown)}'."
                )
            if p.copied:
                console.print(
                    f"[dim]{p.copied} file(s) would be copied, not moved: other "
                    "records still use the copies they come from.[/dim]"
                )
            if p.repointed:
                console.print(
                    f"[dim]{p.repointed} file(s) are on '{escape(shown)}' already: "
                    "these records will use those copies (nothing copied).[/dim]"
                )
            if p.freed_bytes:
                console.print(
                    f"[dim]{format_bytes(p.freed_bytes)} freed on other drives: "
                    "copies nothing will use any more.[/dim]"
                )
            if shas:
                _start(svc.move_spec(shas, to, _records_of(items)), True)
            return
        shas, downloaded, plan = svc.to_move(items, to)
        ctx.commit()
    except CivexError as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()
    if downloaded:
        console.print(
            f"Downloaded {downloaded} file(s) from the server onto '{escape(shown)}'."
        )
    if plan.copied:
        console.print(
            f"[dim]{plan.copied} file(s) are copied, not moved: other records "
            "still use the copies they come from.[/dim]"
        )
    if not shas:
        if not downloaded:
            console.print(
                f"[dim]Every file that can move is already on '{escape(shown)}'.[/dim]"
            )
        return
    _start(FileAccessService.move_spec(shas, to, _records_of(items)), dry_run)


def _records_of(items) -> list[str]:
    """The records whose files these are: a move points only them elsewhere."""
    return sorted({i.record_id for i in items})


@app.command("fetch")
def files_fetch(
    collection: Optional[str] = _IN,
    schema: Optional[str] = _SCHEMA,
    under: Optional[str] = _UNDER,
    field: Optional[list[str]] = _FIELD,
    where: Optional[list[str]] = _WHERE,
    search: Optional[str] = _SEARCH,
    view: Optional[str] = _VIEW,
    name: Optional[str] = _NAME,
) -> None:
    """Download these files from the server, where they are only there.

    For a project that follows a server: the selected files another device
    added are brought to this computer, onto their collection's drive.
    """
    selection = _selection(
        collection, schema, under, field, where, search, view, None, None
    )
    ctx = get_ctx()
    try:
        items = ctx.file_access_svc.chosen(selection, "server", name)
        if not items:
            console.print("[dim]All of them are on this computer.[/dim]")
            return
        report = ctx.file_access_svc.download(items)
        ctx.commit()
    except (CivexError, SyncError) as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()
    console.print(f"[success]Downloaded {report['fetched']} file(s).[/success]")
    for group in report["absent_where"]:
        console.print(
            f"[warning]{group['files']} not downloaded: {group['reason']} "
            f"{group['fix']}[/warning]"
        )


@app.command("free")
def files_free(
    collection: Optional[str] = _IN,
    schema: Optional[str] = _SCHEMA,
    under: Optional[str] = _UNDER,
    field: Optional[list[str]] = _FIELD,
    where: Optional[list[str]] = _WHERE,
    search: Optional[str] = _SEARCH,
    view: Optional[str] = _VIEW,
    on: Optional[str] = _ON,
    name: Optional[str] = _NAME,
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask first."),
) -> None:
    """Free space: remove this computer's copies of these files.

    Each comes back when opened or exported. Only files the server confirms it
    holds are removed, and never one a collection kept on this computer uses
    (`civex sync keep <collection> --opened` first). Counts and asks before
    removing anything.
    """
    selection = _selection(
        collection, schema, under, field, where, search, view, None, None
    )
    ctx = get_ctx()
    try:
        svc = ctx.file_access_svc
        items = svc.chosen(selection, on, name)
        counted = svc.free_up(items, dry_run=True)
        kept = []
        if counted.kept_shared:
            kept.append(f"{counted.kept_shared} in a collection kept on this computer")
        if counted.not_on_server:
            kept.append(f"{counted.not_on_server} the server hasn't got yet")
        if not counted.files:
            console.print(
                "Nothing to remove" + (f" (kept: {'; '.join(kept)})." if kept else ".")
            )
            return
        console.print(
            f"Removes {counted.files} file(s), {format_bytes(counted.bytes)}"
            + (f"; keeps {'; '.join(kept)}" if kept else "")
            + "."
        )
        if not yes and not typer.confirm("Remove them?"):
            return
        done = svc.free_up(items, dry_run=False)
    except (CivexError, SyncError) as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()
    console.print(
        f"[success]Freed {format_bytes(done.bytes)} ({done.files} file(s)).[/success]"
    )


exports_app = typer.Typer(
    help="See and clean up the folders `civex files export` made",
    no_args_is_help=True,
)
app.add_typer(exports_app, name="exports")


@exports_app.command("list")
def exports_list() -> None:
    """List export folders in the project and on each connected drive.

    Links take no space; copies do. Exports on a drive that isn't connected
    can't be listed until it is plugged in.
    """
    ctx = get_ctx()
    try:
        exports = ctx.file_access_svc.list_exports()
    finally:
        ctx.close()
    if not exports:
        console.print("[dim]No exports.[/dim]")
        return
    table = Table(show_header=True, header_style="bold")
    for column in ("Name", "Where", "Files", "Links", "Copies", "Space", "Updated"):
        table.add_column(column)
    for e in exports:
        table.add_row(
            escape(e.name),
            escape(e.location),
            str(e.files),
            "?" if e.linked is None else str(e.linked),
            "?" if e.copied is None else str(e.copied),
            "?" if e.bytes_on_disk is None else format_bytes(e.bytes_on_disk),
            (e.updated or "")[:16].replace("T", " "),
        )
    console.print(table)


@exports_app.command("remove")
def exports_remove(
    names: Optional[list[str]] = typer.Argument(
        None,
        help="Exports to remove: `where/name` as listed (e.g. archive/hb-tables), "
        "or a folder path",
    ),
    all_: bool = typer.Option(False, "--all", help="Remove every export"),
    older_than: Optional[int] = typer.Option(
        None, "--older-than", min=0, help="Remove exports last updated over N days ago"
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation"),
) -> None:
    """Delete export folders: the links or copies they hold, then the folder.

    A link is removed without touching the stored file it points at, so
    nothing in civex is lost. Files in an export folder that civex didn't make
    are left (and so is the folder).
    """
    if not (names or all_ or older_than is not None):
        console.print("[error]Say which: names, --all or --older-than.[/error]")
        raise typer.Exit(1)
    ctx = get_ctx()
    try:
        svc = ctx.file_access_svc
        listed = svc.list_exports()
        chosen: list[str] = []
        cutoff = (
            (datetime.now(timezone.utc) - timedelta(days=older_than)).isoformat()
            if older_than is not None
            else None
        )
        for e in listed:
            if (
                all_
                or f"{e.location}/{e.name}" in (names or [])
                or e.path in (names or [])
                or (cutoff and e.updated and e.updated < cutoff)
            ):
                chosen.append(e.path)
        # A path that isn't in the listing (an export made with an explicit
        # folder) is still removable if it carries civex's marker.
        listed_paths = {e.path for e in listed}
        chosen += [
            n
            for n in (names or [])
            if "/" in n and n not in listed_paths and Path(n).is_absolute()
        ]
        if not chosen:
            console.print("[dim]Nothing matches.[/dim]")
            return
        if not yes:
            console.print(f"Remove {len(chosen)} export folder(s)?")
            for path in chosen:
                console.print(f"  {escape(path)}")
            if not typer.confirm("Remove them?"):
                raise typer.Exit(1)
        failed = 0
        for path in chosen:
            try:
                r = svc.remove_export(path)
            except CivexError as e:
                console.print(f"[error]{escape(path)}: {escape(str(e))}[/error]")
                failed += 1
                continue
            note = f", freed {format_bytes(r.freed_bytes)}" if r.freed_bytes else ""
            kept = (
                f"; kept {r.kept_files} file(s) that aren't the export's"
                if r.kept_files
                else ""
            )
            console.print(
                f"[success]{escape(path)}[/success]: removed {r.removed_files} "
                f"file(s){note}{kept}."
            )
        if failed:
            raise typer.Exit(1)
    finally:
        ctx.close()
