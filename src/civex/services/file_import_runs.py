"""What a file import has done, file by file, kept on disk so it can stop and
carry on.

Each run has a folder `_civex/imports/runs/<id>/`: `run.json` (the import as
it ran, the folder, where the walk got to, the counts, the outcome) and
`files.sqlite`, a row per file looked at (its path relative to the folder,
size, modification time, content hash, which duplicate case it was and what
became of it). Rows are written a batch at a time and read a page at a time:
a run of millions of files holds only a batch in memory.

The walk order is fixed (`folder_scan.walk`), so `checkpoint`, the last path
whose batch was committed, is where a stopped run carries on; nothing before
it is read again. The rows are also what "decide later" works from: a file
left out for the person (`LEFT`) keeps its hash, values and case.

The path, size and time of each file, without its hash, is all a run needs to
know a file again; tracking files where they are can keep the same rows.
"""

from __future__ import annotations

from civex.domain.chunks import chunks
import json
import os
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# What became of a file.
ADDED = "added"  # a record was made for it
REPLACED = "replaced"  # it replaced the file of the record with its values
FILLED = "filled"  # it went in the empty file field of the record it names
SKIPPED = "skipped"  # already in the collection, as it is
LEFT = "left"  # left out for the person to decide
UNFIT = "unfit"  # its path doesn't fit the rules
FAILED = "failed"  # it could not be read or saved
STATES = (ADDED, REPLACED, FILLED, SKIPPED, LEFT, UNFIT, FAILED)
SAVED = (ADDED, REPLACED, FILLED)  # a record holds it now

# How a run ended (or that it hasn't).
RUNNING, STOPPED, DONE, FAILED_RUN = "running", "stopped", "done", "failed"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    sha256 TEXT,
    vkey TEXT,
    values_json TEXT,
    case_ TEXT,
    state TEXT NOT NULL,
    reason TEXT,
    record_id TEXT,
    -- Set while the database change this row says was made is not known to
    -- be saved: the state to go back to ('' = no row) if it wasn't.
    undo TEXT
);
CREATE INDEX IF NOT EXISTS files_sha ON files (sha256);
CREATE INDEX IF NOT EXISTS files_vkey ON files (vkey);
CREATE INDEX IF NOT EXISTS files_state ON files (state, case_);
CREATE INDEX IF NOT EXISTS files_undo ON files (undo) WHERE undo IS NOT NULL;
"""


@dataclass
class FileRow:
    path: str
    size: int
    mtime: float
    state: str
    sha256: str | None = None
    vkey: str | None = None  # the values compared, as JSON
    values: dict[str, Any] | None = None
    case: str | None = None
    reason: str | None = None
    record_id: str | None = None
    undo: str | None = None  # see the table: pending until the commit is known


@dataclass
class RunInfo:
    id: str
    folder: str
    spec: dict[str, Any]  # the import as it ran (`FileImportSpec.to_dict`)
    saved: str | None = None  # the saved import's key, when run from one
    status: str = RUNNING
    started: float = field(default_factory=time.time)
    finished: float | None = None
    checkpoint: str | None = None
    limit: int | None = None  # at most this many files (a try)
    total_files: int = 0  # what the run will look at, from its first walk
    total_bytes: int = 0
    done_files: int = 0
    done_bytes: int = 0
    counts: dict[str, int] = field(default_factory=dict)  # by state
    error: str | None = None
    # The run first counts what it will copy (in the background, names only),
    # then copies; above CONFIRM_ABOVE the size must have been confirmed
    # (`confirmed_bytes`), else it stops asking for `needs_confirm` bytes.
    counted: bool = False
    confirmed_bytes: int | None = None
    needs_confirm: int | None = None
    # Files kept where they are (keep=track): the tracked drive (its key) and
    # the folder's path on it, so a drive found at another mount point is
    # still read; and at most how many bytes a second are read (None: no
    # limit).
    tracked_volume: str | None = None
    tracked_folder: str | None = None
    read_limit: int | None = None
    # Changes made in the preview that could not be made, and why.
    not_set: list[str] = field(default_factory=list)


# What `new_id` makes: nothing else names a run folder.
_RUN_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")


def undo_to(state: str, reason: str | None) -> str:
    """A pending row's `undo`: the state (and reason) it goes back to if its
    commit never happens ("" for a row that goes)."""
    return f"{state}\t{reason}" if state and reason else state


class RunStore:
    """The runs of a project's file imports (see the module)."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _dir(self, run_id: str) -> Path:
        if not _RUN_ID.fullmatch(run_id or ""):
            raise ValueError("not a run id")
        return self._folder / run_id

    def lock_path(self, run_id: str) -> Path:
        """The lock held while the run is worked on, by any process."""
        return self._dir(run_id) / "lock"

    def create(self, info: RunInfo) -> RunInfo:
        self._dir(info.id).mkdir(parents=True, exist_ok=False)
        self.save(info)
        with self.rows(info.id):
            pass
        return info

    @staticmethod
    def new_id() -> str:
        return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]

    def save(self, info: RunInfo) -> None:
        path = self._dir(info.id) / "run.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(info), indent=1), encoding="utf-8")
        os.replace(tmp, path)

    def get(self, run_id: str) -> RunInfo | None:
        try:
            path = self._dir(run_id) / "run.json"
        except ValueError:
            return None
        if not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        return RunInfo(**raw)

    @contextmanager
    def read_before(self) -> Iterator[Callable[[str, int, float], str | None]]:
        """The content of a file an earlier run read: by its path, size and
        when it was changed, all as they were."""
        with ExitStack() as opened:
            rows = [
                opened.enter_context(self.rows(r.id))
                for r in self.list()
                if r.counts.keys() - {UNFIT, FAILED}
            ]

            def sha(path: str, size: int, mtime: float) -> str | None:
                for of in rows:
                    row = of.get([path]).get(path)
                    if row and row.sha256 and (row.size, row.mtime) == (size, mtime):
                        return row.sha256
                return None

            yield sha

    def list(self, saved: str | None = None, limit: int = 50) -> list[RunInfo]:
        """The latest runs first (of one saved import, when given)."""
        if not self._folder.is_dir():
            return []
        out: list[RunInfo] = []
        for entry in sorted(self._folder.iterdir(), key=lambda p: p.name, reverse=True):
            info = self.get(entry.name)
            if info is None or (saved is not None and info.saved != saved):
                continue
            out.append(info)
            if len(out) >= limit:
                break
        return out

    def rows(self, run_id: str) -> RunRows:
        return RunRows(self._dir(run_id) / "files.sqlite")


_COLUMNS = (
    "SELECT path, size, mtime, sha256, vkey, values_json, case_, state, "
    "reason, record_id, undo"
)


def _row(t: tuple[Any, ...]) -> FileRow:
    p, s, m, sha, vk, vj, c, st, r, rid, undo = t
    return FileRow(
        path=p,
        size=s,
        mtime=m,
        sha256=sha,
        vkey=vk,
        values=None if vj is None else json.loads(vj),
        case=c,
        state=st,
        reason=r,
        record_id=rid,
        undo=undo,
    )


class RunRows:
    """One run's rows: `with store.rows(id) as rows: ...`."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._db: sqlite3.Connection | None = None

    def __enter__(self) -> RunRows:
        self._db = sqlite3.connect(self._path)
        self._db.executescript(_SCHEMA)
        return self

    def __exit__(self, *exc: object) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    @property
    def db(self) -> sqlite3.Connection:
        assert self._db is not None, "use RunRows as a context manager"
        return self._db

    def write(self, rows: Iterable[FileRow]) -> None:
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO files (path, size, mtime, sha256, vkey, "
                "values_json, case_, state, reason, record_id, undo) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        r.path,
                        r.size,
                        r.mtime,
                        r.sha256,
                        r.vkey,
                        None if r.values is None else json.dumps(r.values),
                        r.case,
                        r.state,
                        r.reason,
                        r.record_id,
                        r.undo,
                    )
                    for r in rows
                ],
            )

    def vkeys_holding(self, shas: Iterable[str]) -> dict[str, list[str | None]]:
        """For each content, the value keys of the files that brought it in."""
        return self._saved_by("sha256", "vkey", shas)

    def shas_holding(self, vkeys: Iterable[str]) -> dict[str, list[str]]:
        """For each value key, the contents brought in with it."""
        return self._saved_by("vkey", "sha256", vkeys)

    def _saved_by(
        self, by: str, column: str, wanted: Iterable[str]
    ) -> dict[str, list[Any]]:
        """`column` of the files brought in, for each of these values of `by`."""
        out: dict[str, list[Any]] = {}
        for part in chunks(list(dict.fromkeys(wanted)), 500):
            marks = ",".join("?" * len(part))
            for key, value in self.db.execute(
                f"SELECT {by}, {column} FROM files WHERE {by} IN ({marks}) "
                f"AND state IN {SAVED}",
                part,
            ):
                out.setdefault(key, []).append(value)
        return out

    def page(
        self,
        states: Iterable[str],
        case: str | None = None,
        after: str = "",
        limit: int = 100,
    ) -> list[FileRow]:
        """Rows in these states (and case), in path order after `after`."""
        wanted = list(states)
        marks = ",".join("?" * len(wanted))
        sql = f"{_COLUMNS} FROM files WHERE state IN ({marks}) AND path > ?"
        args: list[Any] = [*wanted, after]
        if case is not None:
            sql += " AND case_ = ?"
            args.append(case)
        sql += " ORDER BY path LIMIT ?"
        args.append(limit)
        return [_row(t) for t in self.db.execute(sql, args)]

    def get(self, paths: Iterable[str]) -> dict[str, FileRow]:
        """The rows of these paths that there are."""
        out: dict[str, FileRow] = {}
        wanted = list(paths)
        for part in chunks(wanted, 500):
            marks = ",".join("?" * len(part))
            for t in self.db.execute(
                f"{_COLUMNS} FROM files WHERE path IN ({marks})", part
            ):
                out[t[0]] = _row(t)
        return out

    def pending(self, limit: int = 500) -> list[FileRow]:
        """Rows whose database change is not known to be saved."""
        return [
            _row(t)
            for t in self.db.execute(
                f"{_COLUMNS} FROM files WHERE undo IS NOT NULL LIMIT ?", (limit,)
            )
        ]

    def settle(self, saved: Iterable[str], lost: Iterable[FileRow] = ()) -> None:
        """The changes of `saved` (paths) are in the database; those of `lost`
        never got there: back to how they were."""
        with self.db:
            self.db.executemany(
                "UPDATE files SET undo = NULL WHERE path = ?", [(p,) for p in saved]
            )
            for r in lost:
                if not r.undo:
                    self.db.execute("DELETE FROM files WHERE path = ?", (r.path,))
                else:
                    state, _, reason = r.undo.partition("\t")
                    self.db.execute(
                        "UPDATE files SET state = ?, record_id = NULL, reason = ?,"
                        " undo = NULL WHERE path = ?",
                        (state, reason or None, r.path),
                    )

    def counts(self) -> dict[str, dict[str, int]]:
        """How many files are in each state, and for left-out ones by case."""
        out: dict[str, dict[str, int]] = {}
        for state, case, n in self.db.execute(
            "SELECT state, coalesce(case_, ''), count(*) FROM files "
            "GROUP BY state, case_"
        ):
            out.setdefault(state, {})[case] = n
        return out
