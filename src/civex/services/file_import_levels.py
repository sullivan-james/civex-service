"""The records above the ones a file import makes: a Selection's Recording and
Encounter, each found by the values its rules read from the path, inside the
one above it, or made with what the person gave for it (`spec.given`).

Records are looked up by `found_by_key`, as the Save step and the spreadsheet
import do. One `Levels` serves one batch: what it finds or makes is good for
the transaction it was found in only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from civex.domain import file_import as fi
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.naming import display_label

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.domain.dtos import RecordDTO
    from civex.workflows.workflow_context import WorkflowContext

_SEVERAL = "several"


def keying(
    ctx: AppContext, spec: fi.FileImportSpec, kind: str
) -> tuple[dict[str, str], str | None]:
    """How values of `kind` are compared: its rules' fields and types, and the
    zone an offset-less datetime is read in (a datetime field's own first, as
    the record service reads it; else the collection's)."""
    dtypes = {r.field: r.dtype for r in spec.fields_of(kind)}
    try:
        tz = ctx.collection_svc.get(spec.collection).timezone
    except NotFoundError:
        tz = None
    try:
        schema = ctx.schema_svc.get(kind)
    except NotFoundError:
        return dtypes, tz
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


class Levels:
    def __init__(
        self, ctx: AppContext, wctx: WorkflowContext, spec: fi.FileImportSpec
    ) -> None:
        self._ctx, self._wctx, self._spec = ctx, wctx, spec
        self.kinds = kinds_above(ctx, spec)
        self._how = {k: keying(ctx, spec, k) for k in [*self.kinds, spec.kind]}
        #: (kind, key) -> the record's id, `_SEVERAL`, or None: not there yet.
        self.ids: dict[tuple[str, str], str | None] = {}

    def _own(self, kind: str, values: Mapping[str, Any]) -> dict[str, Any]:
        prefix = "" if kind == self._spec.kind else f"{kind}."
        return {n: values.get(prefix + n) for n in self._how[kind][0]}

    def key(self, kind: str, values: Mapping[str, Any]) -> str:
        """Which record of `kind` a path's values name, those above included."""
        parts: list[Any] = []
        for k in [*self.kinds, self._spec.kind]:
            dtypes, tz = self._how[k]
            own = self._own(k, values)
            parts += [fi.same(own[n], d, tz) for n, d in dtypes.items()]
            if k == kind:
                break
        return fi.path_key(parts)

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
            by_parent: dict[str, dict[str, dict[str, Any]]] = {}
            chosen: dict[str, str] = {}
            for v in rows:
                key = self.key(kind, v)
                if (kind, key) in self.ids:
                    continue
                given = self._spec.given_for(kind, key) or self._spec.given_for(kind)
                parent = "" if above is None else self.ids[(above, self.key(above, v))]
                if given.get("id"):
                    chosen[key] = str(given["id"])
                elif parent is None or parent == _SEVERAL:
                    self.ids[(kind, key)] = None
                else:
                    by_parent.setdefault(parent, {})[key] = self._own(kind, v)
            self._choose(kind, chosen)
            how = self._how[kind]
            for parent, wanted in by_parent.items():
                found = records_with(
                    self._wctx, self._spec, kind, parent, wanted.values(), how
                )
                for key, own in wanted.items():
                    vkey = fi.values_key(own, *how)
                    got = found.get(vkey, []) if vkey is not None else []
                    self.ids[(kind, key)] = (
                        None
                        if not got
                        else str(got[0].id)
                        if len(got) == 1
                        else _SEVERAL
                    )
            above = kind

    def _choose(self, kind: str, chosen: dict[str, str]) -> None:
        there = {
            str(r.id)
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
        own = {n: v for n, v in self._own(kind, values).items() if v is not None}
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
        have = self._own(kind, values)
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
        return " · ".join(str(v) for v in self._own(kind, values).values())

    def label(self, kind: str) -> str:
        schema = self._ctx.schema_svc.get(kind)
        return display_label(schema.name, schema.label)
