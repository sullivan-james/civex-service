"""A release: a frozen, citable copy of a project's data.

A person names a version (`v1`, `2026-thesis`), gives it a title, a
description and an optional DOI, and says what it covers (the whole project, some collections, or the
records a query lists). civex writes a small bundle of exactly those records
(`domain/bundle.py`, the one exporter, without files), keeps it in the object
store like any file, and records a manifest: the content hash, counts, the
history position it was taken at and the civex that made it. Who made the
data, its licence, funding and the rest are the project's citation
(`domain/citation.py`), frozen into the release when it is made. The files the
records cite are not copied: the release owns them where they already are.

Beside the records the bundle holds `structure.json` (the schemas, with
their fields, and the collections, each with its id, as they were, terms and
descriptions included) and
`records.hashes`: one line per record, sorted by id, `<id> <record hash>
<collection id>`. A **record hash** (`record_hash`) is the sha256 of the
canonical JSON of the record's id, collection id, schema id, parent id and
its stored values keyed by **field id**: only the live, stored fields of its
kind (a formula's value is worked out, never stored), blank values left out,
and what a read adds to a file value (`location`, `resolved_filename`)
stripped. Renaming a field or changing a label changes no record hash; the
same definition hashes a live record (`ReleaseService.compare`) and a line of
the bundle (`line_hashes`), so a record whose values are as they were (an
edit undone included) hashes the same.

The **content hash** is over what the release holds, never the zip's bytes:
`sha256:` + the sha256 of, in order, a header line, `structure.json`
(canonical JSON), the sorted `(id, record hash)` pairs of `records.hashes`,
the sha256 of every file the records cite, sorted (a file's hash is its
content, so the files are covered without reading one), then the workflows
(name and sha256 of their bytes), sorted. Canonical JSON is
`sort_keys`, no spaces, UTF-8. `release.json`, `CITATION.cff` and
`datacite.json` (written after the hash) are not part of it. `hash_bundle` recomputes it from the
sidecar and checks the sidecar against the record lines.

This module is pure: the rules for a release's words, the hash, and the
citation forms. `services/release_service.py` makes and keeps releases.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from civex.domain import bundle as spec
from civex.domain.citation import Citation, Party, check_doi
from civex.domain.audit_diff import strip_derived
from civex.domain.field_descriptors import COMPUTED_DTYPES
from civex.domain.exceptions import ValidationError
from civex.domain.query import RecordQuery
from civex.domain.release_rules import OMITTED_FILES, RULES_JSON, ReleaseRules

HASH_PREFIX = "sha256:"
# Bumped only if what the hash covers changes; written into the header line, so
# an old hash can never be mistaken for one over different contents.
HASH_VERSION = 2

# Members the release adds to its bundle after hashing it.
RELEASE_JSON = "release.json"
CITATION_CFF = "CITATION.cff"
DATACITE_JSON = "datacite.json"
RELEASE_MEMBERS = frozenset({RELEASE_JSON, CITATION_CFF, DATACITE_JSON})

# A release's name: a version people type and cite (`v1`, `2026-thesis`).
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_TITLE = 300
MAX_DESCRIPTION = 10_000

# What a release *is*: fixed once made. Everything else is citation metadata a
# person may correct (each correction is in history), plus the withdrawal and
# the yank.
CONTENT_FIELDS = frozenset(
    {
        "id",
        "name",
        "scope",
        "content_hash",
        "bundle_sha256",
        "bundle_size",
        "counts",
        "feed_seq",
        "civex_version",
        "created_at",
        "created_by",
    }
)
METADATA_FIELDS = (
    "title",
    "description",
    "doi",
    # The frozen copy of the project's citation (`domain/citation.py`).
    "citation",
    # Which views it offers (`domain/release_views.py`).
    "views",
    # Whether kinds' and fields' descriptions and terms go with it (every
    # view, its Civex copy, a deposit).
    "descriptions",
)


# Names the release routes use themselves (`/releases/captures/{id}`).
RESERVED_NAMES = frozenset({"captures"})


def check_name(name: Any) -> str:
    text = str(name or "").strip()
    if not _NAME.match(text):
        raise ValidationError(
            "A release's name is a version like 'v1' or '2026-thesis': letters, "
            "digits, '.', '_' and '-', starting with a letter or digit, at most "
            "64 characters"
        )
    if text.lower() in RESERVED_NAMES:
        raise ValidationError(f"'{text}' can't be a release's name: pick another")
    return text


def require_typed_name(name: str, typed: str | None) -> None:
    """Yanking can't be undone: it is asked for by typing the release's
    name (`?confirm=<name>`), wherever it is asked for."""
    if typed != name:
        raise ValidationError(
            f"Yanking can't be undone: type the release's name ({name}) to confirm"
        )


def check_metadata(values: dict[str, Any]) -> dict[str, Any]:
    """A release's own words in `values` (only the keys given), tidied and
    checked: a title is needed, a DOI looks like one. The citation is the
    caller's to check (`citation.check_citation`)."""
    out: dict[str, Any] = {}
    if "views" in values:
        from civex.domain import release_views

        out["views"] = release_views.check(values["views"])
    if "descriptions" in values:
        if not isinstance(values["descriptions"], bool):
            raise ValidationError("descriptions is yes or no (true or false)")
        out["descriptions"] = values["descriptions"]
    if "title" in values:
        title = str(values["title"] or "").strip()
        if not title:
            raise ValidationError("A release needs a title")
        if len(title) > MAX_TITLE:
            raise ValidationError(f"A title is at most {MAX_TITLE} characters")
        out["title"] = title
    if "description" in values:
        text = str(values["description"] or "").strip()
        if len(text) > MAX_DESCRIPTION:
            raise ValidationError(
                f"A description is at most {MAX_DESCRIPTION} characters"
            )
        out["description"] = text or None
    if "doi" in values:
        out["doi"] = check_doi(values["doi"])
    return out


# -- the content hash ----------------------------------------------------------


STRUCTURE_JSON = "structure.json"
RECORD_HASHES = "records.hashes"


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


# -- per-record hashes ---------------------------------------------------------


def structure_of(schemas: list[Any], collections: list[Any]) -> dict[str, Any]:
    """`structure.json`: the live schemas (`SchemaDTO`, with their live
    fields) and collections (`DatasetDTO`), each with its id, sorted by id.
    What a release's record lines are read back by, and what the structural
    side of a comparison compares."""
    return {
        "schemas": sorted(
            (
                {
                    "id": str(s.id),
                    "name": s.name,
                    "label": s.label,
                    "description": s.description,
                    # None when none is given, as a release made before
                    # kinds and fields had terms reads (the key is absent).
                    "term": getattr(s, "term", None),
                    "parent_id": str(s.parent_id) if s.parent_id else None,
                    "display_template": s.display_template,
                    "unique_keys": [list(k) for k in s.unique_keys],
                    # The charts its lists open with are part of the kind.
                    # None when it has none, as a release made before kinds
                    # had charts reads (the key is absent there).
                    "charts": [dict(c) for c in getattr(s, "charts", None) or []]
                    or None,
                    "fields": sorted(
                        (
                            {
                                "id": str(f.id),
                                "name": f.name,
                                "label": f.label,
                                "description": getattr(f, "description", None),
                                "term": getattr(f, "term", None),
                                "type": f.dtype,
                                "required": f.required,
                                "restrictions": f.restrictions or {},
                                "default_value": f.default_value,
                            }
                            for f in s.fields
                        ),
                        key=lambda f: f["id"],
                    ),
                }
                for s in schemas
                if getattr(s, "deleted_at", None) is None
            ),
            key=lambda s: s["id"],
        ),
        "collections": sorted(
            (
                {
                    "id": str(c.id),
                    "name": c.name,
                    "scope": c.scope,
                    "timezone": c.timezone,
                }
                for c in collections
                if getattr(c, "deleted_at", None) is None
            ),
            key=lambda c: c["id"],
        ),
    }


#: What a schema or field is compared by (`structure_changes`).
_SCHEMA_KEYS = (
    "name",
    "label",
    "description",
    "term",
    "parent_id",
    "display_template",
    "unique_keys",
    "charts",
)
_FIELD_KEYS = (
    "name",
    "label",
    "description",
    "term",
    "type",
    "required",
    "restrictions",
    "default_value",
)


def structure_changes(
    then: dict[str, Any], now: dict[str, Any]
) -> list[dict[str, Any]]:
    """Schemas and fields added, removed or changed between two
    `structure_of`s, by id (a rename is a change, never a remove and an
    add): `{kind, change, name, schema, what}`, `what` naming the attributes
    that differ."""
    out: list[dict[str, Any]] = []
    a = {s["id"]: s for s in then.get("schemas") or []}
    b = {s["id"]: s for s in now.get("schemas") or []}

    def compare(kind: str, x: dict, y: dict, keys: tuple, schema: str | None):
        for i in sorted(set(x) | set(y)):
            was, cur = x.get(i), y.get(i)
            name = (cur or was or {}).get("name")
            if was is None:
                out.append(
                    dict(kind=kind, change="added", name=name, schema=schema, what=[])
                )
            elif cur is None:
                out.append(
                    dict(kind=kind, change="removed", name=name, schema=schema, what=[])
                )
            else:
                what = [k for k in keys if was.get(k) != cur.get(k)]
                if what:
                    out.append(
                        dict(
                            kind=kind,
                            change="changed",
                            name=name,
                            schema=schema,
                            what=what,
                        )
                    )

    compare("schema", a, b, _SCHEMA_KEYS, None)
    for sid in sorted(set(a) & set(b)):  # a schema added or removed is one line
        owner = b[sid].get("name")
        compare(
            "field",
            {f["id"]: f for f in a[sid].get("fields") or []},
            {f["id"]: f for f in b[sid].get("fields") or []},
            _FIELD_KEYS,
            owner,
        )
    return out


def stored_fields(structure: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Per schema id, the fields a record of it stores, `{name: field id}`:
    its own then those above it (the first of a name wins, as a record reads
    them), leaving out fields worked out when read (`computed`)."""
    schemas = {str(s["id"]): s for s in structure.get("schemas") or []}
    out: dict[str, dict[str, str]] = {}
    for sid in schemas:
        names: dict[str, str] = {}
        seen: set[str] = set()
        at: str | None = sid
        while at and at in schemas and at not in seen:
            seen.add(at)
            for f in schemas[at].get("fields") or []:
                if f.get("computed") or f.get("type") in COMPUTED_DTYPES:
                    continue
                names.setdefault(str(f["name"]), str(f["id"]))
            parent = schemas[at].get("parent_id")
            at = str(parent) if parent else None
        out[sid] = names
    return out


def record_hash(
    record_id: Any,
    collection_id: Any,
    schema_id: Any,
    parent_id: Any,
    data: dict[str, Any],
    fields: Any,
) -> str:
    """A record's comparison hash (see the module docstring). `data` is keyed
    by field id, as stored; only the ids in `fields` (the stored fields of its
    kind) count, blank values are left out and derived file keys stripped,
    with a file's media type (judged from its name, which is hashed)."""
    values = {
        fid: _without_media_type(strip_derived(value))
        for fid, value in data.items()
        if fid in fields and value is not None and value != [] and value != ""
    }
    return hashlib.sha256(
        canonical(
            [
                str(record_id),
                str(collection_id) if collection_id else None,
                str(schema_id) if schema_id else None,
                str(parent_id) if parent_id else None,
                values,
            ]
        )
    ).hexdigest()


def _without_media_type(value: Any) -> Any:
    """A value without the media type of the files it holds: worked out from
    the file's name when it was stored, so it adds nothing to the hash, and a
    file stored before files carried one hashes the same."""
    if isinstance(value, dict) and isinstance(value.get("sha256"), str):
        return {k: v for k, v in value.items() if k != "media_type"}
    if isinstance(value, list):
        return [_without_media_type(v) for v in value]
    return value


def read_structure(zf: zipfile.ZipFile) -> dict[str, Any] | None:
    try:
        value = json.loads(zf.read(STRUCTURE_JSON))
    except (KeyError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def line_hashes(
    zf: zipfile.ZipFile, structure: dict[str, Any]
) -> tuple[list[tuple[str, str, str]], set[str], list[str]]:
    """Each record line's `(id, record hash, collection id)`, sorted by id,
    the files the lines cite, and what could not be read. Names in a line
    are turned back into the ids they had (`structure.json`)."""
    fields = stored_fields(structure)
    schema_ids = {str(s["name"]): str(s["id"]) for s in structure["schemas"]}
    collection_ids = {
        str(c["name"]): str(c["id"]) for c in structure.get("collections") or []
    }
    out: list[tuple[str, str, str]] = []
    cited: set[str] = set()
    problems: list[str] = []
    if spec.RECORDS not in zf.namelist():
        return out, cited, problems
    with zf.open(spec.RECORDS) as f:
        for raw in f:
            text = raw.decode("utf-8").strip()
            if not text:
                continue
            try:
                line = json.loads(text)
                data = spec.plain_data(line.get("data") or {})
                sid = schema_ids[str(line["schema"])]
                cid = collection_ids[str(line["collection"])]
                names = fields[sid]
                unknown = set(data) - set(names)
                if unknown - _computed_names(structure, sid):
                    raise KeyError(sorted(unknown)[0])
                by_id = {names[k]: v for k, v in data.items() if k in names}
            except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as e:
                problems.append(f"A line of records.jsonl can't be read ({e})")
                continue
            cited.update(r["sha256"] for r in spec.file_refs(data))
            out.append(
                (
                    str(line["id"]),
                    record_hash(
                        line["id"], cid, sid, line.get("parent"), by_id, set(by_id)
                    ),
                    cid,
                )
            )
    out.sort()
    return out, cited, problems


def _computed_names(structure: dict[str, Any], sid: str) -> set[str]:
    """Names of worked-out fields of a schema and those above it: a line may
    carry their values, which are not stored and so not hashed."""
    schemas = {str(s["id"]): s for s in structure.get("schemas") or []}
    out: set[str] = set()
    seen: set[str] = set()
    at: str | None = sid
    while at and at in schemas and at not in seen:
        seen.add(at)
        out |= {
            str(f["name"])
            for f in schemas[at].get("fields") or []
            if f.get("computed") or f.get("type") in COMPUTED_DTYPES
        }
        parent = schemas[at].get("parent_id")
        at = str(parent) if parent else None
    return out


def hashes_text(hashes: list[tuple[str, str, str]]) -> str:
    """`records.hashes`: one `<id> <hash> <collection id>` line per record."""
    return "".join(f"{i} {h} {c}\n" for i, h, c in sorted(hashes))


def read_hashes(zf: zipfile.ZipFile) -> list[tuple[str, str, str]] | None:
    """`records.hashes`, as written (None when the bundle has none)."""
    try:
        text = zf.read(RECORD_HASHES).decode("utf-8")
    except KeyError:
        return None
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 3:
            out.append((parts[0], parts[1], parts[2]))
    return out


@dataclass
class HashResult:
    """A bundle's content hash, and what was wrong with its contents (a line
    that can't be read, a sidecar that doesn't match the lines)."""

    content_hash: str
    problems: list[str] = field(default_factory=list)
    records: int = 0
    # The files the records cite (by sha256, sorted).
    cited: list[str] = field(default_factory=list)


def hash_bundle(zf: zipfile.ZipFile) -> HashResult:
    """The content hash of an open bundle (see the module docstring),
    recomputed from `records.hashes`, which is checked against the record
    lines (each line hashed again). One pass over the records; no file is
    read."""
    structure = read_structure(zf)
    if structure is None:
        return HashResult("", ["The bundle has no readable structure.json"])
    lines, cited, problems = line_hashes(zf, structure)
    sidecar = read_hashes(zf)
    if sidecar is None:
        problems.append("The bundle has no records.hashes")
        sidecar = lines
    elif sorted(sidecar) != lines:
        known = {i: h for i, h, _ in lines}
        differ = sum(1 for i, h, _ in sidecar if known.get(i) != h)
        differ += len(set(known) - {i for i, _, _ in sidecar})
        problems.append(f"records.hashes does not match the records ({differ} differ)")
    names = zf.namelist()
    members = sorted(
        (n, _sha_of(zf, n))
        for n in names
        if (n.startswith(spec.WORKFLOWS_DIR) and not n.endswith("/"))
        or n in (OMITTED_FILES, RULES_JSON)
    )
    files = sorted(cited)
    h = hashlib.sha256(f"civex-release-content/{HASH_VERSION}\n".encode())
    h.update(canonical(structure))
    h.update(b"\nrecords\n")
    for rid, digest, _ in sorted(sidecar):
        h.update(f"{rid} {digest}\n".encode())
    h.update(b"files\n")
    for sha in files:
        h.update(sha.encode() + b"\n")
    h.update(b"members\n")
    for name, sha in members:
        h.update(canonical([name, sha]) + b"\n")
    return HashResult(HASH_PREFIX + h.hexdigest(), problems, len(sidecar), files)


def _sha_of(zf: zipfile.ZipFile, name: str) -> str:
    h = hashlib.sha256()
    with zf.open(name) as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


# -- citing --------------------------------------------------------------------


@dataclass
class CitationFacts:
    """What a release says about itself is made from: its version, the whole
    citation (the frozen copy with the release's title and description), its
    dates and hash, and for the metadata records (DataCite) what it holds."""

    name: str
    citation: Citation
    year: str
    date: str  # YYYY-MM-DD, when it was made
    content_hash: str
    doi: str | None = None
    published: str | None = None  # YYYY-MM-DD
    withdrawn: str | None = None  # YYYY-MM-DD
    project_id: str | None = None
    counts: dict[str, Any] = field(default_factory=dict)
    bundle_size: int = 0
    # `structure.json` (the kinds and their fields), when known: the data
    # dictionary.
    structure: dict[str, Any] | None = None

    @property
    def title(self) -> str:
        return self.citation.title

    @property
    def description(self) -> str | None:
        return self.citation.description

    @property
    def creators(self) -> list[Party]:
        return self.citation.creators


def _initials(given: str) -> str:
    """`Ada Augusta` -> `A. A.`, `Jean-Paul` -> `J.-P.`"""
    return " ".join(
        "-".join(f"{part[0]}." for part in word.split("-") if part)
        for word in given.split()
    )


def _apa_name(p: Party) -> str:
    if not p.is_person:
        return p.name
    return f"{p.family}, {_initials(p.given)}" if p.given else p.family


def _author_list(people: list[Party]) -> str:
    names = [_apa_name(p) for p in people]
    if not names:
        return "Anonymous"
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + ", & " + names[-1]


def short_hash(content_hash: str) -> str:
    return content_hash.removeprefix(HASH_PREFIX)[:12]


def citation_text(c: CitationFacts) -> str:
    """One paragraph to paste into a reference list."""
    text = (
        f"{_author_list(c.creators)} ({c.year}). {c.title} (Version {c.name}) "
        "[Data set]."
    )
    if c.citation.publisher:
        text += f" {c.citation.publisher}."
    if c.doi:
        text += f" https://doi.org/{c.doi}"
    return text + f" Content hash {c.content_hash}."


def _bib_escape(text: str) -> str:
    return (
        text.replace("\\", "\\textbackslash{}")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("&", "\\&")
        .replace("%", "\\%")
        .replace("$", "\\$")
        .replace("#", "\\#")
        .replace("_", "\\_")
    )


def _bib_name(p: Party) -> str:
    """`Family, Given`; an organisation in braces, so it is not split."""
    if not p.is_person:
        return "{" + _bib_escape(p.name) + "}"
    if not p.given:
        return "{" + _bib_escape(p.family) + "}"
    return f"{_bib_escape(p.family)}, {_bib_escape(p.given)}"


def bibtex_key(c: CitationFacts) -> str:
    first = c.creators[0] if c.creators else None
    word = (first.family if first.is_person else first.name.split()[0]) if first else ""
    who = re.sub(r"[^A-Za-z0-9]", "", word)
    version = re.sub(r"[^A-Za-z0-9]", "", c.name)
    return f"{who or 'data'}{c.year}{version}"


def bibtex(c: CitationFacts) -> str:
    fields = [
        ("title", _bib_escape(c.title)),
        ("author", " and ".join(_bib_name(p) for p in c.creators) or "Anonymous"),
        ("year", c.year),
        ("version", _bib_escape(c.name)),
        ("howpublished", "Data set"),
        ("note", f"Content hash {c.content_hash}"),
    ]
    if c.citation.publisher:
        fields.append(("publisher", _bib_escape(c.citation.publisher)))
    if c.doi:
        fields.append(("doi", _bib_escape(c.doi)))
        fields.append(("url", f"https://doi.org/{c.doi}"))
    lic = c.citation.licence
    if lic:
        fields.append(("license", _bib_escape(lic.spdx_id or lic.label)))
    if c.citation.keywords:
        fields.append(("keywords", _bib_escape(", ".join(c.citation.keywords))))
    body = ",\n".join(f"  {k} = {{{v}}}" for k, v in fields)
    return f"@misc{{{bibtex_key(c)},\n{body}\n}}\n"


def _yaml(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)  # a JSON string is valid YAML


def _cff_person(p: Party) -> list[str]:
    if not p.is_person:
        lines = [f"  - name: {_yaml(p.name)}"]
    else:
        lines = [f"  - family-names: {_yaml(p.family)}"]
        if p.given:
            lines.append(f"    given-names: {_yaml(p.given)}")
        if p.orcid:
            lines.append(f"    orcid: {_yaml('https://orcid.org/' + p.orcid)}")
    if p.is_person and p.affiliations:
        # CFF has one affiliation per person, and none for an organisation.
        affiliation = "; ".join(a.name for a in p.affiliations)
        lines.append(f"    affiliation: {_yaml(affiliation)}")
    return lines


def citation_cff(c: CitationFacts) -> str:
    """CITATION.cff (Citation File Format 1.2.0), written into the bundle."""
    lines = [
        "cff-version: 1.2.0",
        'message: "If you use this data, please cite it as below."',
        "type: dataset",
        f"title: {_yaml(c.title)}",
        f"version: {_yaml(c.name)}",
        f"date-released: {_yaml(c.date)}",
        "authors:",
    ]
    if c.creators:
        for p in c.creators:
            lines += _cff_person(p)
    else:
        lines.append('  - name: "Anonymous"')
    if c.description:
        lines.append(f"abstract: {_yaml(c.description)}")
    lic = c.citation.licence
    if lic and lic.spdx_id:
        lines.append(f"license: {_yaml(lic.spdx_id)}")
    if lic and lic.url:
        lines.append(f"license-url: {_yaml(lic.url)}")
    if c.doi:
        lines.append(f"doi: {_yaml(c.doi)}")
    if c.citation.keywords:
        lines.append("keywords:")
        lines += [f"  - {_yaml(k)}" for k in c.citation.keywords]
    lines += [
        "identifiers:",
        "  - type: other",
        f"    value: {_yaml(c.content_hash)}",
        '    description: "Content hash of the civex release"',
    ]
    return "\n".join(lines) + "\n"


def public_citation(raw: Any) -> dict[str, Any]:
    """A release's frozen citation as it may leave the project: read through
    the model, so only what a citation has is written (`release.json`, a
    deposit's public copy)."""
    return Citation.from_dict(raw if isinstance(raw, dict) else {}).frozen()


# What of `structure.json` may leave the project (every view of a release,
# its Civex copy, a deposit): what describes the data. A kind's or field's
# description and term go with them unless the release leaves descriptions
# out (`descriptions`, one switch for the whole release).
_STRUCTURE_SCHEMA = (
    "id",
    "name",
    "label",
    "description",
    "term",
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
    "description",
    "term",
    "type",
    "required",
    "restrictions",
    "default_value",
)
_STRUCTURE_COLLECTION = ("id", "name", "scope", "timezone")
#: What leaving descriptions out takes away, from kinds, fields and
#: collections alike.
DESCRIBING = ("description", "term")


def _only(raw: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: raw[k] for k in keys if isinstance(raw, dict) and k in raw}


def undescribed(item: Any) -> Any:
    """`item` (a kind, field or collection as a dict) without its description
    and term: what a release that leaves descriptions out gives."""
    if not isinstance(item, dict):
        return item
    out = {k: v for k, v in item.items() if k not in DESCRIBING}
    if isinstance(out.get("fields"), list):
        out["fields"] = [undescribed(f) for f in out["fields"]]
    return out


def public_structure(raw: Any, descriptions: bool = True) -> dict[str, Any]:
    """`structure.json` as it leaves the project: what describes the data,
    with descriptions and terms unless `descriptions` is off."""
    raw = raw if isinstance(raw, dict) else {}
    out = {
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
    if not descriptions:
        out["schemas"] = [undescribed(s) for s in out["schemas"]]
    return out


def data_dictionary(structure: dict[str, Any] | None) -> str:
    """The fields of every kind of record, in plain text: the description a
    metadata record carries as technical information. Empty when there are
    none. Read through `public_structure`: give it the structure as the
    release publishes it (`CitationFacts.structure` is)."""
    lines: list[str] = []
    for schema in public_structure(structure)["schemas"]:
        fields = schema.get("fields") or []
        if not fields:
            continue
        lines.append(f"{schema.get('label') or schema.get('name')}:")
        for f in fields:
            r = f.get("restrictions") or {}
            what = ", ".join(
                x
                for x in (
                    f.get("type"),
                    r.get("unit"),
                    "required" if f.get("required") else None,
                )
                if x
            )
            line = f"- {f.get('name')} ({what})"
            line += f": {f['label']}" if f.get("label") else ""
            if f.get("description"):
                line += f". {str(f['description']).strip()}"
            lines.append(line)
    return "\n".join(lines)


CITATION_FORMATS = ("text", "bibtex", "cff")


def citation(c: CitationFacts, form: str) -> str:
    if form == "text":
        return citation_text(c)
    if form == "bibtex":
        return bibtex(c)
    if form == "cff":
        return citation_cff(c)
    raise ValidationError(f"A citation is one of: {', '.join(CITATION_FORMATS)}")


_QUERY_FIELDS = (
    "collection",
    "schema",
    "within",
    "parent_record_id",
    "filter_tree",
    "where",
    "search",
    "search_fields",
    "created_after",
    "created_before",
)


@dataclass
class ReleaseScope:
    """What a release covers: the whole project (none set), these collections
    (by name), the records a query lists, or exactly these records (by id);
    with the records above them, so it reads in whole, and with `below`
    everything inside them too (a chosen Encounter with its Recordings). A
    release made before `below` existed has none: it covers what it covered."""

    collections: list[str] | None = None
    query: RecordQuery | None = None
    records: list[str] | None = None
    below: bool = False
    # What of those records is published (`release_rules`); saved with the
    # release so the next version can be made the same way.
    rules: ReleaseRules | None = None

    def __post_init__(self) -> None:
        if self.rules is not None and self.rules.empty:
            self.rules = None
        if self.collections is not None and not self.collections:
            self.collections = None
        if self.records is not None and not self.records:
            raise ValidationError("Choose at least one record to release")
        chosen = (self.collections, self.query, self.records)
        if sum(x is not None for x in chosen) > 1:
            raise ValidationError(
                "A release covers some collections, a query's records or some "
                "records: one of them"
            )

    def to_dict(self) -> dict[str, Any]:
        out = self._records_dict()
        if self.rules is not None:
            out["rules"] = self.rules.to_dict()
        return out

    def _records_dict(self) -> dict[str, Any]:
        if self.collections:
            return {"collections": list(self.collections)}
        inside = {"below": True} if self.below else {}
        if self.records:
            return {"records": list(self.records)} | inside
        if self.query is not None:
            return {
                "query": {
                    k: v.isoformat() if isinstance(v, datetime) else v
                    for k in _QUERY_FIELDS
                    if (v := getattr(self.query, k)) not in (None, [], "")
                }
            } | inside
        return {}

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "ReleaseScope":
        raw = raw or {}
        rules = ReleaseRules.from_dict(raw.get("rules"))
        if raw.get("collections"):
            return cls(collections=[str(c) for c in raw["collections"]], rules=rules)
        below = bool(raw.get("below"))
        if raw.get("records"):
            return cls(
                records=[str(r) for r in raw["records"]], below=below, rules=rules
            )
        if isinstance(raw.get("query"), dict):
            # A key civex doesn't know (one since renamed, such as `dataset`)
            # is refused, never dropped: dropping it would widen the scope.
            unknown = sorted(set(raw["query"]) - set(_QUERY_FIELDS))
            if unknown:
                raise ValidationError(
                    "A release scope's query has keys civex doesn't know: "
                    + ", ".join(unknown)
                )
            q = dict(raw["query"])
            for k in ("created_after", "created_before"):
                if isinstance(q.get(k), str):
                    q[k] = datetime.fromisoformat(q[k])
            return cls(query=RecordQuery(**q), below=below, rules=rules)
        return cls(rules=rules)
