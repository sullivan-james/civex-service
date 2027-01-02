"""`civex sync library`: share workflows through the authority.

Publishing sends a file to the authority's library; installing writes one from
there into this project, after saying what it is. The work is in
LibraryService; these commands only ask for it and say what happened.
"""

from __future__ import annotations

import typer
from rich.markup import escape
from rich.syntax import Syntax
from rich.table import Table

from civex.cli.utils import fail, get_ctx as _ctx
from civex.console import console
from civex.domain.library import ABSENT, DIFFERENT, KINDS, OLDER, SAME

app = typer.Typer(
    help="Share workflows through the authority: publish them from "
    "here, install them from there. Nothing arrives by itself."
)

_HERE = {
    ABSENT: "not here",
    SAME: "installed",
    OLDER: "older here",
    DIFFERENT: "changed here",
}


def _here(item) -> str:  # noqa: ANN001 - LibraryItemDTO
    text = _HERE.get(item.here or "", "")
    if item.here == OLDER and item.local_version:
        text = f"v{item.local_version} here"
    return text


def _plain(text: str) -> str:
    """Text someone else wrote, with nothing in it that could change what the
    terminal shows."""
    return "".join(c if c.isprintable() or c == "\t" else "\ufffd" for c in text)


def _kind(kind: str) -> str:
    if kind not in KINDS:
        fail("Say workflow.")
    return kind


@app.command("list")
def library_list() -> None:
    """What the library holds, and where each stands here."""
    c = _ctx()
    items = c.library_svc.browse()
    if not items:
        console.print("The library is empty.")
        return
    table = Table()
    for col in ("Kind", "Name", "Version", "Published by", "Here", "Notes"):
        table.add_column(col)
    for i in items:
        notes = []
        if i.triggers:
            notes.append(f"runs on {'; '.join(i.triggers)}")
        table.add_row(
            i.kind,
            i.name,
            f"v{i.version}" + (f" ({len(i.history)})" if len(i.history) > 1 else ""),
            i.published_by or "",
            _here(i),
            escape("; ".join(notes)),
        )
    console.print(table)


@app.command("show")
def library_show(
    kind: str = typer.Argument(help="workflow."),
    name: str = typer.Argument(help="Its name in the library."),
    version: int = typer.Option(None, "--version", "-v", help="Default: the newest."),
) -> None:
    """Print a shared workflow and its versions, to read it first."""
    c = _ctx()
    item = c.library_svc.show(_kind(kind), name, version)
    console.print(
        f"[bold]{escape(item.filename)}[/bold]  version {item.version}, published by "
        f"{escape(item.published_by or 'unknown')} at {item.published_at}  "
        f"[dim]sha256 {item.sha256}[/dim]  ({_here(item)})"
    )
    for pid, pinned in sorted(item.pins.items()):
        console.print(f"  uses {escape(pid)} v{pinned}")
    if len(item.history) > 1:
        console.print(
            "  versions: "
            + ", ".join(
                f"v{h['version']}"
                + (" (here)" if h["version"] == item.local_version else "")
                for h in item.history
            )
        )
    lexer = "yaml"
    console.print(Syntax(item.content or "", lexer, line_numbers=True))


@app.command("publish")
def library_publish(
    kind: str = typer.Argument(help="workflow."),
    name: str = typer.Argument(help="The workflow's name here."),
) -> None:
    """Publish a workflow, with the files of its own folder."""
    c = _ctx()
    result = c.library_svc.publish(_kind(kind), name)
    c.commit()
    for i in result.items:
        console.print(f"Published {escape(i.filename)} (version {i.version}).")
    for warning in result.warnings:
        console.print(f"[warning]{escape(warning)}[/warning]")


@app.command("install")
def library_install(
    kind: str = typer.Argument(help="workflow."),
    name: str = typer.Argument(help="Its name in the library."),
    version: int = typer.Option(
        None, "--version", "-v", help="Default: the newest. An earlier one rolls back."
    ),
    replace: bool = typer.Option(
        False, "--replace", help="Replace files that were changed here."
    ),
    force: bool = typer.Option(
        False, "--force", help="Install even though it doesn't check out here."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Don't ask first."),
) -> None:
    """Install from the library into this project, after saying what it writes.

    A workflow may bring code: its commands and files are listed first, and
    you are asked whether you trust whoever published them.
    """
    kind = _kind(kind)
    args = (kind, name, version, replace, force)
    c = _ctx()
    plan = c.library_svc.plan_install(*args)
    for step in plan.steps:
        i = step.item
        if step.here == SAME:
            state = "unchanged"
        elif step.local_version:
            state = f"v{step.local_version} → v{i.version}"
        elif step.here == DIFFERENT:
            state = "replaces yours"
        else:
            state = "new"
        console.print(
            f"  {escape(step.path)}  [dim]{state}; v{i.version} by "
            f"{escape(i.published_by or 'unknown')}; sha256 {i.sha256[:12]}…[/dim]"
        )
    for f in plan.files:
        state = {ABSENT: "new", SAME: "unchanged"}.get(f.here, "replaces yours")
        console.print(
            f"  {escape(f.path)}  [dim]{'yours stays' if f.keep else state}; "
            f"v{f.version} by {escape(f.published_by or 'unknown')}; "
            f"sha256 {f.sha256[:12]}…[/dim]"
        )
    if plan.commands:
        console.print("  It runs these commands on this computer:")
        for command in plan.commands:
            for line in command.splitlines():
                console.print(f"    [dim]$[/dim] {escape(_plain(line))}")
    for warning in plan.warnings:
        console.print(f"  [warning]{escape(warning)}[/warning]")
    if plan.blocked:
        fail(" ".join(plan.blocked))
    if plan.nothing_to_do:
        console.print("Already installed.")
        return
    question = "Do you trust this, and install it?" if plan.commands else "Install?"
    if not yes and not typer.confirm(question):
        raise typer.Exit(1)
    # The version that was shown, whatever is the newest by now.
    shown = plan.steps[0].item.version
    done = c.library_svc.install(kind, name, shown, replace, force)
    for warning in done.warnings:
        if warning not in plan.warnings:
            console.print(f"[warning]{escape(warning)}[/warning]")
    console.print("Installed.")


@app.command("remove")
def library_remove(
    kind: str = typer.Argument(help="workflow."),
    name: str = typer.Argument(help="Its name in the library."),
    version: int = typer.Option(
        None, "--version", "-v", help="One version; default: every version."
    ),
    force: bool = typer.Option(
        False, "--force", help="Even if shared workflows are pinned to it."
    ),
) -> None:
    """Take something out of the library. Copies already installed stay."""
    c = _ctx()
    c.library_svc.unpublish(_kind(kind), name, version, force)
    c.commit()
    console.print(f"Removed {escape(name)} from the library.")
