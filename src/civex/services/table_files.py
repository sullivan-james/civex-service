"""Putting a table on disk, in any of `civex.domain.tables.FORMATS`, one page of
rows at a time so a large export never holds its rows in memory; and reading a
csv civex or a step wrote back, a row at a time (`csv_rows`, the one reader)."""

from __future__ import annotations

import csv
import json
import re
from itertools import zip_longest
from pathlib import Path
from typing import Any, Collection, Iterable, Iterator

from civex.domain import tables
from civex.domain.exceptions import ValidationError

#: The most characters one cell of a csv may hold. Python's own limit (131,072)
#: is less than a long text or the outline of an area can be; a cell is held in
#: memory whole, so there is one: a quote that is never closed would otherwise
#: read the rest of the file as one cell.
MAX_CELL_CHARS = 10_000_000

# openpyxl refuses these control characters in a cell.
_ILLEGAL_XLSX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def csv_rows(lines: Iterable[str]) -> Iterator[list[str]]:
    """The rows of a csv, its header first; a blank line is an empty row.
    ValidationError, in words a person can read, for one that can't be read."""
    csv.field_size_limit(MAX_CELL_CHARS)  # the process's: only this reads csv
    reader = csv.reader(lines)
    try:
        yield from reader
    except csv.Error as e:
        at = f"line {reader.line_num:,} of the table"
        raise ValidationError(
            f"A cell in {at} is over {MAX_CELL_CHARS:,} characters, the most one "
            "can hold: keep long content in a file"
            if "field limit" in str(e)
            else f"The table can't be read as a csv: see {at}"
        ) from None


def csv_dicts(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    """The rows of a csv by column; None for a cell a short line lacks."""
    rows = csv_rows(lines)
    head = next(rows, [])
    for row in rows:
        if row:
            yield dict(zip_longest(head, row[: len(head)]))


def write_table(
    dest: Path,
    fmt: str,
    columns: list[str],
    batches: Iterable[list[dict[str, Any]]],
    sheet: str = "Sheet",
    points: Collection[str] = (),
    newline: str = "\r\n",
) -> int:
    """Write the rows to `dest` in `fmt`; returns how many rows were written. A
    row is a dict keyed by column; a value it lacks is blank. In a text or
    spreadsheet format each column in `points` (a location) is followed by
    `<column>_lat` and `<column>_lon`; json and jsonl keep the GeoJSON alone.
    csv and tsv lines end in `newline` (RFC 4180's CRLF unless asked)."""
    tables.check_format(fmt)
    if points and fmt not in ("json", "jsonl"):
        columns, batches = _split_points(columns, batches, points)
    if fmt in tables.TEXT_FORMATS:
        return _write_delimited(dest, fmt, columns, batches, newline)
    if fmt == "xlsx":
        return _write_xlsx(dest, columns, batches, sheet)
    return _write_json(dest, fmt, batches)


def _split_points(
    columns: list[str],
    batches: Iterable[list[dict[str, Any]]],
    points: Collection[str],
) -> tuple[list[str], Iterable[list[dict[str, Any]]]]:
    wanted = [c for c in columns if c in points]
    out = tables.point_columns(columns, wanted)
    added = set(out) - set(columns)

    def rows() -> Iterable[list[dict[str, Any]]]:
        for batch in batches:
            yield [
                {
                    **row,
                    **{
                        c + part: v
                        for c in wanted
                        for part, v in zip(
                            tables.POINT_PARTS, tables.point_parts(row.get(c))
                        )
                        if c + part in added
                    },
                }
                for row in batch
            ]

    return out, rows()


def _write_delimited(
    dest: Path,
    fmt: str,
    columns: list[str],
    batches: Iterable[list[dict[str, Any]]],
    newline: str,
) -> int:
    count = 0
    with dest.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(
            out, delimiter="\t" if fmt == "tsv" else ",", lineterminator=newline
        )
        writer.writerow(columns)
        for rows in batches:
            for row in rows:
                writer.writerow([tables.cell(row.get(c), fmt) for c in columns])
                count += 1
    return count


def _write_json(dest: Path, fmt: str, batches: Iterable[list[dict[str, Any]]]) -> int:
    """`json`: one array (2-space indent); `jsonl`: one object per line."""
    count = 0
    with dest.open("w", encoding="utf-8", newline="") as out:
        for rows in batches:
            for row in rows:
                body = json.dumps(
                    tables.nest(row), default=str, indent=None if fmt == "jsonl" else 2
                )
                if fmt == "jsonl":
                    out.write(body + "\n")
                else:
                    out.write("[\n" if count == 0 else ",\n")
                    out.write("  " + body.replace("\n", "\n  "))
                count += 1
        if fmt == "json":
            out.write("[]" if count == 0 else "\n]")
    return count


def _write_xlsx(
    dest: Path,
    columns: list[str],
    batches: Iterable[list[dict[str, Any]]],
    sheet: str,
) -> int:
    from openpyxl import Workbook

    book = Workbook(write_only=True)
    ws = book.create_sheet(tables.sheet_name(sheet))
    ws.freeze_panes = "A2"
    ws.append(columns)
    count = 0
    for rows in batches:
        for row in rows:
            ws.append([_xlsx_value(row.get(c)) for c in columns])
            count += 1
    book.save(dest)
    return count


def _xlsx_value(value: Any) -> Any:
    value = tables.cell(value, "xlsx")
    if isinstance(value, str):
        return _ILLEGAL_XLSX.sub("", value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)
