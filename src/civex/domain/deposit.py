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
import json
import math
import re
import shutil
import zipfile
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
# At most this many files in one zip part: a zip keeps an entry per file in
# memory while it is written (its central directory), so a part of millions
# of small files would hold them all.
PART_FILES = 10_000
# What a repository is assumed to take when it does not say (Zenodo: about 100).
DEFAULT_FILE_LIMIT = 100
FILES_INDEX = "files-index.csv"
PROCESSING = "processing.md"
OMITTED_NOTES = "omitted-files.jsonl"


def files_go_loose(others: int, files: int, limits: "TargetLimits") -> bool:
    """Whether the attached files are sent as they are: when the whole package
    (the small files beside them and the files) fits the repository's limit on
    files. Otherwise they go in zip parts."""
    limit = limits.max_files if limits.max_files is not None else DEFAULT_FILE_LIMIT
    return files > 0 and others + files <= limit


def flat_name(path: str, taken: set[str]) -> str:
    """A file's name in the deposit when it goes loose: repositories keep no
    folders, so its folders fold into the name; never the same as another's
    (`taken`, lower case, is added to)."""
    flat = " - ".join(p for p in path.split("/") if p) or "file"
    name = flat
    stem, dot, ext = flat.rpartition(".")
    n = 1
    while name.lower() in taken or name.lower() in _RESERVED:
        n += 1
        name = f"{stem} ({n}){dot}{ext}" if dot else f"{flat} ({n})"
    taken.add(name.lower())
    return name


_RESERVED = {
    n.lower()
    for n in (
        "README.md",
        "fields.csv",
        "files-index.csv",
        "processing.md",
        "manifest-sha256.txt",
        "release.json",
        "CITATION.cff",
        "civex-release.zip",
    )
}


def render_files_index(rows: Iterable[tuple[str, str, str, int]]) -> str:
    """`files-index.csv`: (file in this deposit, its folder in the project,
    sha256, bytes) for each loose file."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["file", "path in the project", "sha256", "bytes"])
    for row in rows:
        w.writerow(row)
    return out.getvalue()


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


def split_parts(
    sizes: Iterable[int], part_bytes: int, part_files: int = PART_FILES
) -> list[range]:
    """Cut a run of files (their sizes, in order) into groups of at most
    `part_bytes` and `part_files` files (a file larger than that is a group
    on its own). Always at
    least one group, so an empty release still has its shape. Stable: the same
    sizes always give the same groups, which is what lets a deposit that
    stopped half way carry on with the parts already sent."""
    if part_bytes <= 0:
        raise ValueError("part_bytes must be positive")
    out: list[range] = []
    start = held = count = 0
    for i, size in enumerate(sizes):
        if i > start and (held + size > part_bytes or i - start >= part_files):
            out.append(range(start, i))
            start, held = i, 0
        held += size
        count = i + 1
    out.append(range(start, count))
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
    # A release too large for one record may be split across several, each
    # within `record_bytes` and `record_files` (a margin under the limits).
    multi_record: bool = False
    record_bytes: int | None = None
    record_files: int | None = None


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


def group_records(
    first_bytes: int,
    first_files: int,
    parts: list[int],
    record_bytes: int,
    record_files: int,
) -> list[list[int]]:
    """Which zip parts go in which record, for a package split across several
    records: the first record holds the small files (`first_bytes` in
    `first_files`) and then parts while they fit; each next record takes
    whole parts, at most `record_bytes` and `record_files` each (a part
    larger than `record_bytes` goes in a record of its own). Stable: the same
    sizes always give the same grouping, which a stopped deposit relies on.
    Returns the part indices per record, record 1 first."""
    if record_bytes <= 0 or record_files <= 0:
        raise ValueError("a record holds something")
    out: list[list[int]] = [[]]
    held, count = first_bytes, first_files
    for i, size in enumerate(parts):
        over = held + size > record_bytes or count + 1 > record_files
        if over and (held or count):
            out.append([])
            held = count = 0
        out[-1].append(i)
        held += size
        count += 1
    return out


def part_title(title: str, index: int, records: int) -> str:
    """A record's title when a release is split across `records` records."""
    return title if records <= 1 else f"{title} (part {index} of {records})"


# Zenodo's related identifier relations (InvenioRDM `relation_type` ids).
HAS_PART = "haspart"
IS_PART_OF = "ispartof"
CONTINUES = "continues"


def part_relations(index: int, dois: list[str | None]) -> list[tuple[str, str]]:
    """How record `index` (from 1) of a split deposit is related to the
    others, by DOI: the first has the others as parts; each other is part of
    the first and continues the one before it."""
    if len(dois) <= 1:
        return []
    if index == 1:
        return [(HAS_PART, d) for d in dois[1:] if d]
    out: list[tuple[str, str]] = []
    first, before = dois[0], dois[index - 2]
    if first:
        out.append((IS_PART_OF, first))
    if before and (CONTINUES, before) not in out:
        out.append((CONTINUES, before))
    return out


def part_note(index: int, records: int, first_doi: str | None) -> str:
    """What a part of a split deposit says about itself, after the
    description."""
    if records <= 1:
        return ""
    if index == 1:
        return (
            f"This release is deposited in {records} records because of its "
            "size. This is part 1: it holds the README, the tables and the "
            "records; the other parts hold the rest of the zipped files."
        )
    where = f" ({first_doi})" if first_doi else ""
    return (
        f"Part {index} of {records} of this release: more of its zipped files. "
        f"Part 1{where} holds the README, the tables and the records."
    )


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
    # (relation, DOI) to other records: the parts of a split deposit.
    related: list[tuple[str, str]] = field(default_factory=list)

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
    *,
    loose_files: bool = False,
    processing: bool = False,
    split: bool = False,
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
    if split:
        lines.append(
            "- Because of its size, this release is deposited in several "
            "records: this one (part 1) and the parts it lists as related "
            "works. The zips are spread over them."
        )
    if loose_files:
        lines.append(
            f"- `{FILES_INDEX}`: the files the records refer to are in this "
            "deposit under their own names; this table says which record each "
            "belongs to, its folder in the project, its size and its checksum."
        )
    if processing:
        lines.append(
            f"- `{PROCESSING}`: how the data was processed (the steps only: no "
            "passwords, keys, machine details or logs)."
        )
    lines += _left_out(counts.get("omitted"))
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


def _left_out(omitted: Any) -> list[str]:
    """What the release's rules left out, in plain words (nothing when it left
    nothing out). Files are named by kind and count, never one by one."""
    if not isinstance(omitted, dict):
        return []
    out: list[str] = []
    files, kinds = omitted.get("files") or 0, omitted.get("kinds") or {}
    fields = omitted.get("fields") or []
    if files:
        by_kind = ", ".join(f"{n:,} {k}" for k, n in kinds.items())
        why = []
        reasons = omitted.get("reasons") or {}
        if reasons.get("kind"):
            why.append("their kind")
        if reasons.get("too large"):
            why.append("their size")
        if reasons.get("field"):
            why.append("the field they were in")
        out.append(
            f"- Left out of this release: {files:,} file{'s' if files != 1 else ''} "
            f"({by_kind}; {_size(omitted.get('bytes') or 0)})"
            + (f", because of {' and '.join(why)}" if why else "")
            + f". The records that cited them have no value there; "
            f"`{OMITTED_NOTES}` inside `{COPY_NAME}` lists each file's name, size "
            "and checksum."
        )
    if fields:
        out.append(
            "- Fields left out of this release: "
            + ", ".join(f"`{f}`" for f in fields)
            + "."
        )
    return out


def _orcid(orcid: str | None) -> str | None:
    return f"ORCID {orcid}" if orcid else None


# -- what leaves the project: an allowlist -------------------------------------
#
# A deposit carries schemas and data only: no audit or history, no people but
# the authors the person typed in, nothing secret. Each file of the package is
# made from the fields named here; whatever is not named is not carried.

_BUNDLE_MANIFEST = (
    "format",
    "civex_version",
    "exported_at",
    "schemas",
    "collections",
    "records",
    "files",
    "workflows",
)
_RECORD_LINE = (
    "id",
    "collection",
    "schema",
    "parent",
    "data",
    "created_at",
    "updated_at",
)
_STRUCTURE_SCHEMA = (
    "id",
    "name",
    "label",
    "description",
    "parent_id",
    "display_template",
    "unique_keys",
    "charts",
    "fields",
)
_STRUCTURE_FIELD = (
    "id",
    "name",
    "label",
    "type",
    "required",
    "restrictions",
    "default_value",
)
_STRUCTURE_COLLECTION = ("id", "name", "scope", "timezone")
_RELEASE_JSON = (
    "name",
    "title",
    "description",
    "authors",
    "licence",
    "doi",
    "keywords",
    "scope",
    "content_hash",
    "counts",
    "civex_version",
    "created_at",
    "hash_definition",
)
_AUTHOR = ("name", "orcid", "affiliation")
# Members of a release's bundle that are carried as they are (generated from
# the citation facts, which hold only what the person entered).
_VERBATIM = (
    rules.CITATION_CFF,
    rules.RECORD_HASHES,
    "omitted-files.jsonl",
    "release-rules.json",
)


def _only(raw: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: raw[k] for k in keys if isinstance(raw, dict) and k in raw}


def public_structure(raw: Any) -> dict[str, Any]:
    """`structure.json` reduced to the fields a release's hash is made of."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "schemas": [
            _only(s, _STRUCTURE_SCHEMA)
            | {
                "fields": [
                    _only(f, _STRUCTURE_FIELD)
                    for f in (s.get("fields") or [])
                    if isinstance(f, dict)
                ]
            }
            for s in raw.get("schemas") or []
            if isinstance(s, dict)
        ],
        "collections": [
            _only(c, _STRUCTURE_COLLECTION)
            for c in raw.get("collections") or []
            if isinstance(c, dict)
        ],
    }


def public_release_json(raw: Any) -> dict[str, Any]:
    out = _only(raw, _RELEASE_JSON)
    out["authors"] = [
        _only(a, _AUTHOR)
        for a in (raw.get("authors") if isinstance(raw, dict) else None) or []
    ]
    return out


def public_copy(src: zipfile.ZipFile, dst: zipfile.ZipFile) -> list[str]:
    """Copy a release's bundle of records to `dst`, member by member, carrying
    only what is on the allowlist (fields of the structure, the records, the
    release's own details) and nothing else: no workflows, no unknown member,
    no unlisted key in a JSON member. Returns the names left out. Streams the
    records, so memory does not grow with their number."""
    left_out: list[str] = []
    names = set(src.namelist())
    for name in src.namelist():
        if name.endswith("/"):
            continue
        if name == "bundle.json":
            raw = json.loads(src.read(name))
            kept = _only(raw, _BUNDLE_MANIFEST)
            if "workflows" in kept:
                kept["workflows"] = 0
            dst.writestr(name, json.dumps(kept, indent=1))
        elif name == rules.STRUCTURE_JSON:
            dst.writestr(
                name, json.dumps(public_structure(json.loads(src.read(name))), indent=1)
            )
        elif name == rules.RELEASE_JSON:
            dst.writestr(
                name,
                json.dumps(public_release_json(json.loads(src.read(name))), indent=1),
            )
        elif name == "records.jsonl":
            with src.open(name) as f, dst.open(name, "w", force_zip64=True) as out:
                for raw_line in f:
                    if not raw_line.strip():
                        continue
                    line = _only(json.loads(raw_line), _RECORD_LINE)
                    out.write(
                        (
                            json.dumps(line, ensure_ascii=False, separators=(",", ":"))
                            + "\n"
                        ).encode("utf-8")
                    )
        elif name in _VERBATIM:
            # Streamed: the record hashes grow with the records.
            with src.open(name) as f, dst.open(name, "w", force_zip64=True) as out:
                shutil.copyfileobj(f, out, 1 << 16)
        else:
            left_out.append(name)
    del names
    return left_out


# -- how the data was processed (opt in) ---------------------------------------

_SECRET_WORD = r"(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|auth(?:orization)?|credential)s?"
_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "an address with a user name and password in it",
        re.compile(r"[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@", re.I),
    ),
    (
        "a password, key or token written out",
        re.compile(
            rf"(?:^|[\s\"'_.-]){_SECRET_WORD}[\"']?\s*[:=]\s*[\"']?(?![\"'$<{{(])(?!\d+\b)[^\s\"']{{4,}}",
            re.I,
        ),
    ),
    (
        "a password, key or token given as an option",
        re.compile(
            rf"--[a-z-]*{_SECRET_WORD}[= ]+(?![-$<{{(])(?!\d+\b)[^\s]{{4,}}", re.I
        ),
    ),
    (
        "a user name and password given as an option",
        re.compile(r"(?:^|\s)(?:-u|--user)[= ]+[^\s:$]+:(?![$<{(])[^\s]{3,}"),
    ),
    ("an Authorization header", re.compile(r"authorization:\s*\S+\s+\S{6,}", re.I)),
    (
        "a private key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ),
    (
        "a key in a well-known format",
        re.compile(
            r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}"
            r"|xox[baprs]-[\w-]{10,}|sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,})\b"
        ),
    ),
]
_TOKENISH = re.compile(r"[A-Za-z0-9+_=-]{24,}")


def _entropy(text: str) -> float:
    counts = {c: text.count(c) for c in set(text)}
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def secret_finding(text: str) -> str | None:
    """What in `text` looks like a secret (a plain phrase), or None."""
    for what, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return what
    for m in _TOKENISH.finditer(text):
        t = m.group(0)
        if (
            any(c.isdigit() for c in t)
            and any(c.isalpha() for c in t)
            and _entropy(t) >= 4.0
        ):
            return "a long random-looking string"
    return None


@dataclass
class ProcessingStep:
    id: str
    name: str | None
    command: str | None  # a step that runs a command line
    built_in: str | None  # else the built-in step it uses
    settings: dict[str, Any]
    inputs: dict[str, str]
    when: str | None
    files: list[str] | None


@dataclass
class ProcessingWorkflow:
    name: str
    description: str | None
    kind: str | None
    steps: list[ProcessingStep]


def processing_of(wf: Any) -> ProcessingWorkflow:
    """The steps of a parsed workflow (`workflows.definition.WorkflowDef`) as
    the deposit tells them: what each step does and takes in. Not the
    triggers, the computer or image it runs on, the setup commands, the
    declared secrets, the permissions, the sandbox or any log."""
    steps = []
    for st in wf.steps:
        steps.append(
            ProcessingStep(
                id=st.id,
                name=st.name,
                command=st.run.command if st.run else None,
                built_in=None if st.run else st.plugin,
                settings={} if st.run else dict(st.config or {}),
                inputs=dict(st.inputs or {}),
                when=st.if_,
                files=list(st.run.files) if st.run and st.run.files else None,
            )
        )
    return ProcessingWorkflow(wf.name, wf.description, wf.record_schema, steps)


def render_processing(
    workflows: list[ProcessingWorkflow],
) -> tuple[str, list[str]]:
    """`processing.md` and what stops it being deposited: a step (or a
    workflow's description) that holds something that looks like a secret is
    named, in a plain sentence, and the text is not to be sent."""
    problems: list[str] = []
    lines = [
        "# How the data was processed",
        "",
        "The steps below were run on the records. This lists what each step "
        "does, not where or on what it ran.",
        "",
    ]
    for wf in workflows:
        lines += [f"## {wf.name}", ""]
        if wf.description:
            lines += [wf.description.strip(), ""]
            _scan(problems, f"The description of '{wf.name}'", wf.description)
        if wf.kind:
            lines += [f"Runs on each record of the kind `{wf.kind}`.", ""]
        for i, st in enumerate(wf.steps, 1):
            title = st.name or st.id
            lines.append(f"{i}. **{title}**")
            where = f"Step '{title}' of '{wf.name}'"
            if st.command:
                lines += ["", "   ```", f"   {st.command}", "   ```"]
                _scan(problems, where, st.command)
            else:
                lines.append(f"   Uses the built-in step `{st.built_in}`.")
                if st.settings:
                    text = json.dumps(
                        st.settings, indent=2, default=str, sort_keys=True
                    )
                    lines += ["", "   ```json"] + [
                        f"   {ln}" for ln in text.splitlines()
                    ]
                    lines.append("   ```")
                    _scan(problems, where, text)
            if st.files:
                lines.append(f"   Files taken in: {', '.join(st.files)}.")
            if st.inputs:
                lines.append(
                    "   Takes in: "
                    + ", ".join(f"{k} from {v}" for k, v in sorted(st.inputs.items()))
                    + "."
                )
            if st.when:
                lines.append(f"   Only when: `{st.when}`.")
                _scan(problems, where, st.when)
            lines.append("")
    return "\n".join(lines), problems


def _scan(problems: list[str], where: str, text: str) -> None:
    found = secret_finding(text)
    if found:
        problems.append(
            f"{where} holds {found}. Take it out of the step (a secret belongs "
            "in the project's secrets, never in the command) or leave the "
            "processing steps out of the deposit."
        )
