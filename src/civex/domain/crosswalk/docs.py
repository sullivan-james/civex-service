"""The reference page of open standards, written from the registry.

`docs/reference/standards.md` is this function's output, committed; a test
fails when it differs, so regenerate with `python docs/_gen/standards.py`.
"""

from __future__ import annotations

from collections.abc import Iterable

from civex.domain.crosswalk.registry import Cell, Registry

PAGE = "docs/reference/standards.md"

_GRADES = {
    "exact": "the standard holds it as civex does",
    "extension": "the standard has no place for it; civex adds a property of its own (`ext`)",
    "lossy": "the standard holds part of it; what is lost is said",
    "none": "the standard can't hold it; the reason is said",
}


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _code(text: str) -> str:
    return f"`{text}`" if text else ""


def _row(key: str, cell: Cell) -> str:
    term = _code(cell.term)
    if cell.ext:
        term = f"{term} {_code(cell.ext)}".strip()
    said = cell.loses or cell.note
    if cell.loses and cell.note:
        said = f"{cell.loses}. {cell.note}"
    checked = f"[yes]({cell.source})" if cell.verified else "not yet"
    return f"| `{key}` | {cell.grade} | {_md(term)} | {_md(said)} | {checked} |"


def render(registry: Registry, supported: Iterable[str]) -> str:
    supported = set(supported)
    lines = [
        "# Open standards",
        "",
        "<!-- Generated from src/civex/domain/crosswalk/registry.yaml by",
        "     docs/_gen/standards.py: edit the registry, not this page. -->",
        "",
        "What each open standard does with each part of a civex project. "
        "*Supported* standards are ones civex reads or writes.",
        "",
        "| Standard | Version | Supported |",
        "|---|---|---|",
    ]
    for std in registry.standards.values():
        title = f"[{_md(std.title)}]({std.url})" if std.url else _md(std.title)
        lines.append(
            f"| {title} | {_md(std.version)} | {'yes' if std.key in supported else 'not yet'} |"
        )
    lines += ["", "| Grade | Means |", "|---|---|"]
    lines += [f"| {g} | {m} |" for g, m in _GRADES.items()]
    lines += [
        "",
        "*Checked* links the standard's own text the entry was checked against; "
        "an entry not yet checked is a first reading.",
    ]

    for std in registry.standards.values():
        lines += ["", f"## {_md(std.title)}", ""]
        for d in registry.defaults.get(std.key, ()):
            patterns = ", ".join(f"`{p}`" for p in d.patterns)
            lines.append(
                f"- Unless listed below, {patterns}: **{d.cell.grade}**. "
                f"{_md(d.cell.note or d.cell.loses)}".rstrip()
            )
        if registry.defaults.get(std.key):
            lines.append("")
        rows = [
            (k, c.cells[std.key])
            for k, c in registry.concepts.items()
            if std.key in c.cells
        ]
        if not rows:
            lines.append("Nothing else mapped yet.")
            continue
        lines += [
            "| civex | Grade | Term | Lost, or why | Checked |",
            "|---|---|---|---|---|",
        ]
        lines += [_row(k, cell) for k, cell in rows]

    ext: dict[str, set[str]] = {}
    for key, concept in registry.concepts.items():
        for cell in concept.cells.values():
            if cell.ext.startswith("civex:"):
                ext.setdefault(cell.ext, set()).add(key)
    lines += [
        "",
        "## civex's own properties",
        "",
        "Where a standard has no place for something, civex writes it under its own name.",
        "",
        "| Property | Carries |",
        "|---|---|",
    ]
    lines += [
        f"| `{name}` | {', '.join(f'`{k}`' for k in sorted(keys))} |"
        for name, keys in sorted(ext.items())
    ]
    pending = [k for k, c in registry.concepts.items() if c.pending]
    if pending:
        lines += [
            "",
            "Coming to civex: " + ", ".join(f"`{k}`" for k in pending) + ".",
        ]
    return "\n".join(lines) + "\n"
