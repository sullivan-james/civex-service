"""What the person changed in an import's preview, done by the import too.

`spec.edits` holds new values by record, named so that both the preview and
the run know which it is, though their ids differ: `file:<path>` (the record a
file made), `above:<kind>:<key>` (one its folders name), `link:<field>:<name>`
(one made for a reference) or `there:<id>` (one that was there before). A value
that is another record the import makes is `{"made": <its name>}`.

A run gives a new record what its path doesn't (so a required field is there
from the start), and when every file is in, sets the rest as an edit would.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from civex.domain import file_import as fi
from civex.domain.exceptions import CivexError
from civex.services.file_import_levels import Levels, Links
from civex.services.file_import_runs import SAVED, FileRow

if TYPE_CHECKING:
    from civex.services.file_import_service import FileImportService

PAGE = 500


def saved_rows(rows: Any) -> Iterator[list[FileRow]]:
    after = ""
    while page := rows.page(sorted(SAVED), after=after, limit=PAGE):
        yield page
        after = page[-1].path


def names_of(
    svc: FileImportService, spec: fi.FileImportSpec, rows: Any
) -> Iterator[tuple[str, str]]:
    """Each record a run made or filled, by what edits call it: a record that
    folders name first by that, then by its files."""
    ctx, sorts = svc._ctx, svc._sorts(spec)
    yield from (
        (fi.link_name(field, name), rid) for field, name, rid in Links(ctx, spec).made()
    )
    for page in saved_rows(rows):
        by_sort: dict[int, tuple[Any, list[FileRow]]] = {}
        for row in page:
            if hit := svc._read(sorts, row.path):
                by_sort.setdefault(id(hit[0]), (hit[0], []))[1].append(row)
        for sort, some in by_sort.values():
            levels = Levels(ctx, svc._wctx(), sort.spec, own=sort.folder)
            values = [r.values or {} for r in some]
            levels.look(values)
            for v in values:
                for kind in levels.kinds:
                    key = levels.key(kind, v)
                    if rid := levels.found(kind, key):
                        yield fi.above_name(kind, key), rid
        for row in page:
            if row.record_id:
                yield fi.file_name(row.path), row.record_id


def apply(svc: FileImportService, spec: fi.FileImportSpec, rows: Any) -> list[str]:
    """Set what the person changed in the preview; what couldn't be, and why."""
    if not spec.edits:
        return []
    wanted = {*spec.edits, *(n for v in spec.edits.values() for n in _made_in(v))}
    ids = {n: rid for n, rid in names_of(svc, spec, rows) if n in wanted}
    wctx, failed = svc._wctx(), []
    for name, values in spec.edits.items():
        rid = name[len(fi.THERE) :] if name.startswith(fi.THERE) else ids.get(name)
        if rid is None:  # its file wasn't brought in
            continue
        try:
            wctx.patch_record(rid, {f: _as_ids(v, ids) for f, v in values.items()})
        except CivexError as e:
            failed.append(f"{', '.join(values)}: {e}")
    return failed


def _made_in(value: Any) -> Iterator[str]:
    if isinstance(value, Mapping):
        if isinstance(value.get("made"), str):
            yield value["made"]
        else:
            for v in value.values():
                yield from _made_in(v)
    elif isinstance(value, list):
        for v in value:
            yield from _made_in(v)


def _as_ids(value: Any, ids: Mapping[str, str]) -> Any:
    if isinstance(value, Mapping) and isinstance(value.get("made"), str):
        return ids.get(value["made"])
    if isinstance(value, list):
        return [x for v in value if (x := _as_ids(v, ids)) is not None]
    return value
