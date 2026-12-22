"""Frictionless Data Package v2: `datapackage.json` beside a release's tables.

A release's Data Package describes what sits beside it in `data/`: one table
resource per kind of record (`tables/<kind>.csv`, its Table Schema made from
the kind's fields) and one resource per stored file (`files/...`, with its
sha256, size and media type). Paths are relative to `datapackage.json`, as
the standard has them. The package's title, version, licences, contributors
and keywords are the release's frozen citation.

Every term and `civex:` property written here is named in `registry.yaml`
(`frictionless` cells). A civex property the standard has no term for goes in
a `civex:` property of the descriptor it belongs to, which the standard
allows ("a descriptor MAY include any number of properties in addition to
those described", namespaced by convention). `civex:type` names the civex
type where the Table Schema type does not settle it (a long text, a file, a
reference, a formula), so a design reads back as it was.

The design part (`export("design", design)` / `import_("design", files)`)
is the Table Schema side alone: what the adapter contract round-trips. The
release part is written a resource at a time (`write_package`), since a
release may cite a great many files. Export only for data: no package is read
back into records here.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal, TextIO

from civex.domain import citation as c
from civex.domain.release import CitationFacts

VERSION = "2.0"
DATAPACKAGE_JSON = "datapackage.json"
PACKAGE_PROFILE = "https://datapackage.org/profiles/2.0/datapackage.json"
SCHEMA_PROFILE = "https://datapackage.org/profiles/2.0/tableschema.json"
TABLES = "tables/"
FILES = "files/"

#: The columns of a record beside its fields, in a release's tables, and
#: their Table Schema types.
ID = "id"
PARENT = "parent_record_id"
META_COLUMNS: tuple[str, ...] = (ID, PARENT)
TIME_COLUMNS: tuple[str, ...] = ("created_at", "updated_at")
_LAT_LON = ("_lat", "_lon")

#: civex type -> Table Schema type. A date takes the type of the precision
#: it is fixed to (`_date_type`); a formula the type of its result.
TYPES: dict[str, str] = {
    "string": "string",
    "longtext": "string",
    "integer": "integer",
    "float": "number",
    "boolean": "boolean",
    "date": "date",
    "datetime": "datetime",
    "geo": "geojson",
    "file": "string",
    "file_list": "array",
    "reference": "string",
    "reference_list": "array",
    "url": "string",
    "tags": "array",
    "formula": "any",
}
# Types the Table Schema type alone reads back as.
_READS_BACK = {
    "string": "string",
    "integer": "integer",
    "number": "float",
    "boolean": "boolean",
    "date": "date",
    "datetime": "datetime",
    "geojson": "geo",
    "array": "tags",
}

# civex restriction -> the `civex:` property that carries it, where Table
# Schema has no term (`constraints` carry the rest, see `_constraints`).
EXTENSIONS: dict[str, str] = {
    "from_filename": "civex:fromFilename",
    "unit": "civex:unit",
    "unit_code": "civex:unitCode",
    "precision": "civex:precision",
    "timezone": "civex:timezone",
    "geometry_types": "civex:geometryTypes",
    "bbox": "civex:bbox",
    "accept": "civex:accept",
    "max_size": "civex:maxSize",
    "filename_template": "civex:filenameTemplate",
    "upload_to_host": "civex:uploadToHost",
    "expression": "civex:expression",
    "decimals": "civex:decimals",
}

# A date column that takes years or months as well as days.
_PARTIAL_DATE = {
    "year": r"^\d{4}(-\d{2}(-\d{2})?)?$",
    "month": r"^\d{4}-\d{2}(-\d{2})?$",
}


def _date_type(restrictions: dict[str, Any]) -> str:
    # civex's precision is the least precise value allowed: only `day` fixes
    # a column to one type.
    return "date" if restrictions.get("precision") == "day" else "string"


def _type_of(dtype: str, restrictions: dict[str, Any]) -> str:
    if dtype == "date":
        return _date_type(restrictions)
    if dtype == "formula":
        result = restrictions.get("result")
        if not result:
            return "any"
        return _type_of(str(result), {"precision": "day"})
    return TYPES.get(dtype, "any")


def _constraints(
    f: dict[str, Any], kind: str, restrictions: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(constraints, civex: properties) for a field's rules."""
    out: dict[str, Any] = {}
    ext: dict[str, Any] = {}
    if f.get("required"):
        out["required"] = True
    for key, value in restrictions.items():
        if value is None:
            continue
        if key == "choices":
            out["enum"] = list(value)
        elif key == "max_length":
            out["maxLength"] = value
        elif key in ("min", "max"):
            # A bound applies to a number or a day; a partial date compares
            # whole periods, which the standard can't say.
            if kind in ("integer", "number", "date", "datetime"):
                out["minimum" if key == "min" else "maximum"] = value
            else:
                ext[f"civex:{key}"] = value
        elif key in ("schema", "result"):
            continue  # foreignKeys / the column's type
        elif key in EXTENSIONS:
            ext[EXTENSIONS[key]] = value
        else:
            ext[f"civex:{key}"] = value
    if kind == "string" and f.get("type") == "date":
        precision = restrictions.get("precision") or "year"
        out["pattern"] = _PARTIAL_DATE.get(precision, _PARTIAL_DATE["year"])
    return out, ext


def field_descriptor(f: dict[str, Any]) -> dict[str, Any]:
    """One civex field as a Table Schema field descriptor."""
    dtype = str(f.get("type") or "string")
    restrictions = dict(f.get("restrictions") or {})
    kind = _type_of(dtype, restrictions)
    out: dict[str, Any] = {"name": f["name"], "type": kind}
    if f.get("label"):
        out["title"] = f["label"]
    if f.get("description"):
        out["description"] = f["description"]
    if dtype == "url":
        out["format"] = "uri"
    constraints, ext = _constraints(f, kind, restrictions)
    if constraints:
        out["constraints"] = out.get("constraints", {}) | constraints
    if _READS_BACK.get(kind) != dtype or dtype == "formula":
        out["civex:type"] = dtype
    if dtype == "formula":
        out["civex:computed"] = True
    if dtype == "reference_list" and restrictions.get("schema"):
        ext["civex:targetSchema"] = restrictions["schema"]
    if dtype in ("file", "file_list"):
        ext["civex:file"] = True
    if f.get("default_value") is not None:
        ext["civex:default"] = f["default_value"]
    if f.get("term"):
        ext["civex:term"] = f["term"]
    if f.get("id"):
        ext["civex:id"] = f["id"]
    return out | ext


def _field_back(d: dict[str, Any]) -> dict[str, Any]:
    kind = str(d.get("type") or "string")
    dtype = str(d.get("civex:type") or _READS_BACK.get(kind, "string"))
    if dtype == "string" and d.get("civex:precision") is not None:
        dtype = "date"
    if dtype == "string" and d.get("format") == "uri":
        dtype = "url"
    constraints = dict(d.get("constraints") or {})
    restrictions: dict[str, Any] = {}
    if "enum" in constraints:
        restrictions["choices"] = constraints["enum"]
    if "maxLength" in constraints:
        restrictions["max_length"] = constraints["maxLength"]
    if "minimum" in constraints:
        restrictions["min"] = constraints["minimum"]
    if "maximum" in constraints:
        restrictions["max"] = constraints["maximum"]
    for key, prop in EXTENSIONS.items():
        if prop in d:
            restrictions[key] = d[prop]
    for key in ("min", "max"):
        if f"civex:{key}" in d:
            restrictions[key] = d[f"civex:{key}"]
    if dtype == "reference_list" and "civex:targetSchema" in d:
        restrictions["schema"] = d["civex:targetSchema"]
    if dtype == "formula" and kind != "any":
        restrictions["result"] = (
            "date" if kind == "date" else _READS_BACK.get(kind, "string")
        )
    if dtype == "date" and kind == "date" and "precision" not in restrictions:
        restrictions["precision"] = "day"
    return {
        "id": d.get("civex:id"),
        "name": d["name"],
        "label": d.get("title"),
        "description": d.get("description"),
        "term": d.get("civex:term"),
        "type": dtype,
        "required": bool(constraints.get("required")),
        "restrictions": restrictions,
        "default_value": d.get("civex:default"),
    }


def resource_name(schema_name: str) -> str:
    """A kind's table resource name: lower case letters, digits, `.`, `-`
    and `_`, as the standard asks names to be."""
    return re.sub(r"[^a-z0-9._-]", "_", schema_name.lower()) or "table"


def table_schema(
    schema: dict[str, Any],
    by_name: dict[str, dict[str, Any]],
    columns: list[str] | None = None,
    in_package: frozenset[str] | None = None,
    outside: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """A kind's Table Schema. `columns` is the table's header as written
    (fields in that order, with the record's own columns and a point's
    latitude and longitude); None: its fields alone (a design). A foreign key
    is written only to a kind in the package (`in_package`, default all),
    and never for a column in `outside` (some of its values name records the
    release doesn't hold: the column says so with `civex:outsideRelease`)."""
    fields = [f for f in schema.get("fields") or [] if isinstance(f, dict)]
    by_field = {f["name"]: f for f in fields}
    # A column inherited from a kind above (a table's rows carry them) is
    # described as that kind describes it; a kind's own field shadows it.
    inherited: dict[str, str] = {}
    above, seen = schema.get("parent"), {schema.get("name")}
    while above and above in by_name and above not in seen:
        seen.add(above)
        for f in by_name[above].get("fields") or []:
            if isinstance(f, dict) and f["name"] not in by_field:
                by_field[f["name"]] = f
                inherited[f["name"]] = above
        above = by_name[above].get("parent")
    in_package = in_package if in_package is not None else frozenset(by_name)
    out_fields: list[dict[str, Any]] = []
    for col in columns if columns is not None else [f["name"] for f in fields]:
        if col in by_field:
            d = field_descriptor(by_field[col])
            if columns is not None and d.get("civex:file"):
                # A file's path is under the files folder beside the package.
                d["civex:file"] = FILES
            if col in inherited:
                # The kind above's field: not one of this kind's own, and
                # blank where the record above holds the value.
                d = {k: v for k, v in d.items() if k != "civex:id"}
                d["civex:inheritedFrom"] = inherited[col]
                rules = dict(d.get("constraints") or {})
                rules.pop("required", None)
                d.pop("constraints", None)
                if rules:
                    d["constraints"] = rules
            out_fields.append(d)
        elif col == ID:
            out_fields.append(
                {
                    "name": ID,
                    "type": "string",
                    "format": "uuid",
                    "constraints": {"required": True, "unique": True},
                }
            )
        elif col == PARENT:
            out_fields.append({"name": PARENT, "type": "string", "format": "uuid"})
        elif col in TIME_COLUMNS:
            out_fields.append({"name": col, "type": "datetime"})
        elif col[:-4] in by_field and col[-4:] in _LAT_LON:
            word = "latitude" if col.endswith("_lat") else "longitude"
            out_fields.append(
                {
                    "name": col,
                    "type": "number",
                    "description": f"The {word} of {col[:-4]}, when it is a point",
                    "civex:pointOf": col[:-4],
                }
            )
        else:
            out_fields.append({"name": col, "type": "any"})
    out: dict[str, Any] = {"$schema": SCHEMA_PROFILE, "fields": out_fields}
    names = [d["name"] for d in out_fields]
    if columns is not None and ID in names:
        out["primaryKey"] = [ID]
    for d in out_fields:
        if d["name"] in outside:
            d["civex:outsideRelease"] = True
    keys: list[dict[str, Any]] = []
    parent = schema.get("parent")
    if (
        parent
        and parent in in_package
        and PARENT not in outside
        and (columns is None or PARENT in names)
    ):
        keys.append(
            {
                "fields": [PARENT],
                "reference": {"resource": resource_name(parent), "fields": [ID]},
            }
        )
    for f in fields:
        target = (f.get("restrictions") or {}).get("schema")
        if (
            f.get("type") == "reference"
            and target
            and target in in_package
            and f["name"] not in outside
        ):
            if columns is None or f["name"] in names:
                keys.append(
                    {
                        "fields": [f["name"]],
                        "reference": {
                            "resource": resource_name(target),
                            "fields": [ID],
                        },
                    }
                )
    if keys:
        out["foreignKeys"] = keys
    unique = [_key_names(k, fields) for k in schema.get("unique_keys") or []]
    unique = [k for k in unique if k]
    if unique:
        scoped = PARENT if parent and (columns is None or PARENT in names) else None
        out["uniqueKeys"] = [[scoped, *k] if scoped else k for k in unique]
    return out


def columns_of(schema: dict[str, Any]) -> list[str]:
    """A kind's columns in a table: its id, its parent's (when it has a
    parent), its fields."""
    fields = [f["name"] for f in schema.get("fields") or [] if isinstance(f, dict)]
    return [ID, *([PARENT] if schema.get("parent") else []), *fields]


def _key_names(key: list[str], fields: list[dict[str, Any]]) -> list[str]:
    by_id = {str(f.get("id")): f["name"] for f in fields if f.get("id")}
    return [by_id.get(str(k), str(k)) for k in key]


def _resource(
    schema: dict[str, Any], by_name: dict[str, dict[str, Any]], **table: Any
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": resource_name(schema["name"]),
        "type": "table",
        "path": table.get("path") or f"{TABLES}{schema['name']}.csv",
        "format": "csv",
        "mediatype": "text/csv",
        "encoding": "utf-8",
    }
    if table.get("bytes") is not None:
        out["bytes"] = table["bytes"]
    if table.get("sha256"):
        out["hash"] = f"sha256:{table['sha256']}"
    if schema.get("label"):
        out["title"] = schema["label"]
    if schema.get("description"):
        out["description"] = schema["description"]
    out["schema"] = table_schema(
        schema,
        by_name,
        table.get("columns"),
        table.get("in_package"),
        table.get("outside") or frozenset(),
    )
    for key, prop in (
        ("id", "civex:id"),
        ("name", "civex:name"),
        ("term", "civex:term"),
        ("display_template", "civex:displayTemplate"),
        ("parent", "civex:parent"),
    ):
        if schema.get(key):
            out[prop] = schema[key]
    return out


def _collections(design: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {k: v for k, v in col.items() if v is not None}
        for col in design.get("collections") or []
        if isinstance(col, dict)
    ]


def design_of(structure: dict[str, Any]) -> dict[str, Any]:
    """A release's `structure.json` (the public part of it) as a design
    document: a schema's parent by name, a unique key by field names."""
    schemas = [s for s in structure.get("schemas") or [] if isinstance(s, dict)]
    names = {str(s.get("id")): s.get("name") for s in schemas}
    out = []
    for s in schemas:
        item = {k: v for k, v in s.items() if k != "parent_id"}
        if s.get("parent_id"):
            item["parent"] = names.get(str(s["parent_id"]))
        fields = [f for f in s.get("fields") or [] if isinstance(f, dict)]
        item["fields"] = [
            {k: (v if k != "dtype" else v) for k, v in f.items()} for f in fields
        ]
        item["unique_keys"] = [
            _key_names(k, fields) for k in s.get("unique_keys") or []
        ]
        out.append(item)
    return {"schemas": out, "collections": structure.get("collections") or []}


# -- the citation --------------------------------------------------------------


def _contributor(p: c.Party, role: str) -> dict[str, Any]:
    out: dict[str, Any] = {"title": p.display}
    if p.is_person:
        if p.given:
            out["givenName"] = p.given
        if p.family:
            out["familyName"] = p.family
    if p.orcid:
        out["path"] = c.ORCID_URL + p.orcid
    if p.affiliations:
        out["organization"] = p.affiliations[0].name
    out["roles"] = [role]
    return out


def _licenses(licence: c.Licence | None) -> list[dict[str, Any]]:
    if licence is None:
        return []
    out: dict[str, Any] = {}
    if licence.spdx_id:
        out["name"] = licence.spdx_id
    if licence.url:
        out["path"] = licence.url
    if licence.name:
        out["title"] = licence.name
    if "name" not in out and "path" not in out:
        return []  # the standard needs a name or a path
    return [out]


def package_head(facts: CitationFacts, design: dict[str, Any]) -> dict[str, Any]:
    """The package's own properties, from the release's frozen citation."""
    cited = facts.citation
    out: dict[str, Any] = {
        "$schema": PACKAGE_PROFILE,
        "name": resource_name(f"release-{facts.name}"),
    }
    if facts.doi:
        out["id"] = f"https://doi.org/{facts.doi}"
    elif facts.project_id:
        out["id"] = f"urn:uuid:{facts.project_id}"
    if cited.title:
        out["title"] = cited.title
    if cited.description:
        out["description"] = cited.description
    out["version"] = facts.name
    out["created"] = f"{facts.date}T00:00:00Z"
    licenses = _licenses(cited.licence)
    if licenses:
        out["licenses"] = licenses
    contributors = [_contributor(p, "creator") for p in cited.creators]
    contributors += [_contributor(p, p.role or "other") for p in cited.contributors]
    if cited.publisher:
        contributors.append({"title": cited.publisher, "roles": ["publisher"]})
    if contributors:
        out["contributors"] = contributors
    if cited.keywords:
        out["keywords"] = list(cited.keywords)
    out["civex:contentHash"] = facts.content_hash
    if facts.counts:
        out["civex:counts"] = facts.counts
    collections = _collections(design)
    if collections:
        out["civex:collections"] = collections
    return out


# -- writing a package ---------------------------------------------------------


@dataclass(frozen=True)
class Table:
    """A kind's table as written: its file beside `datapackage.json`, its
    header, size and sha256."""

    schema: str
    path: str
    columns: list[str]
    bytes: int
    sha256: str
    #: Columns some of whose values name records the release doesn't hold
    #: (no foreign key is written for them).
    outside: frozenset[str] = frozenset()


@dataclass(frozen=True)
class FileResource:
    """A stored file in the release, at its path beside `datapackage.json`."""

    path: str
    sha256: str
    size: int
    media_type: str = ""


@dataclass(frozen=True)
class ReleasePackage:
    facts: CitationFacts
    #: The release's design (`design_of` its public structure).
    design: dict[str, Any]
    tables: list[Table]
    files: Iterable[FileResource] = ()


def write_package(doc: ReleasePackage, out: TextIO) -> None:
    """Write `datapackage.json` for a release to `out`, one resource at a
    time (its files are read as they are written, never held)."""
    by_name = {s["name"]: s for s in doc.design.get("schemas") or []}
    in_package = frozenset(t.schema for t in doc.tables)
    head = package_head(doc.facts, doc.design)
    text = json.dumps(head, indent=1, ensure_ascii=False)
    out.write(text[:-2] + ',\n "resources": [')
    first = True

    def put(resource: dict[str, Any]) -> None:
        nonlocal first
        out.write(
            ("\n  " if first else ",\n  ") + json.dumps(resource, ensure_ascii=False)
        )
        first = False

    for t in doc.tables:
        if t.schema in by_name:
            put(
                _resource(
                    by_name[t.schema],
                    by_name,
                    path=t.path,
                    columns=t.columns,
                    bytes=t.bytes,
                    sha256=t.sha256,
                    in_package=in_package,
                    outside=t.outside,
                )
            )
    for n, f in enumerate(doc.files, start=1):
        item: dict[str, Any] = {
            "name": f"file-{n}",
            "path": f.path,
            "bytes": f.size,
            "hash": f"sha256:{f.sha256}",
        }
        if f.media_type:
            item["mediatype"] = f.media_type
        put(item)
    out.write("\n ]\n}\n")


# -- a workflow step's ports -----------------------------------------------------


@dataclass(frozen=True)
class Port:
    """A Table, Files or Value a workflow step gets or gives, as it lies
    beside `datapackage.json` (`civex.workflows.ports` has the paths)."""

    name: str
    kind: str  # table | files | value
    #: The port's own hash (a table's csv and types together; a folder's
    #: listing), not any one file's.
    sha256: str
    #: What it is made of: a table's csv, a value's txt, a folder's files.
    files: tuple[FileResource, ...]
    #: A table's columns and their civex dtypes, from `<name>.types.csv`.
    types: tuple[tuple[str, str], ...] = ()
    #: That `.types.csv` itself (no resource of its own: it is the schema).
    types_file: FileResource | None = None

    @property
    def all_files(self) -> tuple[FileResource, ...]:
        """Every file the port is on disk."""
        return self.files + ((self.types_file,) if self.types_file else ())


def _port_field(name: str, dtype: str) -> dict[str, Any]:
    # A port's date is a whole day: only that precision is the Table Schema
    # `date` type (`_date_type`).
    restrictions = {"precision": "day"} if dtype == "date" else {}
    return field_descriptor({"name": name, "type": dtype, "restrictions": restrictions})


def port_package(ports: Iterable[Port]) -> dict[str, Any]:
    """`datapackage.json` for a step's ports. Generated from what is on disk
    (a table's `.types.csv` is the source of its Table Schema), never written
    by hand. Every port is listed in `civex:ports` with its kind and hash; a
    resource names the port it belongs to in `civex:port` (a folder is one
    resource per file, and an empty folder has none)."""
    listed: list[dict[str, Any]] = []
    resources: list[dict[str, Any]] = []
    for p in ports:
        listed.append({"name": p.name, "kind": p.kind, "hash": f"sha256:{p.sha256}"})
        for n, f in enumerate(p.files, start=1):
            item: dict[str, Any] = {
                "name": resource_name(p.name if p.kind != "files" else f"{p.name}-{n}"),
                "path": f.path,
                "bytes": f.size,
                "hash": f"sha256:{f.sha256}",
                "civex:port": p.name,
            }
            if p.kind == "table":
                item |= {
                    "type": "table",
                    "format": "csv",
                    "mediatype": "text/csv",
                    "encoding": "utf-8",
                    "schema": {
                        "$schema": SCHEMA_PROFILE,
                        "fields": [_port_field(c, d) for c, d in p.types],
                        "missingValues": [""],
                    },
                }
            elif p.kind == "value":
                item |= {"mediatype": "text/plain", "encoding": "utf-8"}
            elif f.media_type:
                item["mediatype"] = f.media_type
            resources.append(item)
    return {"$schema": PACKAGE_PROFILE, "resources": resources, "civex:ports": listed}


class FrictionlessAdapter:
    standard = "frictionless"
    name = "Frictionless Data Package"
    version = VERSION
    exports: frozenset[Literal["design", "data", "release"]] = frozenset(
        {"design", "release"}
    )
    imports: frozenset[Literal["design", "data", "release"]] = frozenset({"design"})

    def export(self, part: Any, document: Any) -> dict[str, bytes]:
        if part == "design":
            design = document
            by_name = {s["name"]: s for s in design.get("schemas") or []}
            package: dict[str, Any] = {
                "$schema": PACKAGE_PROFILE,
                "name": "design",
                "resources": [
                    _resource(s, by_name, columns=columns_of(s))
                    for s in by_name.values()
                ],
            }
            collections = _collections(design)
            if collections:
                package["civex:collections"] = collections
            text = json.dumps(package, indent=1, ensure_ascii=False)
            return {DATAPACKAGE_JSON: text.encode("utf-8")}
        if part == "release" and isinstance(document, ReleasePackage):
            buf = io.StringIO()
            write_package(document, buf)
            return {DATAPACKAGE_JSON: buf.getvalue().encode("utf-8")}
        raise ValueError("A Data Package is written of a design or a release")

    def import_(self, part: Any, files: dict[str, bytes]) -> Any:
        """The design a package describes: a kind per table resource."""
        if part != "design":
            raise ValueError("civex reads only the design of a Data Package")
        package = json.loads(files[DATAPACKAGE_JSON])
        kinds = {
            r["name"]: r.get("civex:name") or r["name"]
            for r in package.get("resources") or []
            if r.get("type") == "table"
        }
        schemas = []
        for r in package.get("resources") or []:
            if r.get("type") != "table":
                continue
            ts = r.get("schema") or {}
            fields = [
                _field_back(d)
                for d in ts.get("fields") or []
                if d.get("name") not in (ID, PARENT, *TIME_COLUMNS)
                # A column that is not one of the kind's own fields.
                and not ({"civex:inheritedFrom", "civex:pointOf"} & set(d))
            ]
            for fk in ts.get("foreignKeys") or []:
                target = kinds.get((fk.get("reference") or {}).get("resource"))
                for f in fields:
                    if fk.get("fields") == [f["name"]] and f["type"] == "reference":
                        f["restrictions"]["schema"] = target
            unique = [[n for n in k if n != PARENT] for k in ts.get("uniqueKeys") or []]
            schemas.append(
                {
                    "id": r.get("civex:id"),
                    "name": r.get("civex:name") or r["name"],
                    "label": r.get("title"),
                    "description": r.get("description"),
                    "term": r.get("civex:term"),
                    "parent": r.get("civex:parent"),
                    "display_template": r.get("civex:displayTemplate"),
                    "unique_keys": unique,
                    "charts": [],
                    "fields": fields,
                }
            )
        return {
            "schemas": schemas,
            "collections": list(package.get("civex:collections") or []),
        }

    def validate(self, files: dict[str, bytes]) -> list[str]:
        """What the standard's own rules say of `datapackage.json`: read
        with the `frictionless` library when it is installed (its
        descriptor checks), else the essentials checked here."""
        try:
            descriptor = json.loads(files[DATAPACKAGE_JSON])
        except (KeyError, ValueError) as e:
            return [f"no readable {DATAPACKAGE_JSON}: {e}"]
        try:
            import frictionless  # noqa: PLC0415 - a test-time validator
        except ImportError:
            return _essentials(descriptor)
        report = frictionless.Package.validate_descriptor(descriptor)
        return [f"{t}: {n}" for t, n in report.flatten(["type", "note"])]


def _essentials(descriptor: dict[str, Any]) -> list[str]:
    out = []
    resources = descriptor.get("resources")
    if not isinstance(resources, list) or not resources:
        out.append("a package has at least one resource")
        resources = []
    for r in resources:
        if not r.get("name"):
            out.append("a resource has no name")
        if ("path" in r) == ("data" in r):
            out.append(f"resource {r.get('name')!r} needs exactly one of path or data")
    return out


FRICTIONLESS = FrictionlessAdapter()
