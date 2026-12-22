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
import hashlib
import io
import json
import math
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

from civex.domain import release as rules
from civex.domain import release_views
from civex.domain.citation import Funding, Licence, Party, RelatedIdentifier
from civex.domain.exceptions import ValidationError

# -- the package ---------------------------------------------------------------

README = "README.md"
FIELDS_CSV = "fields.csv"
# Repositories keep files by name, with no folders: a table is `data-<name>.csv`.
DATA_PREFIX = "data-"
COPY_NAME = release_views.COPY_NAME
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
        "release.json",
        "CITATION.cff",
        "datacite.json",
        "datapackage.json",
        "bagit.txt",
        "bag-info.txt",
        "manifest-sha256.txt",
        "tagmanifest-sha256.txt",
        release_views.COPY_NAME,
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
    # The kinds of identifier (DataCite relatedIdentifierType) a related work
    # may have there; None = any.
    related_schemes: frozenset[str] | None = None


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


@dataclass
class DepositMetadata:
    """What every repository is told about a deposit, in neutral form: the
    release's frozen citation, its version and date, and the deposit's own
    choices (access, embargo, the DOI reserved for it)."""

    title: str
    description: str
    creators: list[Party]
    version: str
    date: str  # YYYY-MM-DD
    contributors: list[Party] = field(default_factory=list)
    licence: Licence | None = None
    keywords: list[str] = field(default_factory=list)
    language: str | None = None  # a language tag: en, pt-BR
    funding: list[Funding] = field(default_factory=list)
    # The works the person related this one to.
    related_identifiers: list[RelatedIdentifier] = field(default_factory=list)
    # Who the person said publishes it; None: the repository's own name.
    publisher: str | None = None
    # The data dictionary, as technical information.
    technical_info: str | None = None
    doi: str | None = (
        None  # reserved (or the release's), None = the repository mints one
    )
    access: str = PUBLIC
    embargo_until: str | None = None  # YYYY-MM-DD, with `access` restricted
    # (relation, DOI) to other records: the parts of a split deposit.
    related: list[tuple[str, str]] = field(default_factory=list)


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
    c = facts.citation
    return DepositMetadata(
        title=facts.title,
        description=(facts.description or facts.title).strip(),
        creators=list(c.creators),
        contributors=list(c.contributors),
        version=facts.name,
        date=facts.date,
        licence=c.licence,
        keywords=list(c.keywords),
        language=c.language,
        funding=list(c.funding),
        related_identifiers=list(c.related_identifiers),
        publisher=c.publisher,
        technical_info=rules.data_dictionary(facts.structure) or None,
        doi=facts.doi,
        access=access,
        embargo_until=embargo_until,
    )


# Where a release's frozen citation is corrected (the release's page).
_FIX = "on the release's Citation page"


def readiness(meta: DepositMetadata, limits: TargetLimits | None = None) -> list[str]:
    """What must be set before this can be deposited (a DOI is permanent, so a
    deposit without authors or a licence is refused, not guessed; nothing of
    the citation is dropped without a word). Authors, licence, grants and
    related works are the project's citation, frozen into the release: they
    are corrected on the release."""
    out = []
    if len((meta.title or "").strip()) < 3:
        # Zenodo drops a shorter title without a word when the draft is saved.
        out.append("Give the release a title of at least 3 characters.")
    if not meta.creators:
        out.append(f"Add at least one author {_FIX}.")
    if meta.licence is None:
        out.append(f"Choose a licence {_FIX}.")
    for f in meta.funding:
        # A grant is deposited by its title and number together.
        if f.award_number and not f.award_title:
            out.append(
                f"Give the title of grant {f.award_number} ({f.funder_name}) {_FIX}."
            )
        elif f.award_title and not f.award_number:
            out.append(
                f"Give the number of grant '{f.award_title}' ({f.funder_name}) {_FIX}."
            )
    if limits is not None and limits.related_schemes is not None:
        for r in meta.related_identifiers:
            if r.scheme not in limits.related_schemes:
                out.append(
                    f"The repository can't take a related work identified by "
                    f"{r.scheme} ({r.identifier}): give it by another kind of "
                    f"identifier, or remove it, {_FIX}."
                )
    return out


# -- README and data dictionary -----------------------------------------------


def render_fields_csv(structure: dict[str, Any]) -> str:
    """The data dictionary: one row per field of every kind of record in the
    release (`structure.json`): its kind, name, label, type, whether it is
    required, its unit and the values it allows."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(
        [
            "kind",
            "field",
            "label",
            "type",
            "required",
            "unit",
            "choices",
            "description",
            "term",
        ]
    )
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
                    f.get("description") or "",
                    f.get("term") or "",
                ]
            )
    return out.getvalue()


def render_readme(
    facts: rules.CitationFacts,
    counts: dict[str, Any],
    parts: list[str],
    has_dictionary: bool,
    *,
    loose_files: bool = False,
    processing: bool = False,
    split: bool = False,
    views: Iterable[str] = (),
) -> str:
    """README.md for the deposit: what this is, who made it, how to cite it
    (with its DOI when `facts.doi` is set), the formats it comes in (the
    release's `views`, as its page lists them) and how its files go
    together."""
    lines = [f"# {facts.title}", ""]
    if facts.description:
        lines += [facts.description.strip(), ""]
    lines += [
        f"Version {facts.name}, released {facts.date}.",
        "",
        "## Authors",
        "",
    ]
    for p in facts.creators:
        extra = ", ".join(
            [a.name for a in p.affiliations]
            + ([f"ORCID {p.orcid}"] if p.is_person and p.orcid else [])
        )
        lines.append(f"- {p.full_name}" + (f" ({extra})" if extra else ""))
    if not facts.creators:
        lines.append("- Anonymous")
    lic = facts.citation.licence
    if lic:
        text = lic.label + (f" ({lic.spdx_id})" if lic.name and lic.spdx_id else "")
        lines += ["", "## Licence", "", text + (f": {lic.url}" if lic.url else "")]
    lines += ["", "## How to cite", "", rules.citation_text(facts), ""]
    lines += ["## What is in this deposit", ""]
    bits = []
    if counts.get("records") is not None:
        bits.append(f"{counts['records']:,} records")
    if counts.get("files"):
        bits.append(f"{counts['files']:,} files")
    if bits:
        lines += [", ".join(bits) + ".", ""]
    offered = set(views)
    shown = [v for v in release_views.VIEWS if v.key in offered]
    if shown:
        lines += ["It comes in these formats:", ""]
        for v in shown:
            where = release_views.FILES_OF.get(v.key)
            lines.append(
                f"- **{v.label}**" + (f" ({where})" if where else "") + f": {v.line}."
            )
        lines.append("")
    lines += [
        "`release.json` (the release's details, each format's version and "
        "checksum) and `CITATION.cff` (its citation) come with every format.",
        "",
    ]
    if parts:
        where = ", ".join(f"`{p}`" for p in parts)
        whole = (
            "a BagIt bag: `bagit.py --validate` checks every file"
            if release_views.BAGIT in offered
            else "its folder"
        )
        lines += [
            f"Download every file into one folder and unzip {where} there: "
            f"you then have the release as its own download gives it ({whole}).",
            "",
        ]
        if release_views.BAGIT in offered:
            lines += [
                "`release.json`, `CITATION.cff`, `datacite.json` and "
                "`datapackage.json` beside the zips are copies of those in the "
                "bag's `data/` folder, so they can be read here.",
                "",
            ]
    if has_dictionary:
        lines.append(
            f"- `{FIELDS_CSV}`: what each column means (type, unit, allowed "
            "values, description)."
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


# -- what leaves the project: an allowlist -------------------------------------
#
# Every view of a release (its Civex copy, a deposit) carries what describes
# the data: schemas, collections, records, workflows and their step scripts,
# with descriptions unless the release leaves them out. What stays behind is
# what is private to the project or its people: who did what and when beyond
# the records' own dates (history, accounts, `created_by`), where it syncs
# (positions, server), how it was withdrawn or yanked, any member or key not
# named here, and any workflow file that looks like it holds a secret.

_BUNDLE_MANIFEST = (
    "format",
    "project_id",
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
_RELEASE_JSON = (
    "left_out",
    "views",
    "descriptions",
    "name",
    "title",
    "description",
    "doi",
    "scope",
    "content_hash",
    "counts",
    "civex_version",
    "created_at",
    "hash_definition",
)
# Members of a release's bundle that are carried as they are (generated from
# the citation facts, which hold only what the person entered).
_VERBATIM = (
    rules.CITATION_CFF,
    rules.DATACITE_JSON,
    rules.RECORD_HASHES,
    "omitted-files.jsonl",
    "release-rules.json",
)
#: The bundle's workflow members: the workflows and their steps' scripts.
_CODE = ("workflows/", "steps/")


def _only(raw: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: raw[k] for k in keys if isinstance(raw, dict) and k in raw}


def public_release_json(raw: Any) -> dict[str, Any]:
    out = _only(raw, _RELEASE_JSON)
    out["citation"] = rules.public_citation(
        raw.get("citation") if isinstance(raw, dict) else None
    )
    return out


#: A fixed date for every member written, so the same release gives the same
#: bytes every time (a release view is generated, never kept).
FIXED_DATE = (1980, 1, 1, 0, 0, 0)
#: The most bytes one chunk of `public_members` holds (a line longer than
#: this is a chunk of its own): what a caller streaming it holds at once.
CHUNK_BYTES = 1 << 16


def public_members(
    src: zipfile.ZipFile,
    descriptions: bool = True,
    left_out: list[str] | None = None,
    code: dict[str, Any] | None = None,
    confirmed: dict[str, Any] | None = None,
) -> Iterator[tuple[str, Iterator[bytes]]]:
    """The members of a release's bundle as they may leave the project, each
    (name, its bytes in chunks): only what is on the allowlist (the
    structure, the records, the workflows and their scripts, the release's
    own details), no unknown member, no unlisted key in a JSON member, no
    workflow file `left_out_code` keeps back (`code`: the release's listing,
    read from `src` when it has none yet; `confirmed`: its maker's
    confirmation). Without
    `descriptions`, kinds', fields' and collections' descriptions and terms
    are left out too (and the bundle's own datacite.json, whose technical
    information names them). `bundle.json` and `release.json` come last;
    `release.json` names what was left out that the release holds
    (`left_out`), so its content hash is not mistaken for this copy's. The
    names left out are added to `left_out`. Every way a release leaves the
    project goes through this: its Civex copy, its bundle download, a saved
    copy, a deposit."""
    dropped: list[str] = [] if left_out is None else left_out
    if not code or "files" not in code:
        code = code_listing(src)
    secret = left_out_code(code, confirmed)
    changed: list[str] = []
    if not descriptions:
        changed.append("descriptions")
    changed += secret

    def one(data: bytes) -> Iterator[bytes]:
        yield data

    def lines(name: str) -> Iterator[bytes]:
        with src.open(name) as f:
            batch = bytearray()
            for raw_line in f:
                if not raw_line.strip():
                    continue
                line = _only(json.loads(raw_line), _RECORD_LINE)
                data = (
                    json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n"
                ).encode("utf-8")
                if batch and len(batch) + len(data) > CHUNK_BYTES:
                    yield bytes(batch)
                    batch = bytearray()
                batch += data
            if batch:
                yield bytes(batch)

    def stream(name: str) -> Iterator[bytes]:
        with src.open(name) as f:
            while chunk := f.read(CHUNK_BYTES):
                yield chunk

    workflows = 0
    names = src.namelist()
    for name in names:
        if name.endswith("/") or name in ("bundle.json", rules.RELEASE_JSON):
            continue
        if name == rules.STRUCTURE_JSON:
            structure = rules.public_structure(json.loads(src.read(name)), descriptions)
            yield name, one(json.dumps(structure, indent=1).encode("utf-8"))
        elif name == "records.jsonl":
            yield name, lines(name)
        elif name.startswith(_CODE) and name not in secret:
            yield name, stream(name)
            workflows += name.startswith("workflows/")
        elif name in _VERBATIM and (descriptions or name != rules.DATACITE_JSON):
            yield name, stream(name)  # the record hashes grow with the records
        else:
            dropped.append(name)
    if rules.RELEASE_JSON in names:
        release = public_release_json(json.loads(src.read(rules.RELEASE_JSON)))
        if changed:
            release["left_out"] = changed
        yield rules.RELEASE_JSON, one(json.dumps(release, indent=1).encode("utf-8"))
    if "bundle.json" in names:
        kept = _only(json.loads(src.read("bundle.json")), _BUNDLE_MANIFEST)
        if not descriptions:
            for key in ("schemas", "collections"):
                if isinstance(kept.get(key), list):
                    kept[key] = [rules.undescribed(x) for x in kept[key]]
        if "workflows" in kept:
            kept["workflows"] = workflows
        yield "bundle.json", one(json.dumps(kept, indent=1).encode("utf-8"))


#: The most bytes of a workflow file the secret check reads: a bigger one
#: (or one that is not text) is listed as not checked, and not flagged.
SCAN_BYTES = 1 << 20
#: What `releases.code` holds for a release made before code was listed,
#: until its bundle is read (`ReleaseService.code_of`).
CODE_UNREAD: dict[str, Any] = {"unread": True}


def _look_at(src: zipfile.ZipFile, info: zipfile.ZipInfo) -> dict[str, Any]:
    """One workflow file of a bundle as its listing names it: its sha256
    (read in chunks), size, and what the secret check found on which line
    (`checked` false when it was too big or not text to read)."""
    digest, head = hashlib.sha256(), bytearray()
    small = info.file_size <= SCAN_BYTES
    with src.open(info) as f:
        while chunk := f.read(CHUNK_BYTES):
            digest.update(chunk)
            if small:
                head += chunk
    entry: dict[str, Any] = {
        "name": info.filename,
        "sha256": digest.hexdigest(),
        "size": info.file_size,
        "checked": False,
        "flag": None,
        "line": None,
    }
    try:
        text = bytes(head).decode("utf-8") if small else ""
    except UnicodeDecodeError:
        return entry
    if small and "\0" not in text:
        entry["checked"] = True
        if found := secret_finding(text):
            entry["flag"], entry["line"] = found.what, found.line
    return entry


def code_listing(src: zipfile.ZipFile) -> dict[str, Any] | None:
    """The workflow files a release's bundle holds (`workflows/`, `steps/`),
    for the person making it to look at before it is published: each as
    `_look_at` lists it, those flagged first; and a hash of the whole list,
    which a confirmation names. None when it holds no code."""
    files = [
        _look_at(src, info)
        for info in src.infolist()
        if not info.is_dir() and info.filename.startswith(_CODE)
    ]
    if not files:
        return None
    files.sort(key=lambda f: (f["flag"] is None, f["name"]))
    text = json.dumps(files, sort_keys=True, separators=(",", ":"))
    return {"hash": hashlib.sha256(text.encode("utf-8")).hexdigest(), "files": files}


def left_out_code(
    code: dict[str, Any] | None, confirmed: dict[str, Any] | None
) -> list[str]:
    """The workflow files that never leave the project: those the secret
    check flagged, except any the maker, confirming this very listing, said
    holds no secret (`include`). The one place this is decided."""
    files = (code or {}).get("files") or []
    seen = confirmed or {}
    kept = (
        set(seen.get("include") or [])
        if seen.get("hash") == (code or {}).get("hash")
        else set()
    )
    return sorted(f["name"] for f in files if f["flag"] and f["name"] not in kept)


def member_entry(name: str, compression: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=FIXED_DATE)
    info.compress_type = compression
    return info


def write_members(
    dst: zipfile.ZipFile,
    members: Iterable[tuple[str, Iterable[bytes]]],
    compression: int,
) -> Iterator[str | None]:
    """Write (name, chunks) members to `dst`, streamed, each with the fixed
    date: yields None after each chunk (a caller streaming `dst` drains it
    then) and the member's name once it is written."""
    for name, chunks in members:
        entry = member_entry(name, compression)
        with dst.open(entry, "w", force_zip64=True) as out:
            for chunk in chunks:
                out.write(chunk)
                yield None
        yield name


def public_copy(
    src: zipfile.ZipFile,
    dst: zipfile.ZipFile,
    descriptions: bool = True,
    code: dict[str, Any] | None = None,
    confirmed: dict[str, Any] | None = None,
) -> list[str]:
    """Write `public_members` of a release's bundle to `dst`, streamed, so
    memory does not grow with the records. Returns the names left out."""
    left_out: list[str] = []
    members = public_members(src, descriptions, left_out, code, confirmed)
    for _ in write_members(dst, members, dst.compression):
        pass
    return left_out


# -- how the data was processed (opt in) ---------------------------------------

# What counts as a secret: a value given to a secret's name (on a name
# boundary: PGPASSWORD, DB_PW, api_key, MAPBOX_KEY; not bypass, keyword,
# monkey, primary_key), never code (a call, an index, a reference, a
# placeholder, yes/no or a number); and keys in shapes that are nothing else.
_SECRET_WORDS = ("password", "passwd", "passphrase", "secret", "token", "credential")
_SHORT_WORDS = {"pass", "pw", "pwd", "passwords", "tokens", "credentials"}
_WORDS = _SHORT_WORDS | set(_SECRET_WORDS) | {"key", "api_key", "apikey"}
# A key is a secret's name only with one of these before it (api_key,
# accessKey), or in an environment variable's capitals (MAPBOX_KEY).
_KEY_KINDS = {
    "api",
    "access",
    "secret",
    "private",
    "client",
    "signing",
    "encryption",
    "master",
    "license",
    "licence",
    "app",
    "auth",
}
# A name ending in one of these is about a secret, not one (token_file,
# secret_name, password_env, api_key_id).
_ABOUT = {
    "file",
    "path",
    "name",
    "names",
    "env",
    "var",
    "id",
    "ids",
    "type",
    "url",
    "uri",
    "dir",
    "count",
    "length",
    "size",
    "limit",
    "len",
    "max",
    "min",
    "field",
    "column",
    "header",
    "ref",
    "hint",
    "prompt",
    "label",
    "secrets",
}
_NOT_VALUES = {
    "true",
    "false",
    "null",
    "none",
    "yes",
    "no",
    "lambda",
    "self",
    "str",
    "bytes",
    "string",
    "required",
    "optional",
}
_GIVEN = re.compile(
    r"(?:--(?P<opt>[A-Za-z][\w-]*)[= ]+"
    r"|(?<![\w.-])(?P<name>[A-Za-z_][\w.-]*)[\"']?\]?(?P<gap>[ \t]*(?P<sep>[:=])[ \t]*))"
    r"(?P<quote>[\"']?)(?P<value>[^\s\"'`,;)}\]]+)"
)
_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "an address with a user name and password in it",
        re.compile(
            r"(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://[^\s/:@]+:(?!(?:pass|password|secret|\*+)@)[^\s/@]+@",
            re.I,
        ),
    ),
    (
        "a user name and password given as an option",
        re.compile(r"(?:^|\s)(?:-u|--user)[= ]+[^\s:$]+:(?![$<{(])[^\s]{3,}"),
    ),
    (
        "an Authorization header",
        re.compile(r"authorization[\"']?\s*:\s*[\"']?\S+\s+(?![{$<])\S{6,}", re.I),
    ),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "a key in a well-known format",
        re.compile(
            r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}"
            r"|xox[baprs]-[\w-]{10,}|sk-[A-Za-z0-9_-]{20,}|[sr]k_live_\w{20,}"
            r"|AIza[0-9A-Za-z_-]{30,})\b"
        ),
    ),
]
# A long run of letters and digits in both cases, as random as a key is (a
# hash's lower-case hex is not counted: an MD5 or a UUID is no secret).
_TOKENISH = re.compile(r"[A-Za-z0-9+=-]{24,}")


def _secret_name(name: str) -> int:
    """2: a secret's name; 1: a key's that is one only with a random-looking
    value (MAPBOX_KEY, not COUNTS_KEY = "civex:counts"); 0: neither."""
    parts = [
        p
        for p in re.split(r"[_.-]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name))
        if p
    ]
    low = [p.lower() for p in parts]
    if not low or low[-1] in _ABOUT:
        return 0
    for i, p in enumerate(low):
        if p in _SHORT_WORDS or p.endswith(_SECRET_WORDS):
            return 2
        if p.endswith("key"):
            if (p[:-3] or (low[i - 1] if i else "")) in _KEY_KINDS:
                return 2
            if p == "key" and name.isupper():
                return 1
    return 0


# A word after a value on its line (before any comment): a sentence. Lazy,
# so it reads no further than the next word.
_MORE_WORDS = re.compile(r"[^\n#\w]*\w")


def _written_out(m: re.Match[str]) -> bool:
    """Whether a value given to a name is written out, not code or prose: no
    call, index, reference, placeholder, yes/no or number; unquoted, no
    other name (`password=password`, `api_key=new_key`, `args.token`) and
    not the start of a sentence (`token: sign in again`)."""
    strength = _secret_name(m["opt"] or m["name"])
    value = m["value"].rstrip(":")
    if (
        not strength
        or len(value) < 4
        or value[0] in "$<{(%["
        or value.lower() in _NOT_VALUES
        or re.fullmatch(r"[\d_.]+", value)
        or any(c in value for c in "([")  # a call or an index: code
    ):
        return False
    digits = any(c.isdigit() for c in value)
    if strength == 1 and not (digits or not value.islower()):
        return False
    named = re.fullmatch(r"[A-Za-z_][\w.]*", value)
    if value.lower() == (m["opt"] or m["name"]).lower() or value.lower() in _WORDS:
        return False  # a name for one: TOKEN = "token", password: password
    if not m["quote"]:
        if named and _secret_name(value.rsplit(".", 1)[-1]):
            return False  # a reference to one: password=password, args.token
        shell = m["name"] and m["name"].isupper() and m["gap"] == "="
        if named and not digits and not shell and (m["sep"] != ":" or "." in value):
            return False  # another name: code (a shell NAME=word is not)
        if m["sep"] == ":" and _MORE_WORDS.match(m.string, m.end()):
            return False  # a sentence, not a setting
    return True


@dataclass(frozen=True)
class Finding:
    """What looks like a secret, and on which line (from 1)."""

    line: int
    what: str


def secret_finding(text: str) -> Finding | None:
    """What in `text` looks like a secret (a plain phrase, and its line), or
    None. The text found is never kept or shown."""
    hits: list[tuple[int, str]] = []
    for what, pattern in _SECRET_PATTERNS:
        if m := pattern.search(text):
            hits.append((m.start(), what))
    for m in _GIVEN.finditer(text):
        if _written_out(m):
            hits.append((m.start(), "a password, key or token written out"))
            break
    for m in _TOKENISH.finditer(text):
        t = m.group(0)
        if (
            any(c.isdigit() for c in t)
            and any(c.islower() for c in t)
            and any(c.isupper() for c in t)
            and _entropy(t) >= 4.0
        ):
            hits.append((m.start(), "a long random-looking string"))
            break
    if not hits:
        return None
    at, what = min(hits)
    return Finding(text.count("\n", 0, at) + 1, what)


def _entropy(text: str) -> float:
    counts = {c: text.count(c) for c in set(text)}
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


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
            f"{where} holds {found.what}. Take it out of the step (a secret belongs "
            "in the project's secrets, never in the command) or leave the "
            "processing steps out of the deposit."
        )
