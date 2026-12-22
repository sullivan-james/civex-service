"""A release's records as `FileAccessService` reads them.

`FileAccessService` reads records through a small set of `RecordService`
calls (`get_many`, `get`, `file_values`, `ancestor_trails`, `stream_records`,
`count_records`, `beneath`, `with_derived`). `FrozenRecords` answers the same
calls from a release's bundle (its `records.jsonl` and the schemas it was made
with), so the one path rule, plan, folder export, move and zip lay out a
release's files exactly as they lay out the live records': a release is just
another source of records. Where each file is comes from the release's own
pointer (`file_references.release_id`), stamped as the `location` a live
record's file value carries (`RecordService.locate_pointed`).

The records are copied once into a scratch SQLite file (`scratch`, else the
system's temporary folder) and read back from it as they are asked for, so
what is held in memory does not grow with the number of records: a release
of millions is read a page at a time. Files are never read here. `close`
removes the scratch file (`ReleaseService` does, when it is done with them).
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import uuid
import weakref
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any, Callable, Iterator

from civex.domain.file_types import FileTypeRule
from civex.domain import bundle as spec
from civex.domain import templating
from civex.domain.dtos import RecordDTO
from civex.domain.exceptions import NotFoundError
from civex.domain.query import RecordQuery

_NS = uuid.UUID("6f0e3c1a-9d4b-4f57-8a2e-1c7b5d9e0f31")
_FILE_DTYPES = ("file", "file_list")


_BATCH = 500  # ids asked of SQLite at a time (well under its variable limit)
_CACHE_KIB = 8 * 1024  # SQLite's page cache: a fixed 8 MiB


class FrozenRecords:
    def __init__(
        self,
        bundle: IO[bytes],
        locate: Callable[[set[str]], Callable[[str], dict[str, Any]]],
        scratch: Path | None = None,
    ) -> None:
        """`bundle`: the release's bundle, open for reading. `locate`: given
        some of the files cited (those of a page of records), where each is
        (`location`), from the release's own pointers. `scratch`: the folder
        the records are copied into."""
        fd, path = tempfile.mkstemp(prefix="civex-frozen-", suffix=".db", dir=scratch)
        os.close(fd)
        self._path = path
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._closer = weakref.finalize(self, _drop, self._db, path)
        self._db.executescript(
            f"""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            PRAGMA temp_store=FILE;
            PRAGMA cache_size=-{_CACHE_KIB};
            CREATE TABLE records (
                seq INTEGER PRIMARY KEY,
                id TEXT NOT NULL,
                parent TEXT,
                kind TEXT NOT NULL,
                holds INTEGER NOT NULL,
                line TEXT NOT NULL
            );
            """
        )
        self._locate = locate
        with zipfile.ZipFile(bundle) as zf:
            manifest = json.loads(zf.read(spec.MANIFEST))
            schemas = {s["name"]: s for s in manifest.get("schemas") or []}
            self._fields: dict[str, list[dict[str, Any]]] = {
                name: self._collect(schemas, name) for name in schemas
            }
            self._templates = {
                name: s.get("display_template") for name, s in schemas.items()
            }
            self._file_fields = {
                name: [f["name"] for f in fields if f.get("type") in _FILE_DTYPES]
                for name, fields in self._fields.items()
            }
            if spec.RECORDS in zf.namelist():
                # One pass, a line at a time, each record into the scratch
                # file. Where its files are is asked a page at a time, as
                # records are read back.
                rows: list[tuple[Any, ...]] = []
                with zf.open(spec.RECORDS) as f:
                    for raw in f:
                        if not raw.strip():
                            continue
                        line = json.loads(raw)
                        kind = str(line.get("schema") or "")
                        data = line.get("data") or {}
                        refs = spec.file_refs(
                            {k: data.get(k) for k in self._file_fields.get(kind, [])}
                        )
                        parent = line.get("parent")
                        rows.append(
                            (
                                str(uuid.UUID(str(line["id"]))),
                                str(uuid.UUID(str(parent))) if parent else None,
                                kind,
                                1 if refs else 0,
                                raw.decode("utf-8") if isinstance(raw, bytes) else raw,
                            )
                        )
                        if len(rows) >= _BATCH:
                            self._insert(rows)
                    self._insert(rows)
                self._db.executescript(
                    """
                    CREATE INDEX records_id ON records(id);
                    CREATE INDEX records_parent ON records(parent);
                    CREATE INDEX records_kind ON records(kind, seq);
                    """
                )
                self._db.commit()

    def _insert(self, rows: list[tuple[Any, ...]]) -> None:
        self._db.executemany(
            "INSERT INTO records (id, parent, kind, holds, line) VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        rows.clear()

    def close(self) -> None:
        """Remove the scratch copy of the records."""
        self._closer()

    def __enter__(self) -> "FrozenRecords":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _lines(self, sql: str, args: tuple[Any, ...] = ()) -> list[RecordDTO]:
        return self._decode([r[0] for r in self._rows(sql, args)])

    def _decode(self, lines: list[str]) -> list[RecordDTO]:
        """Records from their bundle lines, each file value stamped with where
        the file is (asked once for the page)."""
        parsed = [json.loads(line) for line in lines]
        cited = {
            r["sha256"] for p in parsed for r in spec.file_refs(p.get("data") or {})
        }
        where = self._locate(cited) if cited else (lambda sha: {})
        return [self._record(p, where) for p in parsed]

    def _by_ids(self, ids: list[str]) -> dict[str, RecordDTO]:
        """The records of these ids (missing ones left out), in no order."""
        found: dict[str, RecordDTO] = {}
        for at in range(0, len(ids), _BATCH):
            chunk = ids[at : at + _BATCH]
            marks = ",".join("?" * len(chunk))
            got = self._rows(
                f"SELECT line FROM records WHERE id IN ({marks}) ORDER BY seq",
                tuple(chunk),
            )
            for record in self._decode([line for (line,) in got]):
                found.setdefault(str(record.id), record)
        return found

    def _pages(
        self, where: str, args: tuple[Any, ...], page_size: int
    ) -> Iterator[list[RecordDTO]]:
        """Records matching `where`, in release order, a page at a time."""
        last = 0
        while True:
            got = self._rows(
                f"SELECT seq, line FROM records WHERE seq > ? AND ({where}) "
                "ORDER BY seq LIMIT ?",
                (last, *args, page_size),
            )
            if not got:
                return
            last = got[-1][0]
            yield self._decode([line for _, line in got])

    # -- what FileAccessService asks ------------------------------------------

    @property
    def ids(self) -> list[str]:
        return [r[0] for r in self._rows("SELECT id FROM records ORDER BY seq")]

    def holder_pages(self, size: int) -> Iterator[list[RecordDTO]]:
        """The records that hold a file, in release order, a page at a time
        (never a record without one)."""
        return self._pages("holds = 1", (), size)

    def file_fields(self, kind: str) -> list[str]:
        """The file fields of a kind as the release has it."""
        return list(self._file_fields.get(kind, []))

    def kinds(self) -> list[str]:
        """The kinds of record the release holds."""
        return sorted(r[0] for r in self._rows("SELECT DISTINCT kind FROM records"))

    def rows_of_kind(self, kind: str) -> "KindRows":
        """The release's records of one kind, in release order: read a page at
        a time when iterated (`pages`), never held together."""
        return KindRows(self, kind)

    def get(self, record_id: str) -> RecordDTO:
        try:
            key = str(uuid.UUID(str(record_id)))
        except ValueError:
            key = ""
        found = self._lines(
            "SELECT line FROM records WHERE id = ? ORDER BY seq LIMIT 1", (key,)
        )
        if not found:
            raise NotFoundError(f"Record '{record_id}' is not in this release")
        return found[0]

    def get_many(
        self, record_ids: list[str], as_stored: bool = False
    ) -> list[RecordDTO]:
        keys: list[str] = []
        for raw in dict.fromkeys(record_ids):
            try:
                keys.append(str(uuid.UUID(str(raw))))
            except ValueError:
                continue
        found = self._by_ids(list(dict.fromkeys(keys)))
        return [found[k] for k in dict.fromkeys(keys) if k in found]

    def stream_records(
        self, query: RecordQuery, page_size: int = 500, **_: Any
    ) -> Iterator[list[RecordDTO]]:
        if query.schema is None:
            yield from self._pages("1", (), page_size)
        else:
            yield from self._pages("kind = ?", (query.schema,), page_size)

    def count_records(self, query: RecordQuery) -> int:
        if query.schema is None:
            return int(self._rows("SELECT count(*) FROM records")[0][0])
        return int(
            self._rows("SELECT count(*) FROM records WHERE kind = ?", (query.schema,))[
                0
            ][0]
        )

    def ancestor_trails(
        self, records: list[RecordDTO]
    ) -> dict[uuid.UUID, list[RecordDTO]]:
        """The records above each, top first. Read a level at a time for all
        of them (one lookup per level, not per record)."""
        known: dict[uuid.UUID, RecordDTO | None] = {}  # for this call only
        wanted: set[uuid.UUID] = {
            r.parent_record_id for r in records if r.parent_record_id is not None
        }
        for _ in range(64):
            ask = [w for w in wanted if w not in known]
            if not ask:
                break
            found = self._by_ids([str(w) for w in ask])
            wanted = set()
            for w in ask:
                node = found.get(str(w))
                known[w] = node
                if node is not None and node.parent_record_id is not None:
                    wanted.add(node.parent_record_id)
        trails: dict[uuid.UUID, list[RecordDTO]] = {}
        for r in records:
            chain: list[RecordDTO] = []
            parent = r.parent_record_id
            while parent is not None and len(chain) < 64:
                node = known.get(parent)
                if node is None:
                    break
                chain.append(node)
                parent = node.parent_record_id
            trails[r.id] = chain[::-1]
        return trails

    def held_files(self, picked: Any, search: str | None = None) -> list[Any]:
        """Every file the release's records hold, as the inventory lists them
        (`FileAccessService` over a live project asks the database; a release
        reads its records that hold files, a page at a time). Where a file is
        comes from its `location`."""
        from civex.domain.file_access import HeldFile

        needle = (search or "").casefold()
        kinds = set(picked.kinds) if getattr(picked, "kinds", None) else None
        wanted = {str(w) for w in picked.ids} if getattr(picked, "ids", None) else None
        out = []
        for page in self._pages("holds = 1", (), _BATCH):
            records = [
                r
                for r in page
                if (kinds is None or r.schema_name in kinds)
                and (wanted is None or str(r.id) in wanted)
            ]
            values, _ = self.file_values(records)
            for r, name, ref in values:
                filename = str(ref.get("filename") or "")
                out.append(
                    HeldFile(
                        str(r.id),
                        str(r.dataset_id),
                        str(r.created_at),
                        name,
                        ref["sha256"],
                        filename,
                        int(ref.get("size") or 0),
                        (ref.get("location") or {}).get("volume") or None,
                        (),
                        False,
                        False,
                        not needle or needle in filename.casefold(),
                    )
                )
        return out

    def files_from_server(self) -> bool:
        return False  # a release is read from its bundle, never from a server

    def file_rule(self) -> FileTypeRule:
        return FileTypeRule()  # a release's files are all in its bundle

    def shared_copies(self) -> dict[tuple[str, str | None], int]:
        return {}

    def recently_received(self, cited: Any) -> set[Any]:
        return set()

    def holding_files(self, picked: Any) -> list[str]:
        kinds = set(picked.kinds) if getattr(picked, "kinds", None) else None
        wanted = {str(w) for w in picked.ids} if getattr(picked, "ids", None) else None
        return [
            rid
            for rid, kind in self._rows(
                "SELECT id, kind FROM records WHERE holds = 1 ORDER BY seq"
            )
            if (kinds is None or kind in kinds) and (wanted is None or rid in wanted)
        ]

    def beneath(self, records: list[RecordDTO], *_: Any, **__: Any) -> list[RecordDTO]:
        """Every record below these, in release order."""
        with self._lock:
            db = self._db
            db.execute("CREATE TEMP TABLE IF NOT EXISTS wanted (id TEXT PRIMARY KEY)")
            db.execute("DELETE FROM wanted")
            db.executemany(
                "INSERT OR IGNORE INTO wanted VALUES (?)",
                [(str(r.id),) for r in records],
            )
            got = db.execute(
                """
                WITH RECURSIVE below(id) AS (
                    SELECT r.id FROM records r JOIN wanted w ON r.parent = w.id
                    UNION
                    SELECT r.id FROM records r JOIN below b ON r.parent = b.id
                )
                SELECT line FROM records WHERE id IN (SELECT id FROM below) ORDER BY seq
                """
            ).fetchall()
            db.execute("DELETE FROM wanted")
        return self._decode([line for (line,) in got])

    def with_derived(
        self, kind: str, records: list[RecordDTO], *_: Any, **__: Any
    ) -> list[RecordDTO]:
        return records

    def file_values(
        self, records: list[RecordDTO], field_names: list[str] | None = None
    ) -> tuple[list[tuple[RecordDTO, str, dict[str, Any]]], set[str]]:
        wanted = set(field_names) if field_names is not None else None
        known: set[str] = set()
        out: list[tuple[RecordDTO, str, dict[str, Any]]] = []
        for r in records:
            for f in self._fields.get(r.schema_name, []):
                if f.get("type") not in _FILE_DTYPES:
                    continue
                name = f["name"]
                known.add(name)
                if wanted is not None and name not in wanted:
                    continue
                value = r.data.get(name)
                items = value if isinstance(value, list) else [value]
                out.extend(
                    (r, name, ref)
                    for ref in items
                    if isinstance(ref, dict) and ref.get("sha256")
                )
        return out, known

    # -- building --------------------------------------------------------------

    @staticmethod
    def _collect(schemas: dict[str, Any], name: str) -> list[dict[str, Any]]:
        """A frozen schema's fields, its own then those above it."""
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        at: str | None = name
        while at and at in schemas and at not in seen:
            seen.add(at)
            out += list(schemas[at].get("fields") or [])
            at = schemas[at].get("parent")
        return out

    def _record(
        self, line: dict[str, Any], where: Callable[[str], dict[str, Any]]
    ) -> RecordDTO:
        data = spec.plain_data(line.get("data") or {})
        schema = str(line.get("schema") or "")
        files = {
            f["name"]
            for f in self._fields.get(schema, [])
            if f.get("type") in _FILE_DTYPES
        }
        data = {k: _stamp(v, where) if k in files else v for k, v in data.items()}
        collection = str(line.get("collection") or "")
        made = _when(line.get("created_at"))
        return RecordDTO(
            id=uuid.UUID(str(line["id"])),
            dataset_id=uuid.uuid5(_NS, "collection:" + collection),
            schema_id=uuid.uuid5(_NS, "schema:" + schema),
            schema_name=schema,
            parent_record_id=(
                uuid.UUID(str(line["parent"])) if line.get("parent") else None
            ),
            data=data,
            created_at=made,
            updated_at=_when(line.get("updated_at")) or made,
            natural_name=self._name(schema, data, line),
            dataset_name=collection,
        )

    def _name(
        self, schema: str, data: dict[str, Any], line: dict[str, Any]
    ) -> str | None:
        """The record's name by the template it was made with (the first
        nameable value without one), as `RecordService` names a live one."""
        builtins = {"schema": schema, "id": str(line.get("id") or "")[:8]}
        template = self._templates.get(schema)
        if template:
            try:
                return (
                    templating.render(template, data, builtins, on_missing="skip")
                    or None
                )
            except Exception:  # a template this civex can't read: no name
                return None
        for f in self._fields.get(schema, []):
            if f.get("type") in templating.UNNAMEABLE_DTYPES:
                continue
            value = data.get(f["name"])
            if value not in (None, "", []):
                return str(value)
        return None


def _stamp(value: Any, where: Callable[[str], dict[str, Any]]) -> Any:
    """A file value with where its file is (`location`), a list's each.
    Module level, not nested in `_record`: a nested function that calls
    itself is a reference cycle, so every record's would wait for the
    garbage collector, holding its page's file lookup, and memory would
    grow with the records read."""
    if isinstance(value, dict) and value.get("sha256"):
        return {**value, "location": where(value["sha256"])}
    if isinstance(value, list):
        return [_stamp(v, where) for v in value]
    return value


def _when(raw: Any) -> datetime:
    try:
        return datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


class KindRows:
    """A frozen release's records of one kind, as a table's rows: its length
    and its pages, read from the scratch copy when asked for."""

    def __init__(self, records: FrozenRecords, kind: str) -> None:
        self._records, self.kind = records, kind
        self._len: int | None = None

    def __len__(self) -> int:
        if self._len is None:
            self._len = self._records.count_records(RecordQuery(schema=self.kind))
        return self._len

    def __bool__(self) -> bool:
        return len(self) > 0

    def __iter__(self) -> Iterator[RecordDTO]:
        for page in self.pages(_BATCH):
            yield from page

    def pages(self, size: int) -> Iterator[list[RecordDTO]]:
        return self._records.stream_records(
            RecordQuery(schema=self.kind), page_size=size
        )


def _drop(db: sqlite3.Connection, path: str) -> None:
    try:
        db.close()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
