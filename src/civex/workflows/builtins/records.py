"""`civex/records`: records of one kind as a table, read from the project as it
is now (`FileAccessService.typed_table`, the table an export writes)."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import chain
from typing import Any

from civex.domain.crosswalk.frictionless import FileResource, Port
from civex.domain.dtos import RecordDTO
from civex.domain.exceptions import ValidationError
from civex.domain.query import RecordQuery
from civex.workflows import ports
from civex.workflows.builtins import Call
from civex.workflows.step_find import note_lookup
from civex.workflows.workflow_context import one_kind

RECORDS, FILES = "records", "files"


def _queries(call: Call) -> list[RecordQuery]:
    """What to read: the records the run is about, or a kind of record (under
    each of the run's, when only inside them)."""
    c, of_run = call.config, call.ctx.records
    if c["schema"] is None:
        for setting in ("collection", "where", "inside_run"):
            if c[setting]:
                raise ValidationError(
                    f"Choose the kind of record to read, or leave out `{setting}`."
                )
        return [RecordQuery(schema=one_kind(of_run), ids=[str(r.id) for r in of_run])]
    if c["inside_run"] and not of_run:
        raise ValidationError(
            "This run is about no record, so there is nothing to look inside."
        )
    return [
        RecordQuery(
            schema=c["schema"],
            collection=c["collection"],
            filter_tree=c["where"],
            within=within,
        )
        for within in ([str(r.id) for r in of_run] if c["inside_run"] else [None])
    ]


def _dtype(dtype: str, rules: dict[str, Any]) -> str:
    """A field's type as a port's: a list, a place and a link are text, and so
    is a date that may be only a year or a month."""
    if dtype == "date" and (rules.get("precision") or "day") != "day":
        return "string"
    return dtype if dtype in ports.DTYPES else "string"


class _Files:
    """The files the rows name, each at a path of its own that ends in its
    name: at the top of the folder, or in its record's when the name is taken."""

    def __init__(self) -> None:
        self.at: dict[str, FileResource] = {}

    def __call__(self, record: RecordDTO, column: str, ref: dict[str, Any]) -> str:
        name = ports.plain_name(str(ref["filename"]))
        for rel in chain(
            (name, f"{record.id}/{name}", f"{record.id}/{column}/{name}"),
            (f"{record.id}/{column}/{n}/{name}" for n in range(2, 1_000_000)),
        ):
            taken = self.at.get(rel)
            if taken is None:
                self.at[rel] = ports.stored_file(f"{FILES}/{rel}", ref)
                return rel
            if taken.sha256 == ref["sha256"]:
                return rel
        raise AssertionError("unreachable")


def step(call: Call) -> dict[str, Port]:
    ctx, wanted = call.ctx, call.config["fields"]
    queries = _queries(call)
    kind = str(queries[0].schema)
    columns = ["id"]
    if ctx.get_schema(kind).parent_id:
        columns.append("parent_record_id")
    if wanted is None:
        wanted = [f.name for f in ctx.schema_fields(kind)]
    columns = list(dict.fromkeys([*columns, *wanted]))
    files, svc = _Files(), ctx._app_ctx.file_access_svc
    tables = [svc.typed_table(q, columns, "geojson", files, "id") for q in queries]
    names, types, _ = tables[0]
    dtypes = {n: _dtype(*types[n]) for n in names}
    seen: set[str] = set()

    def rows() -> Iterator[dict[str, Any]]:
        for _, _, pages in tables:
            for row in chain.from_iterable(pages):
                if row["id"] not in seen:  # inside two of the run's records
                    seen.add(row["id"])
                    yield row

    csv_path = ports.port_path(call.out, RECORDS, "table")
    n = ports.write_table(csv_path, dtypes, rows())
    table = ports.read_port(call.out, RECORDS, "table")
    query = {k: v for k, v in call.config.items() if v}
    note_lookup(ctx, "records", query or {"schema": kind}, n, table.files[0].sha256)
    call.said.append(f"Read {n:,} {kind} record{'' if n == 1 else 's'}")
    return {FILES: ports.files_port(FILES, files.at.values())}
