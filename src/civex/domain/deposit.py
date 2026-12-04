"""Depositing a release in a research repository (Zenodo, Figshare, ...).

Pure: no I/O. This is everything about a deposit that does not depend on which
repository receives it: the package a release becomes (its layout, README,
data dictionary, how it splits into files a repository accepts), the metadata
in one neutral form (`DepositMetadata`) made from a release's citation, and
what a repository can hold (`TargetLimits`) checked against the package. Each
repository's own wire format is `domain/deposit_targets.py`; talking to one is
`services/deposit_service.py`.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from civex.domain import release as rules
from civex.domain.exceptions import ValidationError

# -- the package ---------------------------------------------------------------

README = "README.md"
FIELDS_CSV = "fields.csv"
# Repositories keep files by name, with no folders: a table is `data-<name>.csv`.
DATA_PREFIX = "data-"
COPY_NAME = "civex-release.zip"
# The files a release cites, zipped, because a repository takes a limited
# number of files and a zip keeps the record folders. One zip when it is
# small, `files-001.zip`, `files-002.zip`... when it is split.
FILES_ZIP = "files.zip"

DEFAULT_PART_BYTES = 4 * 1024**3


def part_name(index: int, parts: int) -> str:
    """Name of file zip number `index` (from 1) of `parts`."""
    return FILES_ZIP if parts == 1 else f"files-{index:03d}.zip"


def table_name(path: str, taken: set[str]) -> str:
    """Where a table of the export goes in the package: loose, named `data-...`
    (so a repository can preview it), its folder folded into its name, never
    the same as another's (`taken` is added to)."""
    flat = " - ".join(p for p in path.split("/") if p) or "table.csv"
    name = f"{DATA_PREFIX}{flat}"
    stem, dot, ext = flat.rpartition(".")
    n = 1
    while name.lower() in taken:
        n += 1
        name = (
            f"{DATA_PREFIX}{stem} ({n}){dot}{ext}"
            if dot
            else f"{DATA_PREFIX}{flat} ({n})"
        )
    taken.add(name.lower())
    return name


def split_parts(sizes: list[int], part_bytes: int) -> list[range]:
    """Cut a run of files (their sizes, in order) into groups of at most
    `part_bytes` (a file larger than that is a group on its own). Always at
    least one group, so an empty release still has its shape. Stable: the same
    sizes always give the same groups, which is what lets a deposit that
    stopped half way carry on with the parts already sent."""
    if part_bytes <= 0:
        raise ValueError("part_bytes must be positive")
    out: list[range] = []
    start = held = 0
    for i, size in enumerate(sizes):
        if i > start and held + size > part_bytes:
            out.append(range(start, i))
            start, held = i, 0
        held += size
    out.append(range(start, len(sizes)))
    return out


def part_size_for(
    total: int, files_allowed: int, wanted: int = DEFAULT_PART_BYTES
) -> int:
    """The part size to use: `wanted`, made larger when the repository's limit
    on files would otherwise be passed."""
    files_allowed = max(files_allowed, 1)
    return max(wanted, -(-total // files_allowed))


# -- what a repository can hold ------------------------------------------------


@dataclass(frozen=True)
class TargetLimits:
    """What one repository accepts in one deposit. `None` = no limit known."""

    max_files: int | None = None
    max_bytes: int | None = None
    max_file_bytes: int | None = None
    # The repository wants each file's md5 and size before taking its bytes
    # (Figshare does); the sender then reads a file once before sending it.
    needs_md5_first: bool = False


@dataclass(frozen=True)
class PackageFile:
    """One file of the package: where it is in the deposit and how big."""

    key: str
    size: int


def fit_problems(files: Iterable[PackageFile], limits: TargetLimits) -> list[str]:
    """Plain sentences for what stops this package being deposited as it is."""
    items = list(files)
    out: list[str] = []
    total = sum(f.size for f in items)
    if limits.max_files is not None and len(items) > limits.max_files:
        out.append(
            f"The package has {len(items)} files and the repository takes "
            f"{limits.max_files}."
        )
    if limits.max_bytes is not None and total > limits.max_bytes:
        out.append(
            f"The package is {_size(total)} and the repository takes at most "
            f"{_size(limits.max_bytes)}."
        )
    if limits.max_file_bytes is not None:
        for f in items:
            if f.size > limits.max_file_bytes:
                out.append(
                    f"{f.key} is {_size(f.size)} and the repository takes files "
                    f"of at most {_size(limits.max_file_bytes)}."
                )
    return out


def _size(n: int) -> str:
    value = float(n)
    for unit in ("bytes", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.0f} {unit}" if unit == "bytes" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{n} bytes"  # unreachable


# -- metadata ------------------------------------------------------------------

PUBLIC = "public"
RESTRICTED = "restricted"


@dataclass(frozen=True)
class Person:
    """An author. `family` and `given` are empty for an organisation."""

    name: str
    family: str = ""
    given: str = ""
    orcid: str | None = None
    affiliation: str | None = None

    @property
    def is_person(self) -> bool:
        return bool(self.family and self.given)


@dataclass
class DepositMetadata:
    """What every repository is told about a deposit, in neutral form."""

    title: str
    description: str
    creators: list[Person]
    version: str
    date: str  # YYYY-MM-DD
    licence: str | None = None  # the release's own words
    keywords: list[str] = field(default_factory=list)
    doi: str | None = (
        None  # reserved (or the release's), None = the repository mints one
    )
    access: str = PUBLIC
    embargo_until: str | None = None  # YYYY-MM-DD, with `access` restricted

    @property
    def licence_id(self) -> str | None:
        return licence_id(self.licence)


def person(author: dict[str, str]) -> Person:
    """An author of a release as a `Person`: `Family, Given` or `Given Family`
    (as the release's own citation reads a name); one word is an organisation."""
    name = author["name"].strip()
    if "," in name:
        family, _, given = name.partition(",")
    else:
        given, _, family = name.rpartition(" ")
    family, given = family.strip(), given.strip()
    return Person(
        name=f"{family}, {given}" if family and given else name,
        family=family if given else "",
        given=given if family else "",
        orcid=author.get("orcid") or None,
        affiliation=author.get("affiliation") or None,
    )


def metadata_from(
    facts: rules.CitationFacts,
    *,
    access: str = PUBLIC,
    embargo_until: str | None = None,
) -> DepositMetadata:
    """The release's citation as deposit metadata. The description is the
    release's own, or its title when it has none (repositories need one)."""
    if access not in (PUBLIC, RESTRICTED):
        raise ValidationError("Access is public or restricted")
    if embargo_until and access != RESTRICTED:
        raise ValidationError("An embargo needs restricted access")
    return DepositMetadata(
        title=facts.title,
        description=(facts.description or facts.title).strip(),
        creators=[person(a) for a in facts.authors],
        version=facts.name,
        date=facts.date,
        licence=facts.licence,
        keywords=list(facts.keywords),
        doi=facts.doi,
        access=access,
        embargo_until=embargo_until,
    )


def readiness(meta: DepositMetadata) -> list[str]:
    """What must be set before this can be deposited (a DOI is permanent, so a
    deposit without authors or a licence is refused, not guessed)."""
    out = []
    if len((meta.title or "").strip()) < 3:
        # Zenodo drops a shorter title without a word when the draft is saved.
        out.append("Give the release a title of at least 3 characters.")
    if not meta.creators:
        out.append("Add at least one author to the release.")
    if not meta.licence:
        out.append("Choose a licence for the release.")
    return out


# -- licences ------------------------------------------------------------------

_CC = re.compile(
    r"(?:cc|creative[ -]?commons)[ _-]*"
    r"(?P<kind>by(?:[ _-]*nc)?(?:[ _-]*(?:sa|nd))?|zero|0)"
    r"(?:[ _-]*v?(?P<ver>\d\.\d))?",
    re.IGNORECASE,
)
_CC_URL = re.compile(
    r"creativecommons\.org/(?:licenses|publicdomain)/(?P<kind>[a-z-]+)/(?P<ver>\d\.\d)",
    re.IGNORECASE,
)
_LONG = {
    "attribution": "by",
    "attribution noncommercial": "by-nc",
    "attribution sharealike": "by-sa",
    "attribution noderivatives": "by-nd",
    "attribution noncommercial sharealike": "by-nc-sa",
    "attribution noncommercial noderivatives": "by-nc-nd",
}
_PLAIN = {
    "mit": "MIT",
    "mit license": "MIT",
    "apache-2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "odbl": "ODbL-1.0",
    "odbl-1.0": "ODbL-1.0",
    "odc-by": "ODC-By-1.0",
    "odc-by-1.0": "ODC-By-1.0",
    "pddl": "PDDL-1.0",
    "pddl-1.0": "PDDL-1.0",
    "public domain": "CC0-1.0",
}


def licence_id(text: str | None) -> str | None:
    """The SPDX id a licence written as people write it stands for ("CC BY
    4.0", "Creative Commons Attribution 4.0 International", a
    creativecommons.org address, "CC0"), or None when it is not recognised.
    A Creative Commons licence with no version is read as 4.0."""
    if not text or not text.strip():
        return None
    raw = text.strip()
    m = _CC_URL.search(raw)
    if m:
        return _cc(m.group("kind"), m.group("ver"))
    plain = " ".join(raw.lower().split())
    if plain in _PLAIN:
        return _PLAIN[plain]
    m = _CC.fullmatch(
        plain.removesuffix(" international").removesuffix(" license").strip()
    ) or _CC.fullmatch(plain)
    if m:
        return _cc(m.group("kind"), m.group("ver"))
    spelled = re.fullmatch(
        r"(?:creative commons )?(?P<what>attribution(?: noncommercial)?(?: sharealike| noderivatives)?(?: noderivatives)?)"
        r"(?: (?P<ver>\d\.\d))?(?: international)?(?: license)?",
        plain.replace("-", " ")
        .replace("non commercial", "noncommercial")
        .replace("share alike", "sharealike"),
    )
    if spelled and spelled.group("what") in _LONG:
        return _cc(_LONG[spelled.group("what")], spelled.group("ver"))
    return None


def _cc(kind: str, version: str | None) -> str:
    kind = re.sub(r"[ _]+", "-", kind.lower())
    if kind in ("zero", "0", "cc0"):
        return "CC0-1.0"
    return f"CC-{kind.upper()}-{version or '4.0'}"


# -- README and data dictionary -----------------------------------------------


def render_fields_csv(structure: dict[str, Any]) -> str:
    """The data dictionary: one row per field of every kind of record in the
    release (`structure.json`): its kind, name, label, type, whether it is
    required, its unit and the values it allows."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["kind", "field", "label", "type", "required", "unit", "choices"])
    for schema in structure.get("schemas") or []:
        for f in schema.get("fields") or []:
            r = f.get("restrictions") or {}
            choices = r.get("choices") or r.get("options") or []
            if choices and isinstance(choices[0], dict):
                choices = [str(c.get("value", c.get("label", ""))) for c in choices]
            w.writerow(
                [
                    schema.get("label") or schema.get("name") or "",
                    f.get("name") or "",
                    f.get("label") or "",
                    f.get("type") or "",
                    "yes" if f.get("required") else "",
                    r.get("unit") or "",
                    "; ".join(str(c) for c in choices),
                ]
            )
    return out.getvalue()


def render_readme(
    facts: rules.CitationFacts,
    counts: dict[str, Any],
    tables: list[str],
    parts: list[str],
    has_dictionary: bool,
) -> str:
    """README.md for the deposit: what this is, who made it, how to cite it
    (with its DOI when `facts.doi` is set) and what each file holds."""
    lines = [f"# {facts.title}", ""]
    if facts.description:
        lines += [facts.description.strip(), ""]
    lines += [
        f"Version {facts.name}, released {facts.date}.",
        "",
        "## Authors",
        "",
    ]
    for a in facts.authors:
        extra = ", ".join(
            x for x in (a.get("affiliation"), _orcid(a.get("orcid"))) if x
        )
        lines.append(f"- {a['name']}" + (f" ({extra})" if extra else ""))
    if not facts.authors:
        lines.append("- Anonymous")
    if facts.licence:
        lines += ["", "## Licence", "", facts.licence]
    lines += ["", "## How to cite", "", rules.citation_text(facts), ""]
    lines += ["## What is in this deposit", ""]
    bits = []
    if counts.get("records") is not None:
        bits.append(f"{counts['records']:,} records")
    if counts.get("files"):
        bits.append(f"{counts['files']:,} files")
    if bits:
        lines += [", ".join(bits) + ".", ""]
    for t in tables:
        lines.append(f"- `{t}`: a table of one kind of record.")
    if has_dictionary:
        lines.append(
            f"- `{FIELDS_CSV}`: what each column means (type, unit, allowed values)."
        )
    if parts:
        where = ", ".join(f"`{p}`" for p in parts)
        lines.append(
            f"- {where}: the files the records refer to, in folders that follow "
            "the records. Paths in the tables are paths inside the zip."
        )
    lines += [
        "- `manifest-sha256.txt`, `release.json`, `CITATION.cff`: a checksum for every "
        "file, the release's details and its citation.",
        f"- `{COPY_NAME}`: the records in Civex's own format. Import it in Civex "
        "to get the project back, with its structure.",
        "",
        f"Content hash: `{facts.content_hash}`",
        "",
    ]
    return "\n".join(lines)


def _orcid(orcid: str | None) -> str | None:
    return f"ORCID {orcid}" if orcid else None
