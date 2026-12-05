"""A file plan kept on disk: `FileAccessService.plan_whole`.

`FileAccessService._plan` lays files out in memory: every record holding a
file, its chain of records above, every file and every path at once. That is
right for a selection a person picks, and wrong for a release of millions of
records and hundreds of thousands of files (a deposit). This module lays out
the same plan with the same rules (`folder_segments`, `file_names_in_folder`,
the order and the paths a table cites) from a record source read a page at a
time, keeping every intermediate in a scratch SQLite file: what is held in
memory is a page of records and SQLite's fixed page cache, whatever the
number of records or files.

The plan it gives is a `FilePlan` whose `items` and `paths` read from that
file (`SpilledItems`, `SpilledPaths`); `close` removes it.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import weakref
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any, overload

from civex.domain.dtos import FileRef
from civex.domain.file_access import (
    LAYOUT_FLAT,
    LAYOUT_GROUPED,
    FileItem,
    _tagged,
    file_names_in_folder,
    safe_segment,
)

_PAGE = 500  # records read at a time
_ROWS = 2000  # rows moved between SQLite and Python at a time
_CACHE_KIB = 8 * 1024  # SQLite's page cache: a fixed 8 MiB

_SCHEMA = """
PRAGMA journal_mode=OFF;
PRAGMA synchronous=OFF;
PRAGMA temp_store=FILE;
PRAGMA cache_size=-{cache};
-- Every record (or collection, "dataset:<id>") that names a folder, as the
-- last registration left it (as `_plan`'s dicts do).
CREATE TABLE nodes (
    key TEXT PRIMARY KEY,
    parent TEXT,      -- the node above in the chain (NULL at the top)
    ds_parent TEXT,   -- at the top of a chain: its collection's key
    plain TEXT NOT NULL,
    slot TEXT NOT NULL,
    seg TEXT
);
CREATE TABLE ds_nodes (key TEXT PRIMARY KEY, plain TEXT NOT NULL, slot TEXT NOT NULL);
CREATE TABLE folders (key TEXT PRIMARY KEY, path TEXT NOT NULL);
-- Every file value, in the order `_plan` meets them.
CREATE TABLE entries (
    ord INTEGER PRIMARY KEY,
    rid TEXT NOT NULL,
    field TEXT NOT NULL,
    sha TEXT NOT NULL,
    fname TEXT NOT NULL,
    nkey TEXT NOT NULL,
    size INTEGER NOT NULL,
    rname TEXT NOT NULL,
    ds TEXT NOT NULL,
    base TEXT,        -- the node whose folder holds it (tree, grouped)
    kfold TEXT NOT NULL,
    loc TEXT NOT NULL,
    folder TEXT,
    name TEXT,
    path TEXT
);
CREATE TABLE items (
    rank INTEGER PRIMARY KEY,
    pathcf TEXT NOT NULL,
    ord INTEGER NOT NULL,
    path TEXT NOT NULL,
    sha TEXT NOT NULL,
    fname TEXT NOT NULL,
    size INTEGER NOT NULL,
    rid TEXT NOT NULL,
    rname TEXT NOT NULL,
    field TEXT NOT NULL,
    loc TEXT NOT NULL
);
"""


class Spill:
    """The scratch SQLite file a whole plan lives in."""

    def __init__(self, scratch: Path | None) -> None:
        fd, path = tempfile.mkstemp(prefix="civex-plan-", suffix=".db", dir=scratch)
        os.close(fd)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self._closer = weakref.finalize(self, _drop, self.db, path)
        self.db.executescript(_SCHEMA.format(cache=_CACHE_KIB))

    def close(self) -> None:
        self._closer()

    def rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()


def build(
    spill: Spill,
    holders: Iterable[list[Any]],
    *,
    layout: str,
    file_values: Callable[[list[Any]], list[tuple[Any, str, dict[str, Any]]]],
    trails: Callable[[list[Any]], dict[Any, list[Any]]],
    record_name: Callable[[Any], str],
    file_name: Callable[[dict[str, Any]], str],
    kind_folder: Callable[[Any], str],
) -> tuple[SpilledItems, SpilledPaths, int]:
    """Lay out the files of `holders` (pages of the records that hold them, in
    the plan's order) as `_plan` does for a whole selection with no base:
    returns the items (in path order), every value's paths and how many
    repeats were dropped."""
    flat = layout == LAYOUT_FLAT
    grouped = layout == LAYOUT_GROUPED
    db = spill.db
    ord_ = 0
    for page in holders:
        values = file_values(page)
        if not values:
            continue
        found = {} if flat else trails(list({r.id: r for r, _, _ in values}.values()))
        nodes: list[tuple[Any, ...]] = []
        ds_nodes: list[tuple[Any, ...]] = []
        entries: list[tuple[Any, ...]] = []
        for record, field_name, ref in values:
            chain = [*found.get(record.id, []), record]
            ds_key = f"dataset:{record.dataset_id}"
            if not flat:
                # Registered as `_plan` does: the collection, then each record
                # of the chain under the one before (grouped: not the holder).
                named = chain[:-1] if grouped else chain
                ds_plain = safe_segment(
                    (named[0].dataset_name if named else None)
                    or str(record.dataset_id)[:8],
                    ds_key[:8],
                )
                ds_nodes.append((ds_key, ds_plain, ds_plain.casefold()))
                above: str | None = None
                for i, node in enumerate(named):
                    rid = str(node.id)
                    plain = safe_segment(record_name(node), rid[:8])
                    nodes.append(
                        (
                            rid,
                            above,
                            ds_key if i == 0 else None,
                            plain,
                            plain.casefold(),
                        )
                    )
                    above = rid
                base = str(named[-1].id) if named else None
            else:
                base = None
            fname = file_name(ref)
            location = ref.get("location") or {}
            entries.append(
                (
                    ord_,
                    str(record.id),
                    field_name,
                    ref["sha256"],
                    fname,
                    safe_segment(fname, "file").casefold(),
                    int(ref.get("size") or 0),
                    record_name(record),
                    ds_key,
                    base,
                    kind_folder(record) if grouped else "",
                    json.dumps(location),
                )
            )
            ord_ += 1
        db.executemany(
            "INSERT OR REPLACE INTO ds_nodes (key, plain, slot) VALUES (?, ?, ?)",
            ds_nodes,
        )
        db.executemany(
            "INSERT OR REPLACE INTO nodes (key, parent, ds_parent, plain, slot) "
            "VALUES (?, ?, ?, ?, ?)",
            nodes,
        )
        db.executemany(
            "INSERT INTO entries (ord, rid, field, sha, fname, nkey, size, rname, ds, "
            "base, kfold, loc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            entries,
        )
    # Paths start with the collection's name when the files are in several.
    prefix = not flat and spill.rows("SELECT count(DISTINCT ds) FROM entries")[0][0] > 1
    if not flat:
        _segments(spill, prefix)
        _folders(spill, prefix, grouped)
    _names(spill, flat or grouped)
    dropped = spill.rows("SELECT count(*) FROM entries WHERE name IS NULL")[0][0]
    db.execute(
        """
        INSERT INTO items (pathcf, ord, path, sha, fname, size, rid, rname, field, loc)
        SELECT '', ord, path, sha, fname, size, rid, rname, field, loc
        FROM entries WHERE name IS NOT NULL ORDER BY ord
        """
    )
    _casefold_items(spill)
    db.executescript(
        """
        CREATE TABLE ranked AS
            SELECT pathcf, ord, path, sha, fname, size, rid, rname, field, loc
            FROM items ORDER BY pathcf, ord;
        DELETE FROM items;
        INSERT INTO items (pathcf, ord, path, sha, fname, size, rid, rname, field, loc)
            SELECT * FROM ranked;
        DROP TABLE ranked;
        CREATE INDEX items_pathcf ON items(pathcf);
        CREATE INDEX entries_value ON entries(rid, field, ord);
        """
    )
    db.commit()
    return SpilledItems(spill), SpilledPaths(spill), int(dropped)


def _segments(spill: Spill, prefix: bool) -> None:
    """Each node's folder name (`folder_segments`): plain, or tagged with its
    id when another node under the same parent has the same name."""
    db = spill.db
    if prefix:
        db.execute("UPDATE nodes SET parent = ds_parent WHERE parent IS NULL")
        db.execute(
            "INSERT OR REPLACE INTO nodes (key, parent, ds_parent, plain, slot) "
            "SELECT key, NULL, NULL, plain, slot FROM ds_nodes"
        )
    cur = db.execute(
        "SELECT key, plain, count(*) OVER (PARTITION BY parent, slot) FROM nodes"
    )
    while True:
        got = cur.fetchmany(_ROWS)
        if not got:
            break
        db.executemany(
            "UPDATE nodes SET seg = ? WHERE key = ?",
            [
                (plain if n == 1 else _tagged(plain, key[:8]), key)
                for key, plain, n in got
            ],
        )


def _folders(spill: Spill, prefix: bool, grouped: bool) -> None:
    """Every node's folder path, then each file's folder."""
    db = spill.db
    db.executescript(
        """
        CREATE INDEX nodes_parent ON nodes(parent);
        INSERT INTO folders (key, path)
        WITH RECURSIVE f(key, path) AS (
            SELECT key, seg FROM nodes WHERE parent IS NULL
            UNION ALL
            SELECT n.key, f.path || '/' || n.seg FROM nodes n JOIN f ON n.parent = f.key
        )
        SELECT key, path FROM f;
        """
    )
    # A holder at the top (grouped) is under its collection's folder, if any.
    base = "COALESCE(e.base, CASE WHEN ? THEN e.ds END)"
    db.execute(
        f"""
        UPDATE entries AS e SET folder = (
            SELECT CASE
                WHEN ? = 0 THEN COALESCE(f.path, '')
                WHEN COALESCE(f.path, '') = '' THEN e.kfold
                ELSE f.path || '/' || e.kfold
            END
            FROM (SELECT 1) LEFT JOIN folders f ON f.key = {base}
        )
        """,
        (1 if grouped else 0, 1 if prefix else 0),
    )


def _names(spill: Spill, shared: bool) -> None:
    """Each file's name in its folder (`file_names_in_folder`, a group of
    same-named files at a time), and its path; a repeat takes the path of
    the file kept before it in that folder."""
    db = spill.db
    db.execute("UPDATE entries SET folder = '' WHERE folder IS NULL")
    db.execute("CREATE INDEX entries_group ON entries(folder, nkey, ord)")
    cur = db.execute(
        "SELECT ord, folder, nkey, fname, sha, rname FROM entries ORDER BY folder, nkey, ord"
    )
    group: list[tuple[Any, ...]] = []
    out: list[tuple[Any, ...]] = []

    def flush() -> None:
        if not group:
            return
        names, _ = file_names_in_folder(
            [(g[3], g[4], g[5]) if shared else (g[3], g[4]) for g in group]
        )
        for g, name in zip(group, names):
            if name is not None:
                out.append((name, f"{g[1]}/{name}" if g[1] else name, g[0]))
        group.clear()

    pending = db.cursor()
    while True:
        got = cur.fetchmany(_ROWS)
        if not got:
            break
        for row in got:
            if group and (group[0][1], group[0][2]) != (row[1], row[2]):
                flush()
            group.append(row)
        if len(out) >= _ROWS:
            pending.executemany(
                "UPDATE entries SET name = ?, path = ? WHERE ord = ?", out
            )
            out.clear()
    flush()
    pending.executemany("UPDATE entries SET name = ?, path = ? WHERE ord = ?", out)
    db.execute("CREATE INDEX entries_kept ON entries(folder, sha, ord)")
    db.execute(
        """
        UPDATE entries AS e SET path = (
            SELECT k.path FROM entries k
            WHERE k.folder = e.folder AND k.sha = e.sha AND k.name IS NOT NULL
              AND k.ord < e.ord
            ORDER BY k.ord DESC LIMIT 1
        ) WHERE e.name IS NULL
        """
    )


def _casefold_items(spill: Spill) -> None:
    """Python's `casefold` of each path (SQLite's `lower` is ASCII only), the
    key items are ordered by, as `_plan` sorts them."""
    db = spill.db
    cur = db.execute("SELECT rank, path FROM items")
    while True:
        got = cur.fetchmany(_ROWS)
        if not got:
            break
        db.executemany(
            "UPDATE items SET pathcf = ? WHERE rank = ?",
            [(path.casefold(), rank) for rank, path in got],
        )


def _item(row: tuple[Any, ...]) -> FileItem:
    path, sha, fname, size, rid, rname, field, loc = row
    location = json.loads(loc)
    return FileItem(
        path=path,
        sha256=sha,
        filename=fname,
        size=size,
        record_id=rid,
        record_name=rname,
        field=field,
        volume=location.get("volume"),
        state=location.get("state") or "unknown",
        available=location.get("available") is True,
        reason=location.get("reason") or "",
        fix=location.get("fix") or "",
        sent=location.get("sent"),
    )


_ITEM_COLUMNS = "path, sha, fname, size, rid, rname, field, loc"


class SpilledItems(Sequence[FileItem]):
    """A whole plan's files in path order, read from its scratch file a page
    at a time."""

    def __init__(self, spill: Spill) -> None:
        self._spill = spill
        self._len: int | None = None

    def __len__(self) -> int:
        if self._len is None:
            self._len = int(self._spill.rows("SELECT count(*) FROM items")[0][0])
        return self._len

    @overload
    def __getitem__(self, i: int) -> FileItem: ...

    @overload
    def __getitem__(self, i: slice) -> list[FileItem]: ...

    def __getitem__(self, i: int | slice) -> FileItem | list[FileItem]:
        if isinstance(i, slice):
            start, stop, step = i.indices(len(self))
            if step != 1:
                return [self[n] for n in range(start, stop, step)]
            return [
                _item(r)
                for r in self._spill.rows(
                    f"SELECT {_ITEM_COLUMNS} FROM items WHERE rank > ? AND rank <= ? "
                    "ORDER BY rank",
                    (start, stop),
                )
            ]
        n = i + len(self) if i < 0 else i
        if not 0 <= n < len(self):
            raise IndexError(i)
        return _item(
            self._spill.rows(
                f"SELECT {_ITEM_COLUMNS} FROM items WHERE rank = ?", (n + 1,)
            )[0]
        )

    def __iter__(self) -> Iterator[FileItem]:
        last = 0
        while True:
            got = self._spill.rows(
                f"SELECT rank, {_ITEM_COLUMNS} FROM items WHERE rank > ? "
                "ORDER BY rank LIMIT ?",
                (last, _ROWS),
            )
            if not got:
                return
            last = got[-1][0]
            for row in got:
                yield _item(row[1:])

    def entries(self) -> SpilledEntries:
        """(path, blob) of each reachable file, in path order
        (`FileAccessService.zip_entries`)."""
        return SpilledEntries(self._spill)

    def close(self) -> None:
        """Remove the scratch file (the plan can't be read after)."""
        self._spill.close()

    def taken(self, folder: str, name: str) -> bool:
        """Whether a file or folder of the plan is called `name` (casefolded)
        in `folder`."""
        at = f"{folder}/{name}".casefold() if folder else name
        return bool(
            self._spill.rows(
                "SELECT 1 FROM items WHERE pathcf = ? OR "
                "(pathcf >= ? AND pathcf < ?) LIMIT 1",
                (at, at + "/", at + "0"),
            )
        )

    def mark_absent(self, why: Callable[[str], tuple[str, str]]) -> None:
        """Files still only on the server after a download: they can't be
        reached (`FileAccessService._absent_now`), with why and what to do."""
        db = self._spill.db
        got = self._spill.rows(
            "SELECT rank, sha, loc FROM items WHERE json_extract(loc, '$.state') = 'remote'"
        )
        changed = []
        for rank, sha, loc in got:
            location = json.loads(loc)
            reason, fix = why(sha)
            location.update(state="absent", available=False, reason=reason, fix=fix)
            changed.append((json.dumps(location), rank))
        with self._spill.lock:
            db.executemany("UPDATE items SET loc = ? WHERE rank = ?", changed)

    def bag_lines(self) -> Iterator[str]:
        """`<sha256>  <path>` for each reachable file, in that order (BagIt's
        manifest, as `sorted` would give it)."""
        with self._spill.lock:
            cur = self._spill.db.execute(
                "SELECT sha || '  ' || path AS line FROM items "
                "WHERE json_extract(loc, '$.available') = 1 ORDER BY line"
            )
            rows = cur.fetchmany(_ROWS)
        while rows:
            for (line,) in rows:
                yield line
            with self._spill.lock:
                rows = cur.fetchmany(_ROWS)


class SpilledEntries(Sequence[tuple[str, FileRef]]):
    """The reachable files of a whole plan as a zip's entries (path, blob),
    read from its scratch file."""

    def __init__(self, spill: Spill) -> None:
        self._spill = spill
        with spill.lock:
            spill.db.executescript(
                """
                DROP TABLE IF EXISTS reachable;
                CREATE TABLE reachable (n INTEGER PRIMARY KEY, rank INTEGER NOT NULL);
                INSERT INTO reachable (rank) SELECT rank FROM items
                    WHERE json_extract(loc, '$.available') = 1 ORDER BY rank;
                """
            )
        self._len = int(spill.rows("SELECT count(*) FROM reachable")[0][0])

    def __len__(self) -> int:
        return self._len

    def _between(self, start: int, stop: int) -> list[tuple[str, FileRef]]:
        return [
            (path, FileRef(sha256=sha, filename=fname, size=size))
            for path, sha, fname, size in self._spill.rows(
                "SELECT i.path, i.sha, i.fname, i.size FROM reachable r "
                "JOIN items i ON i.rank = r.rank WHERE r.n > ? AND r.n <= ? ORDER BY r.n",
                (start, stop),
            )
        ]

    @overload
    def __getitem__(self, i: int) -> tuple[str, FileRef]: ...

    @overload
    def __getitem__(self, i: slice) -> list[tuple[str, FileRef]]: ...

    def __getitem__(
        self, i: int | slice
    ) -> tuple[str, FileRef] | list[tuple[str, FileRef]]:
        if isinstance(i, slice):
            start, stop, step = i.indices(self._len)
            got = self._between(start, stop)
            return got if step == 1 else got[::step]
        n = i + self._len if i < 0 else i
        if not 0 <= n < self._len:
            raise IndexError(i)
        return self._between(n, n + 1)[0]

    def __iter__(self) -> Iterator[tuple[str, FileRef]]:
        return self.run(0, self._len)

    def run(self, start: int, stop: int) -> Iterator[tuple[str, FileRef]]:
        """Entries `start` to `stop` (as a slice), read a page at a time."""
        for at in range(start, stop, _ROWS):
            yield from self._between(at, min(at + _ROWS, stop))

    def size(self, start: int, stop: int) -> int:
        """The bytes of entries `start` to `stop` (as a slice)."""
        return int(
            self._spill.rows(
                "SELECT COALESCE(sum(i.size), 0) FROM reachable r "
                "JOIN items i ON i.rank = r.rank WHERE r.n > ? AND r.n <= ?",
                (start, stop),
            )[0][0]
        )


class SpilledPaths:
    """Where each record's file value is, as `FilePlan.paths` holds it:
    looked up in the scratch file."""

    def __init__(self, spill: Spill) -> None:
        self._spill = spill

    def get(self, key: tuple[str, str], default: Any = None) -> Any:
        got = self._spill.rows(
            "SELECT path FROM entries WHERE rid = ? AND field = ? ORDER BY ord", key
        )
        return [p for (p,) in got] if got else default

    def __len__(self) -> int:
        return int(
            self._spill.rows(
                "SELECT count(*) FROM (SELECT DISTINCT rid, field FROM entries)"
            )[0][0]
        )


def _drop(db: sqlite3.Connection, path: str) -> None:
    try:
        db.close()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
