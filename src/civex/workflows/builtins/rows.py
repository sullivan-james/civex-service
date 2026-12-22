"""Saving rows as records: what `civex/save` and the import wizard both do.

A row is the same record as one already there when they agree on the key: the
fields rows are matched by, else the table's own `id` column, else the kind's
first unique key; with none, every row makes a new record. Values are compared
the way a unique key compares them (12 is 12.0, "12" is not 12), among the
records inside the same record. A matched record gets only what the row brings,
so saving the same rows again changes nothing, leaves no history and starts no
workflows. A blank cell brings nothing: it never clears a field. A row with a
blank key, one repeating an earlier row's key, and one matching several records
are left out and named, never guessed at.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from itertools import batched
from typing import Any

from civex.domain.coerce import coerce_cell
from civex.domain.dtos import RecordDTO
from civex.domain.exceptions import CivexError, ValidationError
from civex.domain.field_descriptors import COMPUTED_DTYPES
from civex.domain.tables import META_COLUMNS
from civex.domain.uniqueness import UNIQUE_DTYPES, is_blank
from civex.workflows.not_saved import NotSaved
from civex.workflows.workflow_context import WorkflowContext

UPDATE, SKIP, ADD_NEW = IF_EXISTS = ("update", "skip", "add_new")
ID, PARENT = "id", "parent_record_id"
#: A row's own name in what is said of it, in place of its number.
NAME = "\0name"
FILE_DTYPES = ("file", "file_list")

#: What a row can be matched by: what a unique key can be made of, and long
#: text, compared whole.
_MATCHABLE = UNIQUE_DTYPES | {"longtext"}
#: Types whose values are text: a number given for one is written, and matched,
#: as its text ("12", never 12.0).
_TEXT = frozenset({"string", "url", "longtext", "date", "datetime"})
#: Rows, and records, named in an outcome at most; the counts stay exact.
MAX_NAMED = 200
#: Rows saved, and existing records asked for, at a time.
BATCH = 200
_PAGE = 1000

#: A refusal of one row (its values, a repeated unique key, its record deleted
#: meanwhile): it is left out and named. Anything else ends the run.
_REFUSED = frozenset({"validation_error", "duplicate_record", "not_found"})


@dataclass
class Outcome:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    skipped_rows: list[str] = field(default_factory=list)
    records_saved: list[dict[str, str]] = field(default_factory=list)
    reasons: NotSaved = field(default_factory=NotSaved)

    def skip(self, row: str, why: str, short: str | None = None) -> None:
        """Leave `row` out. `short`: the reason without this row's own values,
        which rows left out alike are counted under."""
        self.skipped += 1
        if len(self.skipped_rows) < MAX_NAMED:
            self.skipped_rows.append(f"{row}: {why}")
        self.reasons.add(short or why, row, why)

    def named(self, record_id: Any, action: str) -> None:
        setattr(self, action, getattr(self, action) + 1)
        if len(self.records_saved) < MAX_NAMED:
            self.records_saved.append({"id": str(record_id), "action": action})


def _same(value: Any) -> Any:
    """A key value as a unique key compares it: numbers by value, a boolean
    apart from the numbers 1 and 0."""
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        return ("number", float(value))
    return ("text", value)


def found_by_key(
    ctx: WorkflowContext,
    collection: str,
    kind: str,
    parent_id: str | None,
    names: list[str],
    asked: list[list[Any]],
) -> dict[tuple, list[RecordDTO]]:
    """The records of `kind` (directly inside `parent_id`; "" at the top; None
    anywhere) holding any of the key values `asked`, by the key they hold: one
    question for a few hundred rows, never one a row."""
    found: dict[tuple, list[RecordDTO]] = {}
    for part in batched(asked, BATCH):
        tree: dict[str, Any] = (
            {"and": [{"field": names[0], "op": "in", "value": [v[0] for v in part]}]}
            if len(names) == 1
            else {
                "or": [
                    {
                        "and": [
                            {"field": n, "op": "eq", "value": v}
                            for n, v in zip(names, values)
                        ]
                    }
                    for values in part
                ]
            }
        )
        offset = 0
        while True:
            page = ctx.find_records(collection, kind, parent_id, tree, _PAGE, offset)
            for record in page:
                marker = tuple(_same(record.data.get(n)) for n in names)
                found.setdefault(marker, []).append(record)
            if len(page) < _PAGE:
                break
            offset += _PAGE
    return found


@dataclass
class _Row:
    name: str
    data: dict[str, Any]
    wrong: list[str]
    parent: str
    key: list[Any] | None = None  # its key's values; None: matched by nothing

    @property
    def marker(self) -> tuple:
        return (self.parent, *(_same(v) for v in self.key or []))


class RowSaver:
    """Saves rows of text cells (column -> text) as records of `kind`. Made
    with its settings, which are checked at once; `save` may be called for a
    part of the rows at a time.

    `columns` are the rows' columns and `mapping` the field each goes in (none:
    the field of the same name). `values` go in every record. `file_ref` turns
    a file cell into the stored file it names (None: file columns are passed
    over). `add_files`: a file is added to a list of files, not put in place of
    it. A row names a record by its id only in `collections` (their ids; none:
    `collection`). `first_row` numbers the rows in what is said of them. `ignored` says
    which columns go nowhere."""

    def __init__(
        self,
        ctx: WorkflowContext,
        kind: str,
        collection: str,
        columns: Iterable[str],
        *,
        match_on: Iterable[str] = (),
        mapping: Mapping[str, str] | None = None,
        optional: Iterable[str] = (),
        value_maps: Mapping[str, Mapping[str, Any]] | None = None,
        values: Mapping[str, Any] | None = None,
        parent_id: str = "",
        collections: Iterable[Any] = (),
        if_exists: str = UPDATE,
        first_row: int = 1,
        file_ref: Callable[[str], dict[str, Any]] | None = None,
        add_files: bool = False,
        tick: Callable[[], None] = lambda: None,
    ) -> None:
        if if_exists not in IF_EXISTS:
            raise ValidationError(f"if_exists is one of: {', '.join(IF_EXISTS)}.")
        self.ctx, self.kind, self.collection = ctx, kind, collection
        self.if_exists, self.parent_id, self.tick = if_exists, parent_id, tick
        self._number, self._file_ref, self._add_files = first_row, file_ref, add_files
        columns = list(columns)
        schema = ctx.get_schema(kind)
        every = {f.name: f for f in ctx.schema_fields(kind)}
        self._fields = {
            n: f
            for n, f in every.items()
            if str(f.schema_id) == str(schema.id) and f.dtype not in COMPUTED_DTYPES
        }
        self._nested = schema.parent_id is not None
        #: column -> field
        self._goes = dict(mapping or {c: c for c in columns if c in self._fields})
        unknown = [
            n for n in [*self._goes.values(), *(values or {})] if n not in self._fields
        ]
        if unknown:
            raise ValidationError(
                f"'{kind}' has no field of its own named "
                + ", ".join(f"'{n}'" for n in dict.fromkeys(unknown))
                + "."
            )
        self.ignored = (
            []
            if mapping
            else [c for c in columns if c not in every and c not in META_COLUMNS]
        )
        if file_ref is None:
            files = [
                c for c, n in self._goes.items() if self._fields[n].dtype in FILE_DTYPES
            ]
            self.ignored += files
            self._goes = {c: n for c, n in self._goes.items() if c not in files}
        self._values = {
            n: self._cell(n, v) if isinstance(v, str) else v
            for n, v in (values or {}).items()
            if v is not None
        }
        self._maps = {c: _ValueMap(c, m) for c, m in (value_maps or {}).items()}
        self._by_id, self._collections = False, set(collections)
        self._key = self._key_of(schema, list(match_on), columns)
        column_of = {n: c for c, n in self._goes.items()}
        expected = [*self._goes, *(column_of.get(k, k) for k in self._key if mapping)]
        absent = [
            c
            for c in dict.fromkeys(expected)
            if c not in columns and c not in optional and c not in self._values
        ]
        if absent:
            raise ValidationError(
                f"The table has no column {', '.join(repr(c) for c in absent)}: "
                "mark it optional, or fix its name."
            )
        self._parent_column = self._nested and not parent_id and PARENT in columns
        # No record to look inside: a row's record is looked for anywhere.
        self._anywhere = self._nested and not parent_id and not self._parent_column
        self._seen: dict[tuple, str] = {}

    # -- what a row is matched by ---------------------------------------------

    def _key_of(self, schema: Any, match_on: list[str], columns: list[str]) -> list:
        if self.if_exists == ADD_NEW:
            return []
        ids = ID in columns and ID not in self._goes  # the records' own ids
        if match_on == [ID] or not match_on and ids:
            if ID not in self._fields:
                self._by_id = True
                return []
        if not match_on:
            by_id = {str(f.id): n for n, f in self._fields.items()}
            for key in schema.unique_keys or []:
                if all(str(i) in by_id for i in key):
                    return [by_id[str(i)] for i in key]
            return []
        for name in match_on:
            f = self._fields.get(name)
            if f is None:
                raise ValidationError(
                    f"Can't match rows by '{name}': '{self.kind}' has no such field "
                    "of its own."
                )
            if f.dtype not in _MATCHABLE:
                raise ValidationError(
                    f"Can't match rows by '{name}': a {f.dtype} field can't be "
                    "compared as one value."
                )
        return list(dict.fromkeys(match_on))

    def files_of(self, row: Mapping[str, Any]) -> list[str]:
        """The files a row names, as its cells have them."""
        out: list[str] = []
        for column, name in self._goes.items():
            if self._fields[name].dtype in FILE_DTYPES and row.get(column):
                given = coerce_cell(str(row[column]), self._fields[name].dtype)
                out += given if isinstance(given, list) else [given]
        return [f for f in out if isinstance(f, str)]

    # -- a row's values --------------------------------------------------------

    def _cell(self, name: str, cell: str) -> Any:
        f = self._fields[name]
        value = coerce_cell(cell, f.dtype) if not _is_partial(f) else cell.strip()
        if f.dtype in FILE_DTYPES and self._file_ref is not None:
            paths = value if isinstance(value, list) else [value]
            refs = [p if isinstance(p, dict) else self._file_ref(p) for p in paths]
            return refs if f.dtype == "file_list" else refs[0]
        return value

    def _read(self, row: Mapping[str, Any]) -> _Row:
        name = str(row.get(NAME) or f"Row {self._number}")
        self._number += 1
        data: dict[str, Any] = {}
        wrong: list[str] = []
        for column, field_name in self._goes.items():
            cell = row.get(column)
            if is_blank(cell):
                continue
            try:
                if column in self._maps:
                    choices = (self._fields[field_name].restrictions or {}).get(
                        "choices"
                    )
                    cell = self._maps[column].of(str(cell), choices)
                    if cell is None:
                        continue
                data[field_name] = self._cell(field_name, str(cell))
            except ValueError as e:
                wrong.append(f"{field_name}: {e}")
        if data or not self._goes:
            data.update(self._values)
        out = _Row(name, data, wrong, self.parent_id)
        if self._parent_column:
            out.parent = str(row.get(PARENT) or "")
        if self._by_id:
            given = str(row.get(ID) or "").strip()
            out.key = [given] if given else None
        elif self._key:
            out.key = [
                _as_text(data.get(n)) if self._fields[n].dtype in _TEXT else data.get(n)
                for n in self._key
            ]
        return out

    # -- saving ----------------------------------------------------------------

    def remember(self, rows: Iterable[Mapping[str, Any]]) -> None:
        """Count these rows' keys as already saved (a table saved in parts:
        the rows before this part), saving nothing."""
        first, self._number = self._number, 1
        kept = list(rows)
        self._number = first - len(kept)
        for row in kept:
            r = self._read(row)
            if r.key and not r.wrong and not any(is_blank(v) for v in r.key):
                self._seen.setdefault(r.marker, r.name)

    def save(self, rows: Iterable[Mapping[str, Any]], out: Outcome) -> Outcome:
        for part in batched(rows, BATCH):
            read = [self._read(r) for r in part]
            existing = self._existing(read)
            for row in read:
                self._save_one(row, existing, out)
                self.tick()
        return out

    def _existing(self, rows: list[_Row]) -> dict[tuple, list[RecordDTO]]:
        ask = {
            r.marker: r.key
            for r in rows
            if r.key and not r.wrong and not any(is_blank(v) for v in r.key)
        }
        if not ask:
            return {}
        if self._by_id:
            ids = [str(k[0]) for k in ask.values() if _ID.match(str(k[0]))]
            if not self._collections:
                self._collections = {self.ctx.get_collection(self.collection).id}
            return {
                (_same(str(r.id)),): [r]
                for r in self.ctx.get_records(ids)
                if r.schema_name == self.kind and r.dataset_id in self._collections
            }
        inside = self._nested and not self._anywhere
        parent = None if self._parent_column or self._anywhere else self.parent_id
        found = found_by_key(
            self.ctx, self.collection, self.kind, parent, self._key, list(ask.values())
        )
        out: dict[tuple, list[RecordDTO]] = {}
        for marker, records in found.items():
            for r in records:
                above = str(r.parent_record_id or "") if inside else ""
                out.setdefault((above, *marker), []).append(r)
        return out

    def _save_one(self, row: _Row, existing: dict, out: Outcome) -> None:
        if row.wrong:
            return out.skip(row.name, "; ".join(row.wrong))
        if not row.data:
            return None  # a row with nothing in it is not a record
        try:
            if row.key is None or not (self._key or self._by_id):
                return self._create(row, out)
            names = [ID] if self._by_id else self._key
            blank = [n for n, v in zip(names, row.key) if is_blank(v)]
            if blank:
                return out.skip(row.name, f"no {', '.join(blank)} to match it by")
            said = ", ".join(f"{n} {v!r}" for n, v in zip(names, row.key))
            if row.marker in self._seen:
                first = self._seen[row.marker].lower()
                return out.skip(
                    row.name,
                    f"{said} is also {first}, which was saved",
                    f"an earlier row has the same {', '.join(names)}",
                )
            self._seen[row.marker] = row.name
            found = existing.get(row.marker[1:] if self._by_id else row.marker, [])
            if len(found) > 1:
                return out.skip(
                    row.name,
                    f"several records already have {said}",
                    f"several records already have its {', '.join(names)}",
                )
            if not found and self._by_id:
                return out.skip(
                    row.name,
                    f"no {self.kind} record in '{self.collection}' has {said}",
                    f"no {self.kind} record in '{self.collection}' has the id in its "
                    "'id' column; if that column isn't Civex's own, choose what to "
                    "match records by",
                )
            if not found:
                return self._create(row, out)
            if self.if_exists == SKIP:
                return out.skip(
                    row.name,
                    f"a record with {said} already exists, left as it is",
                    f"a record with its {', '.join(names)} already exists, left as it is",
                )
            self._patch(found[0], row, out)
        except CivexError as e:
            if e.kind not in _REFUSED:
                raise
            out.skip(row.name, str(e))

    def _create(self, row: _Row, out: Outcome) -> None:
        if self._nested and not row.parent:
            raise ValidationError(
                f"a '{self.kind}' record belongs inside another: give the row a "
                f"{PARENT}"
            )
        made = self.ctx.create_record(
            self.collection, self.kind, row.data, row.parent if self._nested else None
        )
        out.named(made.id, "created")

    def _patch(self, record: RecordDTO, row: _Row, out: Outcome) -> None:
        data = {}
        for name, value in row.data.items():
            if self._fields[name].dtype in FILE_DTYPES:
                value = _with_files(record.data.get(name), value, self._add_files)
            data[name] = value
        after = self.ctx.patch_record(str(record.id), data)
        same = after.updated_at == record.updated_at
        out.named(record.id, "unchanged" if same else "updated")


_ID = re.compile(r"^[0-9a-fA-F-]{32,36}$")


def _is_partial(f: Any) -> bool:
    """Whether a date field takes a year or a month: the field reads it."""
    precision = (f.restrictions or {}).get("precision") or "day"
    return bool(f.dtype == "date" and precision != "day")


def _as_text(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _with_files(held: Any, given: Any, add: bool) -> Any:
    """What a file field holds after `given`: a file it holds already, by
    content, stays as it is; with `add`, a list keeps the files it has."""
    if not isinstance(given, list):
        same = isinstance(held, dict) and held.get("sha256") == given.get("sha256")
        return held if same else given
    # A lone file stored before lists were enforced is read as a list of one.
    have: list[Any] = held if isinstance(held, list) else [held] if held else []
    by_sha = {f.get("sha256"): f for f in have if isinstance(f, dict)}
    kept = [by_sha.get(f["sha256"]) or f for f in given]
    if not add:
        return kept
    return [*have, *(f for f in kept if f["sha256"] not in by_sha)]


class _Stop(ValidationError):
    """A value that ends the save, not only its row."""


class _ValueMap:
    """How the text of one column becomes the values its field takes."""

    def __init__(self, column: str, spec: Mapping[str, Any]) -> None:
        self.column = column
        self.other = spec.get("other")
        self.values = {
            _plain(str(k)): str(v) for k, v in (spec.get("values") or {}).items()
        }

    def of(self, text: str, choices: list[Any] | None) -> str | None:
        """The value for `text` (None: leave the field alone). ValueError skips
        the row; `_Stop` ends the save."""
        value = self.values.get(_plain(text), text)
        if value in choices if choices else _plain(text) in self.values:
            return value
        other = self.other or ("fail" if choices else "keep")
        if other == "keep":
            return value  # the field's own rule decides
        if other == "empty":
            return None
        if other == "skip_row":
            raise ValueError(f"'{text}' is not one of the values it takes")
        raise _Stop(
            f"{self.column}: '{text}' is not one of "
            f"{', '.join(map(str, choices or self.values))}: match it to one, or say "
            "what to do with other values."
        )


def _plain(text: str) -> str:
    return text.strip().casefold()
