"""Putting a table on disk, in any of `civex.domain.tables.FORMATS`, one page of
rows at a time so a large export never holds its rows in memory."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Collection, Iterable

from civex.domain import tables

# openpyxl refuses these control characters in a cell.
_ILLEGAL_XLSX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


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
