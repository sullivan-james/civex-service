"""`civex/save`: the one step that changes records, when the run ends.

At its place in the workflow it checks its settings and queues itself
(`workflows.pending`); its rows are matched and saved, by `rows.RowSaver`, when
the run's last step has finished. What it saves is one of three things, all of
them rows in the end: a table's rows; without a table, its files, one record
each, found by the part of the name `filename_pattern` takes; with neither, the
records the run is about, given `fields` and the value.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from itertools import chain
from pathlib import PurePosixPath
from typing import Any

from civex.domain.crosswalk.frictionless import Port
from civex.domain.exceptions import ValidationError
from civex.domain.file_refs import (
    accepted_extensions,
    extension_of,
    pattern_extensions,
)
from civex.domain.patterns import Pattern, compiled
from civex.services.table_files import csv_dicts
from civex.workflows import not_saved
from civex.workflows.builtins import Call
from civex.workflows.builtins.rows import (
    ADD_NEW,
    ID,
    NAME,
    Outcome,
    RowSaver,
    found_by_key,
)
from civex.workflows.workflow_context import WorkflowContext, one_kind

#: The column a file goes in, when files are saved without a table.
_FILE = "file"


def step(call: Call) -> dict[str, Port]:
    save = Save(call)
    call.ctx.pending.add(save)
    n = save.total
    call.said.append(f"{n:,} {save.unit}{'' if n == 1 else 's'} to save")
    if save.ignored:
        call.warnings.append(
            "Not saved, as no field takes them: the columns "
            + ", ".join(f"'{c}'" for c in save.ignored)
        )
    return {}


class Save:
    """A Save step's settings, checked, and where its rows are kept."""

    def __init__(self, call: Call) -> None:
        self.step, self.ctx, self._c = call.step, call.ctx, call.config
        self._path = call.path
        self._table, self._files = call.table("rows"), call.files("files") or {}
        self._gets_files = "files" in call.slots
        self._refs: dict[str, dict[str, Any]] = {}
        c, records = self._c, self.ctx.records
        self.kind = c["schema"] or one_kind(records)
        self.collection = c["collection"] or (
            self.ctx.dataset.name if self.ctx.dataset else ""
        )
        if not self.collection:
            raise ValidationError("Choose the collection to save in.")
        self._values = dict(c["fields"] or {})
        value = call.value("value")
        if (value is None) != (c["value_field"] is None):
            raise ValidationError(
                "Say which field the value goes in (value_field)."
                if value is not None
                else "`value_field` is given and no value is: add one to `gets`."
            )
        if value:
            self._values[c["value_field"]] = value
        self._left = Outcome()
        self._passed = 0
        self.unit = "row"
        if self._table is not None:
            types = call.types("rows")
            self._columns = list(types)
            self._numbers = [c for c, d in types.items() if d in ("integer", "float")]
        elif self._gets_files:
            self.unit = "file"
            self._plan_files()
        else:
            if not self._values:
                raise ValidationError(
                    "There is nothing to save: give it rows, files, or `fields`."
                )
            self._columns = [ID]
        self.total = sum(1 for _ in self._rows())
        self.ignored = self._saver().ignored

    def _saver(self, tick: Callable[[], None] = lambda: None) -> RowSaver:
        c, records = self._c, self.ctx.records
        whole = self._table is not None
        return RowSaver(
            self.ctx,
            self.kind,
            self.collection,
            self._columns,
            match_on=c["match_on"] or (),
            mapping=c["columns"] if whole else self._goes(),
            optional=c["optional_columns"] or (),
            value_maps=c["value_maps"] if whole else None,
            values=self._values,
            parent_id=c["inside"] or self._parent(records),
            # A table's ids name records of the collection saved in only. With no
            # table, the ids are the run's own records, which may be of several.
            collections=()
            if whole or c["collection"]
            else [r.dataset_id for r in records],
            if_exists=c["if_exists"],
            file_ref=self._ref if self._gets_files else None,
            add_files=not whole,
            tick=tick,
        )

    def _parent(self, records: list) -> str:
        """The record new ones go in: the run's, when it is about one record of
        the kind they belong inside."""
        above = self.ctx.get_schema(self.kind).parent_id
        if above is None or len(records) != 1 or records[0].schema_id != above:
            return ""
        return "" if "parent_record_id" in self._columns else str(records[0].id)

    # -- files without a table --------------------------------------------------

    def _goes(self) -> dict[str, str] | None:
        if self.unit == "row":
            return None
        return {c: self._c["file_field"] if c == _FILE else c for c in self._columns}

    def _plan_files(self) -> None:
        """One row per file this step takes. A file of a type it doesn't take
        (its field's accepted types, or the ending of its pattern) is passed
        over: in a drop of several types, each Save takes its own."""
        c = self._c
        fields = {f.name: f for f in self.ctx.schema_fields(self.kind)}
        f = fields.get(c["file_field"] or "")
        if f is None or f.dtype not in ("file", "file_list"):
            raise ValidationError(
                "Say which file field of the record the files go in (file_field)."
            )
        pattern, match_on = c["filename_pattern"], c["match_on"] or []
        if c["if_exists"] != ADD_NEW and (not pattern or len(match_on) != 1):
            raise ValidationError(
                "To match files to records, say which field to match by (match_on) "
                "and which part of the file name holds it (filename_pattern)."
            )
        pat = compile_pattern(pattern) if pattern else None
        takes = [
            exts
            for exts in (
                accepted_extensions((f.restrictions or {}).get("accept")),
                pattern_extensions(pattern) if pattern else set(),
            )
            if exts
        ]
        key = match_on[0] if match_on and pat is not None else None
        self._columns = [_FILE, *([key] if key else [])]
        keys: dict[str, str | None] = {}
        for rel in sorted(self._files):
            name = PurePosixPath(rel).name
            if any(extension_of(name) not in exts for exts in takes):
                self._passed += 1
                continue
            keys[rel] = key_of(pat, name) if pat is not None else None
        times = Counter(keys.values())
        self._by_file: list[dict[str, Any]] = []
        for rel, value in keys.items():
            name = PurePosixPath(rel).name
            if c["if_exists"] != ADD_NEW and value is None:
                self._left.skip(name, f"no name matched `{pattern}`")
            elif c["if_exists"] != ADD_NEW and times[value] > 1:
                self._left.skip(name, "another file has the same key")
            else:
                self._by_file.append(
                    {NAME: name, _FILE: rel, **({key: value} if key else {})}
                )

    # -- rows ---------------------------------------------------------------------

    def _rows(self) -> Iterator[Mapping[str, Any]]:
        if self._table is not None:
            with self._table.open(encoding="utf-8", newline="") as f:
                for row in csv_dicts(f):
                    for c in self._numbers:  # 12.0, as a table with blanks has 12
                        row[c] = (row[c] or "").removesuffix(".0")
                    yield row
        elif self.unit == "file":
            yield from self._by_file
        else:
            yield from ({ID: str(r.id)} for r in self.ctx.records)

    def _ref(self, cell: str) -> dict[str, Any]:
        ref = self._refs.get(cell)
        if ref is None:
            raise ValueError(f"'{cell}' isn't one of the files this step gets")
        return ref

    def keep_files(self) -> None:
        """Store the files the rows name: only those."""
        saver = self._saver()
        named = chain.from_iterable(saver.files_of(r) for r in self._rows())
        for rel in dict.fromkeys(named):
            sha = self._files.get(rel)
            if sha is None:
                continue  # said of its row, when it is saved
            kept = self.ctx.keep_file(
                sha, PurePosixPath(rel).name, self.collection, self._path
            )
            self._refs[rel] = kept.to_dict()

    def save(self, tick: Callable[[], None]) -> dict[str, Any]:
        """Save the rows and say what became of them, as the step's outputs."""
        out = self._saver(tick).save(self._rows(), self._left)
        said: dict[str, Any] = {
            "created": out.created,
            "updated": out.updated,
            "unchanged": out.unchanged,
            "skipped": out.skipped,
            "not_for_step": self._passed,
            "unit": self.unit,
            "not_saved": out.reasons.to_list(),
            "records_saved": out.records_saved,
        }
        why = not_saved.summary(said)
        return {**said, "warnings": [why] if why else []}


# -- the key in a file's name --------------------------------------------------------


def compile_pattern(pattern: str) -> Pattern:
    """The pattern that takes a key out of a file name (one group), or
    ValidationError saying what is wrong with it."""
    try:
        pat = compiled(pattern)
    except re.error as e:
        raise ValidationError(f"'{pattern}' isn't a pattern: {e}") from None
    if pat.groups < 1:
        raise ValidationError(
            f"'{pattern}' has no group: put the part that holds the key in "
            "brackets, e.g. (\\d+)."
        )
    return pat


def key_of(pat: Pattern, filename: str) -> str | None:
    """The key a file's name holds, as a record's field is compared ("01" as
    "1"); None when the pattern doesn't match."""
    found = pat.search(filename)
    if found is None or found.group(1) is None:
        return None
    try:
        return str(int(found.group(1)))
    except ValueError:
        return str(found.group(1))


def preview_files(
    ctx: WorkflowContext,
    names: Iterable[str],
    *,
    kind: str,
    collection: str,
    match_on: str,
    pattern: str,
    parent_id: str,
) -> list[dict[str, Any]]:
    """For files of these names, the key each holds and the record it would go
    to (None: a new one, or none when the pattern doesn't match)."""
    from civex.domain.coerce import coerce_cell

    pat = compile_pattern(pattern)
    dtype = next((f.dtype for f in ctx.schema_fields(kind) if f.name == match_on), "")
    keys: dict[str, tuple[str, Any] | None] = {}
    for name in names:
        key = key_of(pat, name)
        try:
            keys[name] = None if key is None else (key, coerce_cell(key, dtype))
        except ValueError:
            keys[name] = (key or "", None)
    asked = [[k[1]] for k in keys.values() if k is not None and k[1] is not None]
    found = (
        found_by_key(ctx, collection, kind, parent_id, [match_on], asked)
        if asked
        else {}
    )
    held = {str(r.data.get(match_on)): r for rs in found.values() for r in rs}
    out = []
    for name, k in keys.items():
        record = held.get(str(k[1])) if k is not None else None
        out.append(
            {
                "name": name,
                "key": k[0] if k is not None else None,
                "record_id": str(record.id) if record else None,
                "record_name": record.natural_name if record else None,
            }
        )
    return out
