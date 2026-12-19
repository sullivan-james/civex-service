"""Saving a table's rows as records: the rows half of `civex.save_records`.

With `if_exists: add_new`, or no key, every row makes a new record (a pure
insert). With `skip`, a row whose record exists is left alone (and named). With a key (the
fields named in *Match rows by*, else the kind's first unique key), a row is
the same record as one already inside the same record (or at the top of the
collection) whose key fields hold the row's values, compared the way a unique
key compares them (`RecordRepository.find_key_match`'s typed equality: 12 is
12.0, "12" is not 12). A matched record gets only the row's fields
(`patch_record`: nothing is written when they already hold those values), so
running the same table again changes nothing, leaves no history and starts
no workflows. A row with a blank key, a row repeating an earlier row's key,
and a row matching more than one record are skipped and named, never
guessed at.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from civex.domain.exceptions import CivexError, ValidationError
from civex.workflows.builtins._host import context_dataset_name, schema_dict
from civex.workflows.workflow_context import WorkflowContext

from civex.domain.table_import import coerce_cell
from civex.domain.uniqueness import UNIQUE_DTYPES, is_blank
from civex.workflows.builtins._refusals import GONE, refused
from civex.workflows.not_saved import NotSaved

log = logging.getLogger(__name__)


_SHOWN_REASONS = 3


def skipped_summary(rows: list[str]) -> str:
    """The rows a save left out, in one line: how many, and the first reasons,
    each once with how many rows it covers ("Skipped 4 rows: Field 'annotation':
    'no' must be one of: Y, M, N (rows 1-4)")."""
    by_reason: dict[str, list[str]] = {}
    for text in rows:
        number, _, reason = text.partition(": ")
        by_reason.setdefault(reason or text, []).append(
            number.removeprefix("Row ").strip()
        )
    parts = []
    for reason, numbers in list(by_reason.items())[:_SHOWN_REASONS]:
        where = (
            f"row {numbers[0]}"
            if len(numbers) == 1
            else f"rows {numbers[0]}-{numbers[-1]}"
            if _consecutive(numbers)
            else f"{len(numbers)} rows, first {numbers[0]}"
        )
        parts.append(f"{reason} ({where})")
    more = len(by_reason) - _SHOWN_REASONS
    n = len(rows)
    return (
        f"Skipped {n} row{'' if n == 1 else 's'}: "
        + "; ".join(parts)
        + (f"; and {more} more reason{'' if more == 1 else 's'}" if more > 0 else "")
    )


def _consecutive(numbers: list[str]) -> bool:
    try:
        ns = [int(x) for x in numbers]
    except ValueError:
        return False
    return ns == list(range(ns[0], ns[0] + len(ns)))


#: The types a row can be matched by: those a unique key can be made of, and
#: long text, compared whole.
_MATCHABLE = UNIQUE_DTYPES | {"longtext"}

#: Rows named in `skipped_rows` at most; the count stays exact.
MAX_NAMED = 200


@dataclass
class Outcome:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    skipped_rows: list[str] = field(default_factory=list)
    records_saved: list[dict[str, str]] = field(default_factory=list)
    reasons: NotSaved = field(default_factory=NotSaved)

    def skip(self, why: str) -> None:
        self.skipped += 1
        if len(self.skipped_rows) < MAX_NAMED:
            self.skipped_rows.append(why)
        self.reasons.add_row(why)

    def named(self, record_id: str, action: str) -> None:
        if len(self.records_saved) < MAX_NAMED:
            self.records_saved.append({"id": record_id, "action": action})

    def outputs(self) -> dict[str, Any]:
        return {
            "created": self.created,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "skipped_rows": self.skipped_rows,
            "not_saved": self.reasons.to_list(),
            "records_saved": self.records_saved,
        }


def match_key(
    ctx: WorkflowContext, schema_name: str, match_on: list[str]
) -> dict[str, str]:
    """The fields rows are matched by, with their types: `match_on` when given
    (each must be a field of the kind's own, of a type that compares as one
    value), else the kind's first unique key, else none (every row makes a
    new record)."""
    schema = schema_dict(ctx, schema_name)
    own = {
        f["name"]: f
        for f in schema.get("fields", [])
        if f.get("schema_id") == schema["id"]
    }
    if not match_on:
        by_id = {f["id"]: name for name, f in own.items()}
        for key in schema.get("unique_keys") or []:
            if all(i in by_id for i in key):
                names = [by_id[i] for i in key]
                log.info(
                    "Matching rows by %s, the unique key of '%s'",
                    ", ".join(names),
                    schema_name,
                )
                return {n: own[n]["dtype"] for n in names}
        return {}
    key = list(dict.fromkeys(match_on))
    for name in key:
        f = own.get(name)
        if f is None:
            inherited = any(x["name"] == name for x in schema.get("fields", []))
            raise ValueError(
                f"Can't match rows by '{name}': "
                + (
                    f"it belongs to the record above a '{schema_name}', not to "
                    f"the '{schema_name}' itself"
                    if inherited
                    else f"'{schema_name}' has no such field"
                )
            )
        if f["dtype"] not in _MATCHABLE:
            raise ValueError(
                f"Can't match rows by '{name}': a {f['dtype']} field can't be "
                "compared as one value"
            )
    return {n: own[n]["dtype"] for n in key}


def _plain(value: Any) -> Any:
    return value.item() if hasattr(value, "item") else value


def _row_data(
    row: Any, columns: list[str], mapping: dict[str, str], as_written: bool = False
) -> dict:
    import pandas as pd

    if mapping:
        raw = {
            schema_field: row[column]
            for column, schema_field in mapping.items()
            if column in row
        }
    else:
        raw = {column: row[column] for column in columns}
    return {
        k: _plain(v)
        for k, v in raw.items()
        if not pd.isna(v) and not (as_written and is_blank(v))
    }


#: Types whose values are text: a number a table gives for one is written,
#: and matched, as its text ("12", never 12.0), so it compares with the text
#: stored (and PostgreSQL never casts stored text to a number).
_TEXT = frozenset({"string", "enum", "url", "longtext", "date", "datetime"})


def _as_text(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _same(value: Any) -> Any:
    """A key value as a unique key compares it: numbers by value (12 and
    12.0 are one), a boolean apart from the numbers 1 and 0."""
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        return ("number", float(value))
    return ("text", value)


def _said(key: dict[str, str], values: list[Any]) -> str:
    return ", ".join(f"{k} {v!r}" for k, v in zip(key, values))


#: Existing records asked for in one question; a longer batch is asked in parts.
_LOOKUP = 200
#: Records one answer holds at most; a longer answer is read in pages.
_PAGE = 1000


def found_by_key(
    ctx: WorkflowContext,
    dataset: str,
    schema_name: str,
    parent_id: str,
    key: dict[str, str],
    batch: list[list[Any]],
) -> dict[tuple, list[dict[str, Any]]]:
    """The records already in the rows' place holding any of the key values in
    `batch`, grouped by the key they hold, as a unique key compares them.
    Asked a batch at a time with the explorer's typed filter (`filter_tree`),
    never a row at a time: one question for a few hundred rows."""
    names = list(key)
    found: dict[tuple, list[dict[str, Any]]] = {}
    for at in range(0, len(batch), _LOOKUP):
        part = batch[at : at + _LOOKUP]
        if len(names) == 1:
            tree: dict[str, Any] = {
                "and": [{"field": names[0], "op": "in", "value": [v[0] for v in part]}]
            }
        else:
            tree = {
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
        offset = 0
        while True:
            page = [
                r.to_dict()
                for r in ctx.find_records(
                    dataset,
                    schema_name=schema_name,
                    parent_record_id=parent_id,
                    filter_tree=tree,
                    limit=_PAGE,
                    offset=offset,
                )
            ]
            for record in page:
                data = record.get("data", {})
                marker = tuple(_same(data.get(n)) for n in names)
                found.setdefault(marker, []).append(record)
            if len(page) < _PAGE:
                break
            offset += _PAGE
    return found


def save_rows(
    ctx: WorkflowContext,
    df: Any,
    *,
    schema_name: str,
    dataset: str,
    match_on: list[str],
    mapping: dict[str, str],
    parent_record_id: str,
    if_exists: str = "update",
    as_written: bool = False,
    first_row: int = 1,
    earlier: Any = None,
    optional: list[str] | None = None,
    value_maps: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save the rows. `as_written`: the cells are text as a spreadsheet shows
    them, so blanks are left out and each cell becomes the value its field
    holds (`coerce_cell`), a row with a cell that can't be one is skipped and
    named. `first_row` numbers the rows in what is said about them (a part of
    a table read later starts higher), and `earlier` is the rows before them
    (same columns), whose keys count when a repeated one is looked for: a table
    saved in parts skips a repeated key the way one saved whole does."""
    dataset_name = dataset or context_dataset_name(ctx)
    schema = schema_dict(ctx, schema_name)
    key = {} if if_exists == "add_new" else match_key(ctx, schema_name, match_on)
    # A kind with no parent is at the top of its collection: there is no
    # record to match within or save inside.
    if parent_record_id or schema.get("parent_id"):
        parent_id = parent_record_id or str(ctx.get_context_record().id)
    else:
        parent_id = ""
    types = {f["name"]: f["dtype"] for f in schema.get("fields", []) if "dtype" in f}
    columns = list(df.columns)
    # A column the mapping names, or a key's column, that is not in the table
    # fails by name unless it is marked optional.
    inverse = {f: c for c, f in mapping.items()}
    expected = [*mapping, *(inverse.get(k, k) for k in key if mapping)]
    absent = [
        c
        for c in dict.fromkeys(expected)
        if c not in columns and c not in (optional or [])
    ]
    if absent:
        raise ValidationError(
            f"The table has no column {', '.join(repr(c) for c in absent)}: "
            "mark it optional, or fix its name."
        )
    log.debug(
        "Saving %d rows → collection '%s', kind '%s'%s",
        len(df),
        dataset_name,
        schema_name,
        f", matched by {', '.join(key)}" if key else " (each a new record)",
    )

    choices = {
        f["name"]: f.get("restrictions", {}).get("choices")
        for f in schema.get("fields", [])
    }

    def _matched(data: dict[str, Any]) -> list[str]:
        """`value_maps`: each mapped column's text turned into the value a field
        allows (matching ignores case and spaces), before anything is checked. A
        value that still doesn't fit is handled as the map's `other`: keep it,
        leave the field empty, skip the row, or stop with an error."""
        wrong: list[str] = []
        for column, spec in (value_maps or {}).items():
            field = mapping.get(column, column) if mapping else column
            if field not in data:
                continue
            allowed = choices.get(field)
            table = {
                str(k).strip().casefold(): v
                for k, v in (spec.get("values") or {}).items()
            }
            raw = data[field]
            norm = str(raw).strip().casefold()
            value = table.get(norm, raw)
            fits = value in allowed if allowed else norm in table
            if fits or (not allowed and norm not in table and not spec.get("other")):
                data[field] = value
                continue
            other = spec.get("other") or ("fail" if allowed else "keep")
            if other == "keep" and not allowed:
                data[field] = value
            elif other == "empty":
                del data[field]
            elif other == "skip_row":
                wrong.append(f"{field}: '{raw}' is not one of the values it takes")
            elif other == "fail":
                raise ValidationError(
                    f"{column}: '{raw}' is not one of "
                    f"{', '.join(map(str, allowed or []))}: match it to one, or say "
                    "what to do with other values."
                )
        return wrong

    def _clean(row: Any) -> tuple[dict[str, Any], list[str]]:
        """The row's values for its fields, and what is wrong with any."""
        data = _row_data(row, columns, mapping, as_written)
        wrong: list[str] = _matched(data)
        for name in list(data):
            cell = data[name]
            if not as_written and not isinstance(cell, str):
                continue
            dtype = types.get(name, "string")
            if not as_written and dtype in ("string", "longtext", "url", "enum"):
                continue
            if not as_written and not cell.strip():
                del data[name]  # a blank text cell holds no number or date
                continue
            try:
                data[name] = coerce_cell(cell, dtype)
            except ValueError as e:
                wrong.append(f"{name}: {e}")
        for name, dtype in key.items():
            if dtype in _TEXT and name in data:
                data[name] = _as_text(data[name])
        return data, wrong

    seen: dict[tuple, int] = {}
    if earlier is not None and key:
        for at, (_, row) in enumerate(earlier.iterrows()):
            data, wrong = _clean(row)
            values = [data.get(name) for name in key]
            if wrong or any(is_blank(v) for v in values):
                continue
            seen.setdefault(
                tuple(_same(v) for v in values), first_row - len(earlier) + at
            )

    prepared: list[tuple[int, dict[str, Any], list[str]]] = []
    for at, (_, row) in enumerate(df.iterrows()):
        data, wrong = _clean(row)
        prepared.append((first_row + at, data, wrong))
    existing: dict[tuple, list[dict[str, Any]]] = {}
    if key:
        ask: dict[tuple, list[Any]] = {}
        for _, data, wrong in prepared:
            values = [data.get(name) for name in key]
            if not wrong and not any(is_blank(v) for v in values):
                marker = tuple(_same(v) for v in values)
                if marker not in seen:
                    ask.setdefault(marker, values)
        if ask:
            existing = found_by_key(
                ctx, dataset_name, schema_name, parent_id, key, list(ask.values())
            )

    out = Outcome()
    for number, data, wrong in prepared:
        try:
            if wrong:
                out.skip(f"Row {number}: {'; '.join(wrong)}")
                continue
            if as_written and not data:
                continue  # a row with nothing in it is not a record
            if not key:
                made = ctx.create_record(dataset_name, schema_name, data, parent_id)
                out.created += 1
                out.named(str(made.id), "created")
                continue
            values = [data.get(name) for name in key]
            blank = [name for name, v in zip(key, values) if is_blank(v)]
            if blank:
                out.skip(f"Row {number}: no {', '.join(blank)} to match it by")
                continue
            marker = tuple(_same(v) for v in values)
            if marker in seen:
                out.skip(
                    f"Row {number}: {_said(key, values)} is also row "
                    f"{seen[marker]}, which was saved"
                )
                continue
            seen[marker] = number
            found = existing.get(marker, [])
            if len(found) > 1:
                out.skip(
                    f"Row {number}: several records already have {_said(key, values)}"
                )
                continue
            if not found:
                made = ctx.create_record(dataset_name, schema_name, data, parent_id)
                out.created += 1
                out.named(str(made.id), "created")
                continue
            if if_exists == "skip":
                out.skip(
                    f"Row {number}: a record with {_said(key, values)} already "
                    "exists, left as it is"
                )
                continue
            before = found[0]
            after = ctx.patch_record(before["id"], data).to_dict()
            if after.get("updated_at") == before.get("updated_at"):
                out.unchanged += 1
                out.named(str(before["id"]), "unchanged")
            else:
                out.updated += 1
                out.named(str(before["id"]), "updated")
        except CivexError as e:
            # GONE too: a matched record can be deleted between finding and
            # saving it (another step, a person); the row is skipped like any
            # refused one rather than ending the run.
            if not refused(e, GONE):
                raise
            log.debug("  ✗ skipped row %d: %s", number, e)
            out.skip(f"Row {number}: {e}")
    log.info(
        "%s %s: %d added, %d changed, %d unchanged",
        "Saved" if out.created or out.updated else "Saved no",
        schema_name,
        out.created,
        out.updated,
        out.unchanged,
    )
    if out.skipped_rows:
        log.warning("%s", skipped_summary(out.skipped_rows))
    return out.outputs()
