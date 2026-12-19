from __future__ import annotations

from typing import Optional

import typer

from civex.cli.utils import format_bytes, get_ctx
from civex.console import console
from civex.domain.exceptions import (
    AlreadyExistsError,
    CivexError,
    NotFoundError,
    ValidationError,
    VolumeUnavailableError,
)

app = typer.Typer(help="Manage file storage volumes", no_args_is_help=True)
place_app = typer.Typer(
    help="Choose which volume a collection's new files go to", no_args_is_help=True
)
app.add_typer(place_app, name="place")

from civex.cli import transfers as _transfers  # noqa: E402

app.command("move")(_transfers.move)
app.add_typer(_transfers.transfers_app, name="transfers")

from civex.cli.bucket import bucket_app  # noqa: E402

app.add_typer(bucket_app, name="bucket")

from civex.cli.tracked import tracked_app  # noqa: E402

app.add_typer(tracked_app, name="tracked")


@app.command("list")
def store_list() -> None:
    """List configured volumes and their current usage."""
    ctx = get_ctx()
    try:
        stats = ctx.store_svc.volume_stats()
    finally:
        ctx.close()

    if not stats:
        console.print("[dim]No volumes configured.[/dim]")
        return

    from rich.table import Table

    table = Table(show_header=True, header_style="bold", box=None, pad_edge=False)
    table.add_column("Name", style="bold")
    table.add_column("Path")
    table.add_column("Queue", justify="center")
    table.add_column("Civex used")
    table.add_column("Allocated")
    table.add_column("Disk free")
    table.add_column("Status")

    for v in stats:
        in_queue = "✓" if v["in_queue"] else ""
        used = format_bytes(v["civex_used_bytes"])
        alloc = (
            format_bytes(int(v["allocated_gb"] * 1_073_741_824))
            if v["allocated_gb"]
            else "unlimited"
        )
        free = format_bytes(v["disk_free_bytes"])
        if v["state"] == "offline":
            status = "[dim]offline[/dim]"
        elif v["state"] == "wrong_drive":
            status = "[red]wrong drive[/red]"
        elif v.get("kind") == "tracked" and v["state"] == "readonly":
            status = "[dim]tracked[/dim]"
        elif v["state"] in ("readonly", "retired"):
            status = f"[dim]{v['state'].replace('readonly', 'read-only')}[/dim]"
        elif v["warning"]:
            status = "[yellow]⚠ low space[/yellow]"
        else:
            status = "[green]ok[/green]"
        table.add_row(_shown(v), v["path"], in_queue, used, alloc, free, status)

    console.print(table)

    from rich.markup import escape

    for v in stats:
        if v["state"] in ("offline", "wrong_drive"):
            console.print(f"\n[bold]{_shown(v)}[/bold]: {escape(v['reason'])}")
            if v["fix"]:
                console.print(f"  {escape(v['fix'])}")
            if v.get("kind") == "tracked":
                console.print(
                    "  See it: [bold]civex store tracked list[/bold]"
                    if v["state"] == "offline"
                    else "  Pick it by hand: [bold]civex store tracked pick "
                    f"{escape(v['name'])}[/bold]"
                )
            elif v["state"] == "offline":
                console.print(
                    f"  Change the path: [bold]civex store update {escape(v['name'])}"
                    " --path <new path>[/bold]"
                )
            else:
                console.print(
                    f"  Adopt the drive: [bold]civex store adopt {escape(v['name'])}"
                    "[/bold]"
                )


def _shown(v: dict) -> str:
    """A volume in a listing: its label, and its key beside it once renamed
    (commands take either)."""
    from rich.markup import escape

    label = v.get("label") or v["name"]
    if label == v["name"]:
        return escape(label)
    return f"{escape(label)} [dim]({escape(v['name'])})[/dim]"


@app.command("rename")
def store_rename(
    volume: str = typer.Argument(..., help="The volume: its key or current name"),
    new_name: str = typer.Argument(..., help="What to call it from now on"),
) -> None:
    """Rename a volume.

    Only what the volume is called changes. Its key (the name it was added
    with) stays, and everything that refers to the volume keeps using it, so
    nothing else is rewritten. Renaming a volume back to its key clears the
    new name.
    """
    from rich.markup import escape

    ctx = get_ctx()
    try:
        key = ctx.store_svc.rename_volume(volume, new_name)
        label = ctx.config.store_config.label_of(key)
        console.print(
            f"[green]Volume '{escape(key)}' is now called '{escape(label)}'.[/green]"
        )
    except (NotFoundError, ValidationError, AlreadyExistsError) as e:
        console.print(f"[error]{escape(str(e))}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@app.command("add")
def store_add(
    name: str = typer.Argument(..., help="Volume name"),
    path: str = typer.Option(
        ..., "--path", "-p", help="Directory path for this volume"
    ),
    allocated_gb: Optional[float] = typer.Option(
        None, "--allocated-gb", help="Max GB civex may use (omit for unlimited)"
    ),
    queue: bool = typer.Option(
        False,
        "--queue",
        help="Also add the volume to the general write queue.",
    ),
) -> None:
    """Add a new storage volume.

    The path can be on a removable drive or a network drive that is already
    mounted on this computer. Civex doesn't mount network drives itself: mount
    it first, then give the mounted folder.
    """
    ctx = get_ctx()
    try:
        ctx.store_svc.add_volume(name, path, allocated_gb, add_to_queue=queue)
        console.print(f"[green]Added volume '{name}' at {path}.[/green]")
        if allocated_gb:
            console.print(f"  Allocation: {allocated_gb:.1f} GB")
        if queue:
            console.print("  Added to the write queue.")
        else:
            console.print(
                "  Add it to the write queue with: [bold]civex store queue[/bold], "
                "or give a collection this volume as its home with "
                "[bold]civex store place set[/bold]."
            )
    except (AlreadyExistsError, ValidationError) as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@app.command("adopt")
def store_adopt(
    name: str = typer.Argument(..., help="Volume name"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation"),
) -> None:
    """Declare that the drive at a volume's path is that volume.

    A volume is recognised by an identity marker in its root, so civex can tell
    an unplugged drive from a different drive mounted at the same path. If a
    volume is reported as the wrong drive but this is in fact the right one
    (the marker was deleted, or the drive was re-formatted), this rewrites the
    marker. Nothing else on the drive is changed.
    """
    ctx = get_ctx()
    try:
        name = ctx.config.store_config.resolve_volume(name)
        if not yes:
            status = ctx.store_svc.volume_stats()
            current = next((v for v in status if v["name"] == name), None)
            if current is not None and current["reason"]:
                console.print(f"[warning]{current['reason']}[/warning]")
            shown = ctx.config.store_config.label_of(name)
            if not typer.confirm(f"Treat the drive at this path as volume '{shown}'?"):
                raise typer.Exit(1)
        result = ctx.store_svc.adopt_volume(name)
        shown = ctx.config.store_config.label_of(name)
        console.print(f"[green]Volume '{shown}' is now {result.state}.[/green]")
    except (NotFoundError, VolumeUnavailableError) as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@app.command("update")
def store_update(
    name: str = typer.Argument(..., help="Volume name"),
    path: Optional[str] = typer.Option(None, "--path", "-p", help="New directory path"),
    allocated_gb: Optional[float] = typer.Option(
        None, "--allocated-gb", help="New allocation limit in GB"
    ),
    clear_allocation: bool = typer.Option(
        False, "--clear-allocation", help="Remove allocation limit"
    ),
) -> None:
    """Update a volume's path or allocation."""
    ctx = get_ctx()
    from civex.services.store_service import _UNSET

    alloc = _UNSET
    if allocated_gb is not None:
        alloc = allocated_gb
    elif clear_allocation:
        alloc = None
    try:
        name = ctx.config.store_config.resolve_volume(name)
        ctx.store_svc.update_volume(name, path=path, allocated_gb=alloc)
        shown = ctx.config.store_config.label_of(name)
        console.print(f"[green]Updated volume '{shown}'.[/green]")
    except NotFoundError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@app.command("remove")
def store_remove(
    name: str = typer.Argument(..., help="Volume name"),
    force: bool = typer.Option(
        False,
        "--force",
        help="Remove even if the volume contains objects (existing file references will become unresolvable)",
    ),
) -> None:
    """Remove a volume from the configuration (does not delete files)."""
    ctx = get_ctx()
    try:
        name = ctx.config.store_config.resolve_volume(name)
        shown = ctx.config.store_config.label_of(name)
        ctx.store_svc.remove_volume(name, force=force)
        console.print(f"[green]Removed volume '{shown}'.[/green]")
    except (NotFoundError, ValidationError) as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@app.command("queue")
def store_queue(
    names: list[str] = typer.Argument(..., help="Volume names in write priority order"),
) -> None:
    """Set the write queue (ordered list of volumes for new file writes)."""
    ctx = get_ctx()
    try:
        ctx.store_svc.set_queue(names)
        console.print(f"[green]Write queue set to: {' → '.join(names)}[/green]")
    except (NotFoundError, ValidationError) as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@app.command("gc")
def store_gc(
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Actually delete collectible objects. Without this flag, only reports what would be deleted.",
    ),
    grace_days: int = typer.Option(
        14,
        "--grace-days",
        help="Skip unreferenced objects written more recently than this "
        "many days, to avoid racing an in-flight upload whose record/job "
        "write hasn't committed yet.",
    ),
    show: int = typer.Option(
        20, "--show", help="Max collectible objects to list individually"
    ),
    volume: Optional[str] = typer.Option(
        None,
        "--volume",
        help="Only clean up objects stored on this volume (default: every volume).",
    ),
    rebuild_refs: bool = typer.Option(
        False,
        "--rebuild-refs",
        help="Recompute the file-reference table from every record and job "
        "before collecting. Normally unnecessary (it is kept current on every "
        "write); use it if the table may have drifted, e.g. after editing the "
        "database directly.",
    ),
) -> None:
    """Reclaim object-store blobs no longer referenced by any record or workflow job.

    Not a root: audit history and job step logs, which retain FileRef
    snapshots forever -- treating them as roots would leave almost nothing
    collectible. Old audit diffs may reference a sha256 that GC has since
    removed; that's the accepted tradeoff of running this at all.

    Defaults to a dry run. Pass --apply to actually delete.
    """
    ctx = get_ctx()
    try:
        if rebuild_refs:
            count = ctx.gc_svc.rebuild_references()
            ctx.commit()
            console.print(f"Rebuilt file-reference table ({count} references).")
        report = ctx.gc_svc.run(dry_run=not apply, grace_days=grace_days, volume=volume)
        label = ctx.config.store_config.label_of
    except CivexError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    except OSError as e:
        console.print(f"[error]Storage error while running GC: {e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()

    def _fmt(b: int) -> str:
        if b >= 1_073_741_824:
            return f"{b / 1_073_741_824:.1f} GB"
        if b >= 1_048_576:
            return f"{b / 1_048_576:.1f} MB"
        return f"{b} B"

    if report.errors:
        console.print(
            "[warning]Some reference sources could not be read -- "
            "nothing was deleted this run:[/warning]"
        )
        for err in report.errors:
            console.print(f"  [warning]{err}[/warning]")

    console.print(f"Scanned {report.scanned} object(s) in the store.")
    console.print(f"  {report.referenced} referenced by a live record or job")
    console.print(
        f"  {report.protected_by_grace} unreferenced but within the "
        f"{report.grace_days}-day grace period"
    )
    applied = apply and not report.errors
    verb = "Deleted" if applied else "Collectible"
    console.print(
        f"  [bold]{verb} {report.deleted_count} object(s), {_fmt(report.deleted_bytes)}[/bold]"
    )

    for obj in report.deleted[:show]:
        console.print(
            f"    {obj.sha256[:12]}…  {_fmt(obj.size):>10}  ({label(obj.volume)})"
        )
    if report.deleted_count > show:
        console.print(f"    … and {report.deleted_count - show} more")

    if report.stale_scratch_removed:
        console.print(
            f"  {verb} {report.stale_scratch_removed} abandoned upload scratch file(s)"
        )

    if not applied and (report.deleted_count or report.stale_scratch_removed):
        console.print(
            "\n[dim]Dry run -- re-run with --apply to actually delete these.[/dim]"
        )


@place_app.command("set")
def place_set(
    collection: str = typer.Argument(..., help="Collection name"),
    volume: str = typer.Argument(..., help="Volume that becomes its home"),
    on_unavailable: str = typer.Option(
        "spill",
        "--on-unavailable",
        help=(
            "What to do when the home volume can't take a file: 'spill' uses "
            "the general write queue (default); 'fail' refuses the upload."
        ),
    ),
) -> None:
    """Make a volume the home of a collection's new files.

    A collection's home need not be in the write queue. It only decides where
    content that is not stored yet is written: a file whose content already
    exists on any volume is reused where it lives, never copied again.
    """
    ctx = get_ctx()
    try:
        dataset = ctx.collection_svc.get(collection)
        place = ctx.store_svc.set_placement(str(dataset.id), volume, on_unavailable)
        shown = ctx.config.store_config.label_of(place.volume)
        console.print(
            f"[green]New files for '{collection}' now go to '{shown}'"
            f" ({on_unavailable} when it is unavailable).[/green]"
        )
    except (NotFoundError, ValidationError) as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@place_app.command("clear")
def place_clear(
    collection: str = typer.Argument(..., help="Collection name"),
) -> None:
    """Send a collection's new files back to the general write queue."""
    ctx = get_ctx()
    try:
        dataset = ctx.collection_svc.get(collection)
        if ctx.store_svc.clear_placement(str(dataset.id)):
            console.print(f"[green]'{collection}' uses the write queue again.[/green]")
        else:
            console.print(f"[dim]'{collection}' has no placement.[/dim]")
    except NotFoundError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@place_app.command("list")
def place_list() -> None:
    """List collections that have a home volume."""
    ctx = get_ctx()
    try:
        places = ctx.store_svc.placements()
        names = {
            str(d.id): d.name for d in ctx.collection_svc.list_all(with_count=False)
        }
        label = ctx.config.store_config.label_of
    finally:
        ctx.close()

    if not places:
        console.print("[dim]No collection has a home volume.[/dim]")
        return

    from rich.table import Table

    table = Table(show_header=True, header_style="bold", box=None, pad_edge=False)
    table.add_column("Collection", style="bold")
    table.add_column("Home volume")
    table.add_column("When unavailable")
    for cid, place in places.items():
        table.add_row(
            names.get(cid, "[dim](deleted collection)[/dim]"),
            label(place.volume),
            place.on_unavailable,
        )
    console.print(table)


@app.command("where")
def store_where(
    record_id: str = typer.Argument(..., help="Record id (a unique prefix is enough)"),
    details: bool = typer.Option(
        False,
        "--details",
        help="Also show each file's path on disk and what else uses it.",
    ),
) -> None:
    """Show which volume each of a record's files is stored on.

    A file is stored once however many records use it, so this is where its
    content is, not a copy per record. A file on a drive that isn't plugged in
    is listed with the volume's state.
    """
    from rich.markup import escape
    from rich.table import Table

    ctx = get_ctx()
    try:
        record = ctx.record_svc.get(record_id)
        label = ctx.config.store_config.label_of
        files = [
            (field, ref)
            for field, value in record.data.items()
            for ref in (value if isinstance(value, list) else [value])
            if isinstance(ref, dict) and "sha256" in ref
        ]
        infos = (
            {ref["sha256"]: ctx.file_info_svc.info(ref["sha256"]) for _, ref in files}
            if details
            else {}
        )
    except NotFoundError as e:
        console.print(f"[error]{e}[/error]")
        raise typer.Exit(1)
    finally:
        ctx.close()

    if not files:
        console.print("[dim]This record has no files.[/dim]")
        return

    table = Table(show_header=True, header_style="bold", box=None, pad_edge=False)
    for column in ("Field", "File", "Stored on", "State"):
        table.add_column(column)
    for field, ref in files:
        loc = ref.get("location") or {}
        state = loc.get("state", "unknown")
        table.add_row(
            escape(field),
            escape(ref.get("resolved_filename") or ref.get("filename", "")),
            escape(label(loc["volume"]) if loc.get("volume") else "—"),
            state
            if state == "online"
            else f"[yellow]{state.replace('_', ' ')}[/yellow]",
        )
    console.print(table)

    for sha, info in infos.items():
        console.print(
            f"\n[bold]{sha[:12]}…[/bold]  {info.size if info.size is not None else '?'} bytes"
        )
        for copy in info.copies:
            where = f"{escape(label(copy.volume))}  {escape(copy.path)}"
            if copy.network:
                where += "  [dim](network)[/dim]"
            if copy.present is None:
                where += f"  [yellow]can't be checked: volume {copy.state.replace('_', ' ')}[/yellow]"
            console.print(f"  {where}")
        used = ", ".join(
            f"{escape(c.name or '(deleted collection)')} ({c.records})"
            for c in info.collections
        )
        console.print(
            f"  used by {info.records} record(s)"
            + (f": {used}" if used else "")
            + (f"; {info.jobs} workflow run(s)" if info.jobs else "")
        )
        if info.releases:
            console.print(
                f"  [dim]kept by release(s) {escape(', '.join(info.releases))}[/dim]"
            )
        if info.deleted_records:
            console.print(
                f"  [dim]and kept by {info.deleted_records} deleted record(s), "
                "while they can be restored[/dim]"
            )


@app.command("set-state")
def store_set_state(
    name: str = typer.Argument(..., help="Volume name."),
    state: str = typer.Argument(
        ..., help="active, readonly (readable, never written to) or retired."
    ),
) -> None:
    """Change what a volume may be used for."""
    ctx = get_ctx()
    try:
        ctx.store_svc.set_volume_state(name, state)
        console.print(f"[green]{name} is now {state}.[/green]")
    except CivexError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    finally:
        ctx.close()


@app.command("collections")
def store_collections(
    name: Optional[str] = typer.Argument(
        None, help="Show just this collection (default: every collection with files)."
    ),
    volume: Optional[str] = typer.Option(
        None,
        "--volume",
        help="Only collections that have files on this volume: what is on a drive.",
    ),
) -> None:
    """Show which volumes hold each collection's files.

    Lists, for each collection, the volumes that hold some of its files with how
    many files and how much space, and flags files that another collection also
    uses and volumes that can't be reached right now. Read from the catalog, so
    it is quick. With --volume it answers the other way round: which collections
    are on a given drive. To gather a split collection onto one volume, use
    `civex store move --collection`.
    """
    ctx = get_ctx()
    try:
        names = {
            str(d.id): d.name for d in ctx.collection_svc.list_all(with_count=False)
        }
        if name is not None:
            ids = [str(ctx.collection_svc.get(name).id)]
        else:
            ids = None
        reports = ctx.file_info_svc.all_collection_storage(ids)
        label = ctx.config.store_config.label_of
        shown = [r for r in reports.values() if r.files]
        if volume is not None:
            volume = ctx.config.store_config.find_volume(volume) or volume
            shown = [r for r in shown if any(v.volume == volume for v in r.volumes)]
        if not shown:
            console.print(
                f"[dim]No collection has files on {label(volume)}.[/dim]"
                if volume
                else "[dim]No collection has files yet.[/dim]"
            )
            return
        for r in sorted(shown, key=lambda r: names.get(r.collection_id, "")):
            console.print(
                f"[bold]{names.get(r.collection_id, r.collection_id)}[/bold]  "
                f"{r.files} files, {format_bytes(r.bytes)}"
            )
            for v in r.volumes:
                extra = (
                    f"  ({v.shared_files} also used by other collections)"
                    if v.shared_files
                    else ""
                )
                flag = (
                    ""
                    if v.available
                    else f"  [yellow]{v.state}: can't be opened now[/yellow]"
                )
                console.print(
                    f"  {label(v.volume)}: {v.files} files, {format_bytes(v.bytes)}{extra}{flag}"
                )
            if r.unlocated_files and volume is None:
                console.print(
                    f"  [yellow]{r.unlocated_files} files aren't in the catalog; "
                    "a storage scan will find them.[/yellow]"
                )
    except CivexError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    finally:
        ctx.close()
