"""The crosswalk registry: `registry.yaml`, read into frozen dataclasses.

The file holds, for each civex concept (`field.float`,
`field.float.restriction.unit`, `citation.creators`, ...), what each open
standard does with it: a *cell* with a grade (`exact`, `extension`, `lossy`,
`none`), the standard's own term, the extension property civex adds when the
standard has none, what is lost, a source and whether that was checked
against the standard's own text.

Loading checks only the file's shape (unknown standards, keys, grades or
sources are errors). Whether the content is complete and honest is
`checks.problems`, which the test suite runs.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any, Literal, cast

import yaml

Grade = Literal["exact", "extension", "lossy", "none"]
GRADES: tuple[Grade, ...] = ("exact", "extension", "lossy", "none")

_CELL_KEYS = frozenset({"grade", "term", "ext", "loses", "note", "source", "verified"})
# Keys of a concept that are not standards.
_CONCEPT_KEYS = frozenset({"pending", "note"})


class RegistryError(ValueError):
    """`registry.yaml` is not shaped as this module expects."""


@dataclass(frozen=True)
class Standard:
    key: str
    title: str
    version: str
    url: str


@dataclass(frozen=True)
class Cell:
    """What one standard does with one civex concept."""

    grade: Grade
    #: The standard's own term (property, keyword, type), if it has one.
    term: str = ""
    #: The property outside the standard's own vocabulary that carries the
    #: concept: a `civex:` name, or a term borrowed from another vocabulary.
    ext: str = ""
    #: For `lossy`: what does not survive.
    loses: str = ""
    #: Why, for `none`; anything else worth saying otherwise.
    note: str = ""
    source: str = ""
    #: Checked against the standard's own text (`source`), not from memory.
    verified: bool = False
    #: Came from a `defaults` pattern rather than the concept's own entry.
    default: bool = False


@dataclass(frozen=True)
class Concept:
    key: str
    cells: dict[str, Cell]
    #: Set while the concept is still being added to civex on another branch:
    #: says which work adds it. The check requires it gone once it lands.
    pending: str = ""
    note: str = ""


@dataclass(frozen=True)
class _Default:
    patterns: tuple[str, ...]
    cell: Cell


@dataclass(frozen=True)
class Registry:
    standards: dict[str, Standard]
    concepts: dict[str, Concept]
    #: Model attributes that need no row of their own, with the reason
    #: (never exported, or mapped by other rows).
    unmapped: dict[str, str]
    defaults: dict[str, tuple[_Default, ...]]

    def cell(self, concept: str, standard: str) -> Cell | None:
        """The concept's cell for `standard`: its own, else the standard's
        first matching default, else None (not mapped)."""
        if standard not in self.standards:
            raise KeyError(f"unknown standard {standard!r}")
        own = self.concepts.get(concept)
        if own is not None and standard in own.cells:
            return own.cells[standard]
        for default in self.defaults.get(standard, ()):
            if any(fnmatch.fnmatchcase(concept, p) for p in default.patterns):
                return default.cell
        return None

    def by_standard(self, standard: str) -> dict[str, Cell]:
        """Every concept the standard has a cell for, in registry order."""
        out: dict[str, Cell] = {}
        for key in self.concepts:
            found = self.cell(key, standard)
            if found is not None:
                out[key] = found
        return out

    def lost_in(self, standard: str) -> frozenset[str]:
        """Concepts a round trip through `standard` may change or drop."""
        return frozenset(
            k
            for k, c in self.by_standard(standard).items()
            if c.grade in ("lossy", "none")
        )


def _cell(
    raw: Any, where: str, sources: dict[str, str], *, default: bool = False
) -> Cell:
    if not isinstance(raw, dict):
        raise RegistryError(f"{where}: a cell is a mapping")
    unknown = set(raw) - _CELL_KEYS
    if unknown:
        raise RegistryError(f"{where}: unknown keys {sorted(unknown)}")
    grade = raw.get("grade")
    if grade not in GRADES:
        raise RegistryError(
            f"{where}: grade must be one of {', '.join(GRADES)}, not {grade!r}"
        )
    source = str(raw.get("source") or "")
    if source and source not in sources:
        raise RegistryError(
            f"{where}: unknown source {source!r} (list it under `sources`)"
        )
    verified = raw.get("verified", False)
    if not isinstance(verified, bool):
        raise RegistryError(f"{where}: verified is true or false")
    return Cell(
        grade=cast(Grade, grade),
        term=str(raw.get("term") or ""),
        ext=str(raw.get("ext") or ""),
        loses=str(raw.get("loses") or ""),
        note=str(raw.get("note") or ""),
        source=sources.get(source, ""),
        verified=verified,
        default=default,
    )


def parse(doc: Any) -> Registry:
    """A registry from the loaded YAML document (tests build small ones)."""
    if not isinstance(doc, dict):
        raise RegistryError("the registry is a mapping")
    sources = {str(k): str(v) for k, v in (doc.get("sources") or {}).items()}
    standards: dict[str, Standard] = {}
    for key, raw in (doc.get("standards") or {}).items():
        if key in _CONCEPT_KEYS:
            raise RegistryError(f"standard key {key!r} is reserved")
        standards[key] = Standard(
            key=key,
            title=str(raw["title"]),
            version=str(raw.get("version") or ""),
            url=str(raw.get("url") or ""),
        )

    defaults: dict[str, tuple[_Default, ...]] = {}
    for std, entries in (doc.get("defaults") or {}).items():
        if std not in standards:
            raise RegistryError(f"defaults: unknown standard {std!r}")
        defaults[std] = tuple(
            _Default(
                patterns=tuple(e["match"])
                if isinstance(e["match"], list)
                else (e["match"],),
                cell=_cell(e["cell"], f"defaults.{std}", sources, default=True),
            )
            for e in entries
        )

    concepts: dict[str, Concept] = {}
    for key, raw in (doc.get("concepts") or {}).items():
        raw = raw or {}
        if not isinstance(raw, dict):
            raise RegistryError(f"{key}: a concept is a mapping of standard to cell")
        cells: dict[str, Cell] = {}
        for std, cell in raw.items():
            if std in _CONCEPT_KEYS:
                continue
            if std not in standards:
                raise RegistryError(f"{key}: unknown standard {std!r}")
            cells[std] = _cell(cell, f"{key}.{std}", sources)
        concepts[key] = Concept(
            key=key,
            cells=cells,
            pending=str(raw.get("pending") or ""),
            note=str(raw.get("note") or ""),
        )

    unmapped = {str(k): str(v or "") for k, v in (doc.get("unmapped") or {}).items()}
    both = set(unmapped) & set(concepts)
    if both:
        raise RegistryError(f"both a concept and unmapped: {sorted(both)}")
    return Registry(
        standards=standards, concepts=concepts, unmapped=unmapped, defaults=defaults
    )


@cache
def load() -> Registry:
    """The registry civex ships."""
    text = (
        resources.files(__package__)
        .joinpath("registry.yaml")
        .read_text(encoding="utf-8")
    )
    return parse(yaml.safe_load(text))
