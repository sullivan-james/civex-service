"""The records above the ones a file import makes: a Selection's Recording and
Encounter, each found by the values its rules read from the path, inside the
one above it, or made with what the person gave for it (`spec.given`).

Records are looked up by `found_by_key`, as the Save step and the spreadsheet
import do. One `Levels` serves one batch: what it finds or makes is good for
the transaction it was found in only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from civex.domain import file_import as fi, filename_extract, templating
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.naming import display_label
from civex.domain.path_fields import Reading

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.domain.dtos import RecordDTO
    from civex.workflows.workflow_context import WorkflowContext

_SEVERAL = "several"


def keying(
    ctx: AppContext, spec: fi.FileImportSpec, kind: str
) -> tuple[dict[str, str], str | None]:
    """How records of `kind` are told apart: its rules' fields that its unique
    keys name (all of them when none does), with their types, and the zone an
    offset-less datetime is read in (a datetime field's own first, as the
    record service reads it; else the collection's)."""
    dtypes = {r.field: r.dtype for r in spec.fields_of(kind)}
    try:
        tz = ctx.collection_svc.get(spec.collection).timezone
    except NotFoundError:
        tz = None
    try:
        schema = ctx.schema_svc.get(kind)
    except NotFoundError:
        return dtypes, tz
    keyed = {n for key in schema.unique_key_names for n in key}
    dtypes = {n: d for n, d in dtypes.items() if n in keyed} or dtypes
    for rf in ctx.schema_svc.collect_fields(schema):
        zone = (rf.field.restrictions or {}).get("timezone")
        if dtypes.get(rf.field.name) == "datetime" and zone:
            return dtypes, zone
    return dtypes, tz


def records_with(
    wctx: WorkflowContext,
    spec: fi.FileImportSpec,
    kind: str,
    parent_id: str,
    values: Iterable[Mapping[str, Any]],
    how: tuple[dict[str, str], str | None],
) -> dict[tuple, list[RecordDTO]]:
    """The records of `kind` directly inside `parent_id` ("" at the top) with
    these values, by their value key."""
    from civex.workflows.builtins.rows import found_by_key

    dtypes, tz = how
    # Dates and datetimes are asked for as stored (a datetime as its UTC
    # instant), so one read without an offset finds its record.
    asks = [
        [
            fi.same(v[n], d, tz) if d in ("date", "datetime") else v[n]
            for n, d in dtypes.items()
        ]
        for v in values
        if all(v.get(n) is not None for n in dtypes)
    ]
    if not dtypes or not asks:
        return {}
    out: dict[tuple, list[RecordDTO]] = {}
    for records in found_by_key(
        wctx, spec.collection, kind, parent_id, list(dtypes), asks
    ).values():
        for r in records:
            key = fi.values_key(r.data or {}, dtypes, tz)
            if key is not None:
                out.setdefault(key, []).append(r)
    return out


def kinds_above(ctx: AppContext, spec: fi.FileImportSpec) -> list[str]:
    """The kinds above `spec.kind` the import must place its records in, top
    first: from the lowest one the person chose one record for, if any."""
    try:
        schema = ctx.schema_svc.get(spec.kind)
    except NotFoundError:
        return []
    kinds = [s.name for s in reversed(ctx.schema_svc.ancestors(schema))]
    for i in range(len(kinds) - 1, -1, -1):
        if spec.given_for(kinds[i]).get("id"):
            return kinds[i:]
    return kinds


def naming_field(ctx: AppContext, kind: str) -> str | None:
    """The field that names records of `kind`: the first of its own its display
    template shows, else the first of a unique key, a required one or any."""
    schema = ctx.schema_svc.get(kind)
    plain = {
        f.name: f
        for f in schema.fields
        if f.dtype in (*filename_extract.KINDS, "longtext")
    }
    keyed = [n for key in schema.unique_key_names for n in key]
    shown = templating.referenced_names(schema.display_template or "")
    needed = [n for n, f in plain.items() if f.required]
    return next((n for n in [*shown, *keyed, *needed, *plain] if n in plain), None)


class Links:
    """The records that names read for reference fields stand for."""

    def __init__(self, ctx: AppContext, spec: fi.FileImportSpec) -> None:
        self._ctx, self._spec = ctx, spec
        self._kinds: dict[str, str] = {
            c.id: c.ref
            for rows in spec.tree.values()
            for row in rows
            for c in row.parts
            if c is not None and c.ref
        }
        self._found: dict[tuple[str, str], dict[str, Any] | None] = {}

    def said(self, field: str, name: str) -> dict[str, Any] | None:
        """{"id"} of the record `name` is, {"new"}: one to make, {}: none; None
        when nobody has said and no one record is called exactly that."""
        at = (field, name)
        if at not in self._found:
            said = (self._spec.links.get(field) or {}).get(name)
            if said is not None and not said.get("new"):
                self._found[at] = said
            else:
                self._found[at] = self._called(self._kinds[field], name) or said
        return self._found[at]

    def named(self, field: str, names: Iterable[str]) -> dict[str, Any]:
        """`said` for each of `names`, a record there with what it is called."""
        out = {n: self.said(field, n) for n in names}
        ids = sorted({v["id"] for v in out.values() if v and v.get("id")})
        called = {str(r.id): r.natural_name for r in self._ctx.record_svc.get_many(ids)}
        return {
            n: {**v, "name": called.get(v["id"])} if v and v.get("id") else v
            for n, v in out.items()
        }

    def _called(self, kind: str, name: str) -> dict[str, Any] | None:
        naming = naming_field(self._ctx, kind)
        try:
            self._ctx.collection_svc.get(self._spec.collection)
            place = self._spec.collection
        except NotFoundError:
            place = None
        same = [
            r
            for r in self._ctx.record_svc.find_by_schema(
                kind, name, limit=100, reachable_from=place
            )
            if name.casefold()
            in {
                str(v).casefold()
                for v in (r.natural_name, r.data.get(naming or ""))
                if v
            }
        ]
        return {"id": str(same[0].id)} if len(same) == 1 else None

    def apply(self, refs: Mapping[str, str], reading: Reading, kind: str) -> Reading:
        """`reading` with the records in place of their names. `refs`: the
        reference fields of a sort whose files go in `kind`."""
        values = dict(reading.values)
        for field, dtype in refs.items():
            name = values.pop(field, None)
            if name is None:
                continue
            at = field if "." in field else f"{kind}.{field}"
            link = self.said(at, str(name)) if at in self._kinds else None
            if link is None:
                return replace(
                    reading, problem=f"nobody has said which {field} '{name}' is"
                )
            # One to make stands by its name until the run has made it.
            if rid := link.get("id") or (name if link.get("new") else None):
                values[field] = [rid] if dtype == "reference_list" else rid
        return replace(reading, values=values)

    def made(self) -> Iterable[tuple[str, str, str]]:
        """(field, name, id) of each record the person asked for, once made."""
        for field, names in self._spec.links.items():
            for name, said in names.items():
                if said.get("new") and field in self._kinds:
                    if found := self._called(self._kinds[field], name):
                        yield field, name, found["id"]

    def make(self, wctx: WorkflowContext) -> None:
        """Make the records the person asked for that aren't there."""
        for field, names in self._spec.links.items():
            for name, said in names.items():
                if not said.get("new") or field not in self._kinds:
                    continue
                kind = self._kinds[field]
                naming = naming_field(self._ctx, kind)
                if naming and self._called(kind, name) is None:
                    wctx.create_record(self._spec.collection, kind, {naming: name})


class Levels:
    def __init__(
        self,
        ctx: AppContext,
        wctx: WorkflowContext,
        spec: fi.FileImportSpec,
        own: bool = False,  # the files' own kind is looked for too
    ) -> None:
        self._ctx, self._wctx, self._spec = ctx, wctx, spec
        above = kinds_above(ctx, spec)
        kinds = [*above, spec.kind]
        self.kinds = kinds if own else above
        self._how = {k: keying(ctx, spec, k) for k in kinds}
        self._read = {k: [r.field for r in spec.fields_of(k)] for k in kinds}
        #: (kind, key) -> the record's id, `_SEVERAL`, or None: not there yet.
        self.ids: dict[tuple[str, str], str | None] = {}
        self._there: dict[str, dict[str, Any]] = {}  # id -> what it holds
        self._filled: set[str] = set()

    def _own(
        self, kind: str, values: Mapping[str, Any], every: bool = False
    ) -> dict[str, Any]:
        """What was read for `kind`: what tells its records apart, or `every`
        value."""
        prefix = "" if kind == self._spec.kind else f"{kind}."
        names = self._read[kind] if every else self._how[kind][0]
        return {n: values.get(prefix + n) for n in names}

    def key(self, kind: str, values: Mapping[str, Any]) -> str:
        """Which record of `kind` a path's values name, those above included."""
        parts: list[Any] = []
        for k in self._how:
            dtypes, tz = self._how[k]
            own = self._own(k, values)
            parts += [fi.same(own[n], d, tz) for n, d in dtypes.items()]
            if k == kind:
                break
        return fi.path_key(parts)

    def told(self, values: Mapping[str, Any]) -> bool:
        """Whether these values say which record of the files' own kind."""
        dtypes, tz = self._how[self._spec.kind]
        return fi.values_key(values, dtypes, tz) is not None

    def found(self, kind: str, key: str) -> str | None:
        """The one record there for a key."""
        rid = self.ids[(kind, key)]
        return None if rid == _SEVERAL else rid

    def place(self, values: Mapping[str, Any]) -> tuple[str, str] | None:
        """The record directly above, as `ids` knows it; None: none is."""
        if not self.kinds:
            return None
        return self.kinds[-1], self.key(self.kinds[-1], values)

    def parent_id(self, values: Mapping[str, Any]) -> str | None:
        """The id of the record above ("" at the top); None: not there yet."""
        at = self.place(values)
        rid = "" if at is None else self.ids[at]
        return None if rid == _SEVERAL else rid

    def look(self, many: Iterable[Mapping[str, Any]]) -> None:
        """Find the records above for each of these paths' values."""
        rows = list(many)
        above: str | None = None
        for kind in self.kinds:
            more = self._keyed_too(kind)
            by_parent: dict[tuple[str, tuple], dict[str, dict[str, Any]]] = {}
            chosen: dict[str, str] = {}
            for v in rows:
                key = self.key(kind, v)
                if (kind, key) in self.ids:
                    continue
                given = {
                    **self._spec.given_for(kind),
                    **self._spec.given_for(kind, key),
                }
                parent = "" if above is None else self.ids[(above, self.key(above, v))]
                if given.get("id"):
                    chosen[key] = str(given["id"])
                elif parent is None or parent == _SEVERAL:
                    self.ids[(kind, key)] = None
                else:
                    # What the person gave for a key's other fields tells
                    # records apart as well as what was read.
                    said = {
                        **(self._spec.given_for(kind).get("values") or {}),
                        **(given.get("values") or {}),
                    }
                    extra = tuple(n for n in more if said.get(n) is not None)
                    own = {n: x for n, x in self._own(kind, v).items() if x is not None}
                    by_parent.setdefault((parent, extra), {})[key] = {
                        **{n: said.get(n) for n in self._how[kind][0]},
                        **{n: said[n] for n in extra},
                        **own,
                    }
            self._choose(kind, chosen)
            dtypes, tz = self._how[kind]
            for (parent, extra), wanted in by_parent.items():
                how = ({**dtypes, **{n: more[n] for n in extra}}, tz)
                found = records_with(
                    self._wctx, self._spec, kind, parent, wanted.values(), how
                )
                for key, own in wanted.items():
                    vkey = fi.values_key(own, *how)
                    got = found.get(vkey, []) if vkey is not None else []
                    self._there.update((str(r.id), r.data or {}) for r in got)
                    self.ids[(kind, key)] = (
                        None
                        if not got
                        else str(got[0].id)
                        if len(got) == 1
                        else _SEVERAL
                    )
            above = kind

    def _keyed_too(self, kind: str) -> dict[str, str]:
        """The fields of `kind`'s unique keys that no path gives, by type."""
        schema = self._ctx.schema_svc.get(kind)
        read = set(self._read[kind])
        keyed = {n for key in schema.unique_key_names for n in key}
        return {
            f.name: f.dtype
            for f in self._wctx.schema_fields(kind)
            if f.name in keyed - read
        }

    def _choose(self, kind: str, chosen: dict[str, str]) -> None:
        there = {
            str(r.id): r.data or {}
            for r in self._ctx.record_svc.get_many(sorted(set(chosen.values())))
            if r.schema_name == kind
            and r.dataset_id == self._ctx.collection_svc.get(self._spec.collection).id
        }
        for key, rid in chosen.items():
            if rid not in there:
                raise ValidationError(
                    f"The {self.label(kind)} chosen isn't in '{self._spec.collection}'."
                )
            self.ids[(kind, key)] = rid
        self._there.update(there)

    def _against(
        self, kind: str, values: Mapping[str, Any]
    ) -> tuple[str | None, dict[str, Any], list[str]]:
        """The record there that `values` name, the read values it has nothing
        for, and the fields where it says something else."""
        rid = self.ids[(kind, self.key(kind, values))]
        data = self._there.get(rid) if rid else None
        if data is None:
            return None, {}, []
        dtypes = {r.field: r.dtype for r in self._spec.fields_of(kind)}
        tz = self._how[kind][1]
        empty, other = {}, []
        for n, v in self._own(kind, values, True).items():
            if v is None:
                continue
            if data.get(n) in (None, "", []):
                empty[n] = v
            elif fi.same(data[n], dtypes[n], tz) != fi.same(v, dtypes[n], tz):
                other.append(n)
        return rid, empty, other

    def differs(self, kind: str, values: Mapping[str, Any]) -> list[str]:
        """The fields where the record there says something else: it keeps it."""
        return self._against(kind, values)[2]

    def fill(self, values: Mapping[str, Any]) -> None:
        """Give the records above that are there what they have nothing for."""
        for kind in self.kinds:
            rid, empty, _ = self._against(kind, values)
            if rid and empty and rid not in self._filled:
                self._wctx.patch_record(rid, empty)
                self._there[rid] = {**self._there[rid], **empty}
            self._filled.add(rid or "")

    def make(self, values: Mapping[str, Any]) -> str | None:
        """The id of the record above, made (with those above it) when it
        isn't there; None at the top."""
        parent: str | None = None
        for kind in self.kinds:
            at = (kind, self.key(kind, values))
            rid = self.ids[at]
            if rid == _SEVERAL:
                raise ValidationError(
                    f"several {self.label(kind)} records have the values in its path"
                )
            if rid is None:
                made = self._wctx.create_record(
                    self._spec.collection, kind, self.data(kind, values), parent
                )
                rid = self.ids[at] = str(made.id)
            parent = rid
        return parent

    def data(self, kind: str, values: Mapping[str, Any]) -> dict[str, Any]:
        """A new record's values: given for all, given for it, then read."""
        spec = self._spec
        own = {n: v for n, v in self._own(kind, values, True).items() if v is not None}
        return {
            **(spec.given_for(kind).get("values") or {}),
            **(spec.given_for(kind, self.key(kind, values)).get("values") or {}),
            **own,
        }

    def needs(self, kind: str, values: Mapping[str, Any]) -> list[str]:
        """The required fields of a new record that no path gives."""
        try:
            schema = self._ctx.schema_svc.get(kind)
        except NotFoundError:
            return []
        have = self._own(kind, values, True)
        return [
            f.name
            for f in self._wctx.schema_fields(kind)
            if f.required
            and str(f.schema_id) == str(schema.id)
            and f.default_value is None
            and have.get(f.name) is None
            and not (kind == self._spec.kind and f.name == self._spec.file_field)
        ]

    def named(self, kind: str, values: Mapping[str, Any]) -> str:
        refs = {f.name for f in self._wctx.schema_fields(kind) if "ref" in f.dtype}
        own = self._own(kind, values)
        return " · ".join(str(v) for n, v in own.items() if n not in refs)

    def label(self, kind: str) -> str:
        schema = self._ctx.schema_svc.get(kind)
        return display_label(schema.name, schema.label)
