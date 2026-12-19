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
from civex.domain import units
from civex.domain.design import Design, DesignChange
from civex.domain.exceptions import CivexError, NotFoundError, ValidationError
from civex.domain.field_descriptors import COMPUTED_DTYPES
from civex.domain.query import RecordQuery
from civex.services.collection_service import CollectionService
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


def _matches(here: Any, wanted: dict[str, Any]) -> bool:
    """Whether a field here is the one `wanted` describes (type and rules)."""
    norm = d.normalise({"schemas": [{"name": "_", "fields": [wanted]}]})
    w = norm["schemas"][0]["fields"][0]
    return (
        here.dtype == w.get("type")
        and bool(here.required) == bool(w.get("required"))
        and _rules(here.restrictions) == _rules(w.get("restrictions"))
    )


def _rules(restrictions: dict[str, Any] | None) -> dict[str, Any]:
    """The restrictions that judge values (not how they are filled or shown,
    which civex may store in its own spelling)."""
    return {
        k: v
        for k, v in (restrictions or {}).items()
        if d.RESTRICTION_RULES.get(k, "exact") != "neutral"
    }


def _merged(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Design entries for the same schema as one (its fields together)."""
    by: dict[str, dict[str, Any]] = {}
    for e in entries:
        if e["name"] in by:
            by[e["name"]]["fields"] = [
                *by[e["name"]].get("fields", []),
                *e.get("fields", []),
            ]
        else:
            by[e["name"]] = {**e, "fields": list(e.get("fields") or [])}
    return list(by.values())


def _unit_changes(c: DesignChange) -> bool:
    return c.attr == "restrictions" and units.unit_changes(c.before, c.after)


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


class DesignService:
    def __init__(
        self,
        schema_svc: SchemaService,
        collection_svc: CollectionService,
        record_svc: RecordService,
        add_design: Callable[[list[dict[str, Any]], list[dict[str, Any]]], Any],
        commit: Callable[[], None],
        rollback: Callable[[], None],
    ) -> None:
        self._schemas = schema_svc
        self._datasets = collection_svc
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
                    "term": s.term,
                    "parent": names.get(s.parent_id) if s.parent_id else None,
                    "display_template": s.display_template,
                    "unique_keys": s.unique_key_names,
                    "charts": s.charts,
                    "fields": [
                        {
                            "id": str(f.id),
                            "name": f.name,
                            "label": f.label,
                            "description": f.description,
                            "term": f.term,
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
        self._clashes(found)
        self._count(found)
        return found

    def _clashes(self, found: list[DesignChange]) -> None:
        """An addition of something this project already has otherwise (a
        field of that name with another type or rules, a collection with
        other settings) is no addition: making it replaces what is here, so
        it is harmful and says so."""
        for c in found:
            if c.kind != "add" or not isinstance(c.after, dict):
                continue
            if c.target == "collection":
                here = self._collection(c.after["name"])
                if here is not None and (
                    (here.scope or "local") != (c.after.get("scope") or "local")
                    or (here.timezone or None) != (c.after.get("timezone") or None)
                ):
                    c.safe = False
                    c.reason = (
                        f"A collection '{here.name}' is already here with other "
                        "settings: applying gives it the original's"
                    )
                continue
            schema = c.schema or ""
            wanted = c.after.get("fields") if c.target == "schema" else [c.after]
            for w in wanted or []:
                here = self._field(schema, w["name"])
                if here is not None and not _matches(here, w):
                    c.safe, c.field = False, here.name
                    c.reason = (
                        f"A field '{here.name}' is already here as {here.dtype}"
                        f" with other rules: applying hides it (it can be restored)"
                        f" and adds the original's {w.get('type')} field"
                    )
                    break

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
        for c, _ in tests:
            held = next((f for f in schema.fields if f.name == c.field), None)
            if held is not None and _unit_changes(c):
                # The lock itself (deleted records count, which the pass above
                # does not read): what `update_field` would refuse, said up
                # front.
                try:
                    self._schemas.check_unit_lock(held, c.after)
                except ValidationError as e:
                    c.applicable = False
                    c.reason = str(e)

    def _test(
        self, schema: Any, c: DesignChange
    ) -> Callable[[dict[str, Any]], bool] | None:
        """Whether one record's values are affected by `c` (None: none can be)."""
        name = c.field or ""
        own = next((f for f in schema.fields if f.name == name), None)
        if c.kind == "add" and own is None:  # a new required field: none has it
            return lambda data: True
        if own is not None and own.dtype in COMPUTED_DTYPES:
            return None  # worked out when read: nothing held
        if c.kind in ("add", "remove") or c.attr == "type":
            # (an add: a field of that name is here otherwise, and is hidden)
            return lambda data: not _empty(data.get(name))
        if c.attr == "required":
            return lambda data: _empty(data.get(name))
        if c.attr == "restrictions" and own is not None and _unit_changes(c):
            # The unit lock: any value held stops the change.
            return lambda data: not _empty(data.get(name))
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
        names), then what is added (all at once, so a reference or formula to
        something else new finds it), then what changes, then what is removed.
        Each is kept on its own; one refused is reported with its reason.

        Idempotent: a change already made here (a rename done, something
        added that is here as the design says, a field already removed) counts
        as made, so a caller that lost the `base` it got back can ask again
        with the old one and catch up. A key no longer among the changes is
        skipped."""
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
            result.failed.pop(c.key, None)
            if c.key not in result.applied:
                result.applied.append(c.key)
            return True

        def of(kind: str, target: str | None = None) -> list[DesignChange]:
            return [c for c in todo if c.kind == kind and target in (None, c.target)]

        # Renames: schemas and collections, then fields (found by their
        # schema's new name). One already made counts as made.
        for c in of("rename", "schema"):
            if run(c, self._rename, self._schemas.get, self._schemas.update, c):
                schema_names[c.schema or ""] = c.after
        for c in of("rename", "collection"):
            if run(c, self._rename, self._datasets.get, self._datasets.update, c):
                collection_names[c.collection or ""] = c.after
        for c in of("rename", "field"):
            if run(c, self._rename_field, sname(c.schema), c):
                field_names[(c.schema or "", c.field or "")] = c.after
        # Added. What is new here goes in one call (parents first, formulas
        # and rules naming other fields last), then each is checked; one
        # already here is kept if it is as the design says, else replaced
        # (hidden, restorable): `changes` calls that harmful.
        fresh: list[dict[str, Any]] = []
        for c in of("add", "schema"):
            if self._schema(c.after["name"]) is None:
                fresh.append(c.after)
        for c in of("add", "field"):
            if self._field(sname(c.schema), c.after["name"]) is None:
                fresh.append({"name": sname(c.schema), "fields": [c.after]})
        new_cols = [
            c.after
            for c in of("add", "collection")
            if self._collection(c.after["name"]) is None
        ]
        if fresh or new_cols:
            try:
                self._add_design(spec.sort_schemas(_merged(fresh)), new_cols)
                self._commit()
            except CivexError:
                self._rollback()  # each is tried on its own below
        for c in of("add", "schema"):
            run(c, self._add_schema, c.after)
        for c in of("add", "field"):
            run(c, self._add_field, sname(c.schema), c.after)
        for c in of("add", "collection"):
            run(c, self._add_collection, c.after)
        for c in of("change"):
            run(c, self._change, c, wanted, sname, fname, cname)
        for c in of("remove", "field"):
            run(c, self._remove_field, sname(c.schema), fname(c.schema, c.field))
        for c in of("remove", "schema"):
            run(c, self._remove_empty_schema, sname(c.schema))
        for c in of("remove", "collection"):
            run(c, self._remove_empty_collection, cname(c.collection))
        result.base = d.advance(base, wanted, result.applied)
        return result

    # -- one change each, idempotent ------------------------------------------

    def _schema(self, name: str) -> Any:
        try:
            return self._schemas.get(name)
        except NotFoundError:
            return None

    def _field(self, schema: str, name: str) -> Any:
        s = self._schema(schema)
        return next((f for f in s.fields if f.name == name), None) if s else None

    def _collection(self, name: str) -> Any:
        try:
            return self._datasets.get(name)
        except NotFoundError:
            return None

    @staticmethod
    def _rename(
        get: Callable[[str], Any], update: Callable[..., Any], c: DesignChange
    ) -> None:
        old = c.schema if c.target == "schema" else c.collection
        try:
            get(old or "")
        except NotFoundError:
            get(c.after)  # made already (else NotFound: neither is here)
            return
        update(old or "", new_name=c.after)

    def _rename_field(self, schema: str, c: DesignChange) -> None:
        if self._field(schema, c.field or "") is None and self._field(schema, c.after):
            return  # made already
        self._schemas.update_field(schema, c.field or "", new_name=c.after)

    def _add_field(self, schema: str, wanted: dict[str, Any]) -> None:
        here = self._field(schema, wanted["name"])
        if here is not None and _matches(here, wanted):
            return
        if here is not None:
            # Another field of that name: hidden (restorable), the design's added.
            self._schemas.delete_field(schema, here.name)
        self._add_design([{"name": schema, "fields": [wanted]}], [])
        if self._field(schema, wanted["name"]) is None:
            raise ValidationError(f"Field '{wanted['name']}' could not be added")

    def _add_schema(self, wanted: dict[str, Any]) -> None:
        if self._schema(wanted["name"]) is None:
            self._add_design([wanted], [])
        for f in wanted.get("fields") or []:
            self._add_field(wanted["name"], f)

    def _add_collection(self, wanted: dict[str, Any]) -> None:
        here = self._collection(wanted["name"])
        if here is None:
            self._add_design([], [wanted])
            return
        if (here.scope or "local") != (wanted.get("scope") or "local") or (
            here.timezone or None
        ) != (wanted.get("timezone") or None):
            self._datasets.update(
                here.name,
                scope=wanted.get("scope") or "local",
                timezone=wanted.get("timezone") or "",
            )

    def _remove_field(self, schema: str, name: str) -> None:
        if self._field(schema, name) is not None:
            self._schemas.delete_field(schema, name)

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
            elif attr == "term":
                self._schemas.update(schema, term=c.after)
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
            whole = self._wanted_field(wanted, c) | {"name": name}
            here = self._field(schema, name)
            if here is not None and here.dtype == whole.get("type"):
                return  # made already
            self._add_field(schema, whole)
        elif attr in ("label", "description", "term"):
            self._schemas.update_field(schema, name, **{attr: c.after})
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
        if self._schema(name) is None:
            return  # removed already
        if self._schema_records(name):
            raise ValidationError(f"Schema '{name}' holds records: it is kept")
        self._schemas.delete(name)

    def _remove_empty_collection(self, name: str) -> None:
        if self._collection(name) is None:
            return  # removed already
        if self._collection_records(name):
            raise ValidationError(f"Collection '{name}' holds records: it is kept")
        self._datasets.delete(name)
