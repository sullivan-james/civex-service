"""A project's design as a document, the changes that would bring it to
another version of a design, and making them (see `civex.domain.design`).

`current()` is this project's design with the ids of its schemas, fields and
collections. `changes(base, wanted)` lists what turns `base` into `wanted`,
with, for each harmful change, how many of this project's records it could
affect. `apply(base, wanted, keys)` makes the chosen changes here, each on its
own (one that fails is reported and the rest still go in), through the same
services a person's edit goes through, so their permissions and rules hold.

`base` is the design this project is at, in the other project's terms: a
project copied from another remembers the design it was copied at, and the
changes are what the other made since. It is found here by name (a project
that follows another's design does not change it itself). Without one, `base`
is this project's own design.

Nothing held is ever deleted: a field removed or replaced by one of another
type is hidden (restorable, its values kept), and a schema or collection is
removed only when it holds no records.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from civex.domain import bundle as spec
from civex.domain import design as d
from civex.domain.design import Design, DesignChange
from civex.domain.exceptions import CivexError, NotFoundError, ValidationError
from civex.domain.field_descriptors import COMPUTED_DTYPES
from civex.domain.query import RecordQuery
from civex.services.dataset_service import DatasetService
from civex.services.record_service import RecordService, _check_restrictions
from civex.services.schema_service import SchemaService


@dataclass
class ApplyResult:
    applied: list[str] = field(default_factory=list)
    # key -> why it could not be made
    failed: dict[str, str] = field(default_factory=dict)
    # The design `base` is at now (`civex.domain.design.advance`).
    base: Design = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"applied": self.applied, "failed": self.failed, "base": self.base}


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


class DesignService:
    def __init__(
        self,
        schema_svc: SchemaService,
        dataset_svc: DatasetService,
        record_svc: RecordService,
        add_design: Callable[[list[dict[str, Any]], list[dict[str, Any]]], Any],
        commit: Callable[[], None],
        rollback: Callable[[], None],
    ) -> None:
        self._schemas = schema_svc
        self._datasets = dataset_svc
        self._records = record_svc
        # `BundleService.add_design`: schemas, fields and collections made the
        # way reading a bundle makes them (formulas last, rules that name
        # other fields once those exist).
        self._add_design = add_design
        self._commit = commit
        self._rollback = rollback

    # -- the design ---------------------------------------------------------

    def current(self) -> Design:
        """This project's design, with ids."""
        schemas = self._schemas.list_all()
        names = {s.id: s.name for s in schemas}
        return {
            "schemas": [
                {
                    "id": str(s.id),
                    "name": s.name,
                    "label": s.label,
                    "description": s.description,
                    "parent": names.get(s.parent_id) if s.parent_id else None,
                    "display_template": s.display_template,
                    "unique_keys": s.unique_key_names,
                    "charts": s.charts,
                    "fields": [
                        {
                            "id": str(f.id),
                            "name": f.name,
                            "label": f.label,
                            "type": f.dtype,
                            "required": f.required,
                            "restrictions": f.restrictions,
                            "default_value": f.default_value,
                        }
                        for f in s.fields
                    ],
                }
                for s in schemas
            ],
            "collections": [
                {
                    "id": str(c.id),
                    "name": c.name,
                    "description": c.description,
                    "scope": c.scope,
                    "timezone": c.timezone,
                }
                for c in self._datasets.list_all(with_count=False)
            ],
        }

    # -- what would change --------------------------------------------------

    def changes(self, base: Design | None, wanted: Design) -> list[DesignChange]:
        """What turns `base` (default: this project's design) into `wanted`,
        each harmful change with the number of records here it could affect.
        A schema or collection that still holds records can't be removed."""
        found = d.compare(base if base is not None else self.current(), wanted)
        self._count(found)
        return found

    def _count(self, found: list[DesignChange]) -> None:
        by_schema: dict[str, list[DesignChange]] = {}
        for c in found:
            if c.safe:
                continue
            if c.target == "collection":
                c.records = self._collection_records(c.collection)
                if c.kind == "remove" and c.records:
                    self._keep(c, "collection")
            elif c.target == "schema" and c.kind == "remove":
                c.records = self._schema_records(c.schema)
                if c.records:
                    self._keep(c, "schema")
            elif c.target == "schema" and c.attr == "parent":
                c.records = self._schema_records(c.schema)
            else:
                assert c.schema is not None
                by_schema.setdefault(c.schema, []).append(c)
        for name, changes in by_schema.items():
            self._count_values(name, changes)

    @staticmethod
    def _keep(c: DesignChange, what: str) -> None:
        c.applicable = False
        c.reason += (
            f": the {what} is kept here while it holds records "
            f"({c.records} now), so nothing is deleted"
        )

    def _collection_records(self, name: str | None) -> int:
        try:
            return int(self._datasets.get(name or "").record_count or 0)
        except NotFoundError:
            return 0

    def _schema_records(self, name: str | None) -> int:
        try:
            schema = self._schemas.get(name or "")
        except NotFoundError:
            return 0
        ids = [schema.id, *(s.id for s, _ in self._schemas.descendants(schema))]
        return int(self._records.records_repo.count_by_schema_ids(ids))

    def _count_values(self, schema_name: str, changes: list[DesignChange]) -> None:
        """One pass over the records of `schema_name` (and the schemas below
        it, which hold its fields) for every value-level change to it."""
        try:
            schema = self._schemas.get(schema_name)
        except NotFoundError:
            for c in changes:
                c.records = 0
            return
        for c in changes:
            c.records = 0
        keys = [c for c in changes if c.attr == "unique_keys"]
        for c in keys:
            c.records = self._duplicates(schema.id, c)
        tests: list[tuple[DesignChange, Callable[[dict[str, Any]], bool]]] = []
        for c in changes:
            if c.attr != "unique_keys" and (test := self._test(schema, c)) is not None:
                tests.append((c, test))
        if not tests:
            return
        # A schema below holds these fields too, unless it has its own of the
        # same name (which shadows the inherited one).
        below: list[tuple[str, set[str]]] = [(schema.name, set())] + [
            (s.name, {f.name for f in s.fields})
            for s, _ in self._schemas.descendants(schema)
        ]
        for name, own in below:
            mine = [(c, t) for c, t in tests if c.field not in own]
            if not mine:
                continue
            for page in self._records.stream_records(RecordQuery(schema=name)):
                for record in page:
                    for c, test in mine:
                        if test(record.data):
                            c.records = (c.records or 0) + 1

    def _test(
        self, schema: Any, c: DesignChange
    ) -> Callable[[dict[str, Any]], bool] | None:
        """Whether one record's values are affected by `c` (None: none can be)."""
        name = c.field or ""
        if c.kind == "add":  # a new required field: every record lacks it
            return lambda data: True
        own = next((f for f in schema.fields if f.name == name), None)
        if own is not None and own.dtype in COMPUTED_DTYPES:
            return None  # worked out when read: nothing held
        if c.kind == "remove" or c.attr == "type":
            return lambda data: not _empty(data.get(name))
        if c.attr == "required":
            return lambda data: _empty(data.get(name))
        if c.attr == "restrictions" and own is not None:
            dtype, rules = own.dtype, dict(c.after or {})

            def breaks(data: dict[str, Any]) -> bool:
                try:
                    _check_restrictions(data.get(name), dtype, rules, name)
                except CivexError:
                    return True
                return False

            return breaks
        return None

    def _duplicates(self, schema_id: uuid.UUID, c: DesignChange) -> int:
        try:
            schema = self._schemas.get(c.schema or "")
        except NotFoundError:
            return 0
        ids = {f.name: str(f.id) for f in schema.fields}
        before = {tuple(k) for k in c.before or []}
        total = 0
        for key in c.after or []:
            if tuple(key) in before or not all(n in ids for n in key):
                continue
            groups = self._records.records_repo.key_duplicates(
                schema_id, [ids[n] for n in key]
            )
            total += sum(len(g) for g in groups)
        return total

    # -- making them ----------------------------------------------------------

    def apply(
        self, base: Design | None, wanted: Design, keys: Iterable[str]
    ) -> ApplyResult:
        """Make the changes named by `keys` (from `changes(base, wanted)`).
        Renames go first (everything after finds things by their new
        names), then what is added, then what changes, then what is removed.
        Each is made and kept on its own; one refused is reported with its
        reason. A key no longer among the changes (made already, or gone from
        `wanted`) is skipped."""
        base = base if base is not None else self.current()
        chosen = set(keys)
        # Not counted (a pass over the records): a removal checks for itself
        # that nothing is held.
        found = [c for c in d.compare(base, wanted) if c.key in chosen]
        result = ApplyResult()
        for c in found:
            if not c.applicable:
                result.failed[c.key] = c.reason
        todo = [c for c in found if c.applicable]
        schema_names: dict[str, str] = {}
        field_names: dict[tuple[str, str], str] = {}
        collection_names: dict[str, str] = {}

        def sname(name: str | None) -> str:
            return schema_names.get(name or "", name or "")

        def fname(schema: str | None, name: str | None) -> str:
            return field_names.get((schema or "", name or ""), name or "")

        def cname(name: str | None) -> str:
            return collection_names.get(name or "", name or "")

        def run(
            c: DesignChange, make: Callable[..., Any], *args: Any, **kw: Any
        ) -> bool:
            try:
                make(*args, **kw)
                self._commit()
            except CivexError as e:
                self._rollback()
                result.failed[c.key] = str(e)
                return False
            result.applied.append(c.key)
            return True

        def of(kind: str, target: str | None = None) -> list[DesignChange]:
            return [c for c in todo if c.kind == kind and target in (None, c.target)]

        # Renames: schemas and collections, then fields (found by their
        # schema's new name).
        for c in of("rename", "schema"):
            if run(c, self._schemas.update, c.schema or "", new_name=c.after):
                schema_names[c.schema or ""] = c.after
        for c in of("rename", "collection"):
            if run(c, self._datasets.update, c.collection or "", new_name=c.after):
                collection_names[c.collection or ""] = c.after
        for c in of("rename", "field"):
            if run(
                c,
                self._schemas.update_field,
                sname(c.schema),
                c.field or "",
                new_name=c.after,
            ):
                field_names[(c.schema or "", c.field or "")] = c.after
        # Added: schemas (parents first), collections, then fields.
        added = {id(c.after): c for c in of("add", "schema")}
        for entry in spec.sort_schemas([c.after for c in added.values()]):
            run(added[id(entry)], self._add_design, [entry], [])
        for c in of("add", "collection"):
            run(c, self._add_design, [], [c.after])
        for c in of("add", "field"):
            run(
                c,
                self._add_design,
                [{"name": sname(c.schema), "fields": [c.after]}],
                [],
            )
        for c in of("change"):
            run(c, self._change, c, wanted, sname, fname, cname)
        for c in of("remove", "field"):
            run(
                c, self._schemas.delete_field, sname(c.schema), fname(c.schema, c.field)
            )
        for c in of("remove", "schema"):
            run(c, self._remove_empty_schema, sname(c.schema))
        for c in of("remove", "collection"):
            run(c, self._remove_empty_collection, cname(c.collection))
        result.base = d.advance(base, wanted, result.applied)
        return result

    def _change(
        self,
        c: DesignChange,
        wanted: Design,
        sname: Callable[[str | None], str],
        fname: Callable[[str | None, str | None], str],
        cname: Callable[[str | None], str],
    ) -> None:
        attr = c.attr or ""
        if c.target == "collection":
            if attr == "description":
                self._datasets.update(cname(c.collection), description=c.after or "")
            elif attr == "timezone":
                self._datasets.update(cname(c.collection), timezone=c.after or "")
            elif attr == "scope":
                self._datasets.update(cname(c.collection), scope=c.after)
            return
        schema = sname(c.schema)
        if c.target == "schema":
            if attr == "label":
                self._schemas.update(schema, label=c.after)
            elif attr == "description":
                self._schemas.update(schema, description=c.after or "")
            elif attr == "display_template":
                self._schemas.update(schema, display_template=c.after)
            elif attr == "charts":
                self._schemas.set_charts(schema, list(c.after or []))
            elif attr == "unique_keys":
                self._schemas.set_unique_keys(schema, [list(k) for k in c.after or []])
            return
        name = fname(c.schema, c.field)
        if attr == "type":
            # Hidden, not deleted: the old field (and its values) can be
            # restored once the new one is renamed or removed.
            whole = self._wanted_field(wanted, c)
            self._schemas.delete_field(schema, name)
            self._add_design([{"name": schema, "fields": [whole | {"name": name}]}], [])
        elif attr == "label":
            self._schemas.update_field(schema, name, label=c.after)
        elif attr == "default_value":
            self._schemas.update_field(schema, name, default_value=c.after)
        elif attr == "required":
            self._schemas.update_field(schema, name, required=bool(c.after))
        elif attr == "restrictions":
            self._schemas.update_field(schema, name, restrictions=dict(c.after or {}))

    @staticmethod
    def _wanted_field(wanted: Design, c: DesignChange) -> dict[str, Any]:
        _, _, rest = c.key.partition(":")
        sref, fref, _ = rest.split(":")
        for s in wanted.get("schemas") or []:
            if str(s.get("id") or s["name"]) == sref or s["name"] == c.schema:
                for f in s.get("fields") or []:
                    if str(f.get("id") or f["name"]) == fref or f["name"] == c.field:
                        return dict(f)
        raise NotFoundError(f"Field '{c.field}' is not in the design")

    def _remove_empty_schema(self, name: str) -> None:
        if self._schema_records(name):
            raise ValidationError(f"Schema '{name}' holds records: it is kept")
        self._schemas.delete(name)

    def _remove_empty_collection(self, name: str) -> None:
        if self._collection_records(name):
            raise ValidationError(f"Collection '{name}' holds records: it is kept")
        self._datasets.delete(name)
