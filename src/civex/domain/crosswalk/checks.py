"""What is wrong with a registry, judged against civex's model.

`problems()` is pure: it takes the registry, the live concepts and the
standards that have an adapter, and lists every problem as a sentence. The
test suite asserts the shipped registry has none, so a new field type,
restriction or attribute without an entry, a stale entry, or an unchecked
cell for a supported standard fails the build.
"""

from __future__ import annotations

from collections.abc import Iterable

from civex.domain.crosswalk.registry import Cell, Registry


def _cell_problems(where: str, cell: Cell) -> list[str]:
    out = []
    if cell.grade == "extension" and not cell.ext:
        out.append(f"{where}: an extension names no `ext` property")
    if cell.grade == "lossy" and not cell.loses:
        out.append(f"{where}: lossy, but `loses` says nothing about what is lost")
    if cell.grade == "none" and not cell.note:
        out.append(f"{where}: none, but `note` gives no reason")
    if cell.grade in ("exact", "lossy") and not cell.term:
        out.append(f"{where}: {cell.grade}, but names no `term` of the standard")
    if cell.verified and not cell.source:
        out.append(f"{where}: verified, but names no `source`")
    return out


def problems(
    registry: Registry,
    live: frozenset[str],
    supported: Iterable[str],
    attributes: frozenset[str] = frozenset(),
    covered: Iterable[str] = (),
) -> list[str]:
    """Every problem with `registry`, given civex's `live` concepts, the
    `supported` standards (those with an adapter) and which live concepts are
    plain `attributes` (the only ones `unmapped` may name). A supported
    standard must have a verified cell for every concept; a `covered` one
    (civex's own suite passes every standard) must have a cell, verified or
    not, so the registry stays a complete first reading."""
    out: list[str] = []
    supported = list(supported)
    for std in supported:
        if std not in registry.standards:
            out.append(f"adapter for {std!r}, which the registry does not list")
    supported = [s for s in supported if s in registry.standards]

    # 1. Every concept civex has is accounted for.
    for key in sorted(live - set(registry.concepts) - set(registry.unmapped)):
        out.append(
            f"{key}: civex has it, the registry has no entry (or `unmapped` reason)"
        )
    for key, reason in sorted(registry.unmapped.items()):
        if not reason:
            out.append(f"{key}: unmapped with no reason")
        if key not in attributes:
            out.append(f"{key}: `unmapped` is only for model attributes")

    # 3. Nothing names a concept civex no longer has; pending ones have not landed.
    for key, concept in registry.concepts.items():
        if concept.pending and key in live:
            out.append(f"{key}: has landed in civex; drop `pending`")
        elif not concept.pending and key not in live:
            out.append(f"{key}: civex has no such concept (stale entry)")
    for key in sorted(set(registry.unmapped) - live):
        out.append(f"{key}: unmapped, but civex has no such attribute (stale)")

    # 2. Every cell says what its grade promises.
    for key, concept in registry.concepts.items():
        for std, cell in concept.cells.items():
            out.extend(_cell_problems(f"{key} / {std}", cell))
    for std, defaults in registry.defaults.items():
        for d in defaults:
            out.extend(_cell_problems(f"defaults {d.patterns} / {std}", d.cell))

    # 1 and 4. A supported standard has a checked cell for every live concept.
    rows = sorted(live - set(registry.unmapped))
    for std in supported:
        for key in rows:
            found = registry.cell(key, std)
            if found is None:
                out.append(f"{key} / {std}: supported standard, no cell")
            elif not found.verified:
                out.append(f"{key} / {std}: supported standard, cell not verified")
    for std in sorted(set(covered) - set(supported)):
        if std not in registry.standards:
            continue
        for key in rows:
            if registry.cell(key, std) is None:
                out.append(f"{key} / {std}: no cell")
    return out
