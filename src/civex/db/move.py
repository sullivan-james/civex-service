"""Copy every row of one civex database into another.

Backend-agnostic: it takes two SQLAlchemy engines and knows nothing about which
kind each is, so SQLite -> PostgreSQL, PostgreSQL -> SQLite and PostgreSQL ->
PostgreSQL are the same code. SQLAlchemy's own column types do the conversion
(UUID, JSON/JSONB, timezone-aware datetimes), reading through one dialect and
writing through the other.

The copy is atomic: every row goes into the target in one transaction, checked
against the source before it is committed, so a failure, a cancel or a copy
that doesn't match leaves the target exactly as it was -- empty. The source is
only ever read.

Nothing may be saved to the source meanwhile, or it would be left behind: its
write lock is held from before the first row is read until the caller has
switched to the copy (`switch`), against every process, not only this one
(`_holding_writes`). Just before the switch the source is asked whether
anything was written all the same (`_Unwritten`), for a lock that did not hold:
some network drives don't keep them.

History goes on being numbered from where it was: `_carry_on_numbering`.

Both databases must already be migrated to the same schema revision (the
caller's job -- see civex.services.db_move_service).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import Table, func, inspect, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from civex.db.models import Base
from civex.domain.exceptions import CivexError

# Columns that are derived rather than stored: `records.search_vector` exists
# only on PostgreSQL, where a trigger recomputes it from `data` on every insert.
SKIP_COLUMNS = {"search_vector"}

# Memory bounds. Rows are read a small chunk at a time and written in batches
# capped by both row count and (estimated) bytes, so memory stays flat however
# large the database is, and however large its individual rows are.
BATCH = 2000  # most rows per INSERT
READ_CHUNK = 200  # rows pulled from the source cursor at once
MAX_BATCH_BYTES = 16 * 1024 * 1024  # most data held per INSERT

# Records compared field-by-field after the copy, on top of the row counts.
VERIFY_SAMPLE = 100


class MoveCancelled(Exception):
    """Raised inside a copy when the caller's cancel event is set."""


class SourceInUse(CivexError):
    """Something else was writing to the source, so the copy was not started."""

    kind = "busy"
    retryable = True


class SourceChanged(CivexError):
    """Something was saved to the source while it was being copied."""

    kind = "conflict"
    retryable = True


# How long a move waits for a save that is under way before it gives up.
LOCK_WAIT_SECONDS = 30


@dataclass
class Progress:
    """Where a copy is, for a progress bar or a poll."""

    phase: str  # "copy" | "verify" | "finalize"
    table: str | None = None
    rows_done: int = 0
    rows_total: int = 0
    tables_done: int = 0
    tables_total: int = 0
    message: str = ""


@dataclass
class CopyResult:
    counts: dict[str, int] = field(default_factory=dict)  # rows copied per table
    seconds: float = 0.0
    problems: list[str] = field(default_factory=list)  # why verification failed

    @property
    def verified(self) -> bool:
        return not self.problems


ProgressFn = Callable[[Progress], None]


def app_tables(engine: Engine) -> list[Table]:
    """Civex's tables that exist in this database, parents before children."""
    present = set(inspect(engine).get_table_names())
    return [t for t in Base.metadata.sorted_tables if t.name in present]


def _counts(conn: Connection, tables: list[Table]) -> dict[str, int]:
    return {
        t.name: conn.execute(select(func.count()).select_from(t)).scalar_one()
        for t in tables
    }


def row_counts(engine: Engine) -> dict[str, int]:
    """Rows per table (zero-row tables included)."""
    with engine.connect() as conn:
        return _counts(conn, app_tables(engine))


def running_runs(engine: Engine) -> int:
    """Workflow runs shown as running: one that ends during a move can't save."""
    jobs = Base.metadata.tables["workflow_jobs"]
    if not inspect(engine).has_table(jobs.name):
        return 0
    with engine.connect() as conn:
        return conn.scalar(select(func.count()).where(jobs.c.status == "running")) or 0


def is_empty(engine: Engine) -> bool:
    """No rows in any civex table. A database whose tables exist but hold
    nothing (a freshly migrated one) is empty; a database with no tables at
    all is too."""
    counts = row_counts(engine)
    # The migration seeds one sync_meta row (the project's id) in every new
    # database; that is not data.
    counts.pop("sync_meta", None)
    return sum(counts.values()) == 0


def _columns(table: Table) -> list[Any]:
    return [c for c in table.columns if c.name not in SKIP_COLUMNS]


def _schema_depths(conn: Connection) -> dict[Any, int]:
    """Schema id -> how many parents it has. Inserting shallow schemas first
    means a parent schema (and, below, a parent record) always exists before
    its child, on every backend, without disabling any constraint."""
    schemas = Base.metadata.tables["schemas"]
    parent = {
        row.id: row.parent_id
        for row in conn.execute(select(schemas.c.id, schemas.c.parent_id))
    }

    def depth(sid: Any) -> int:
        d, seen = 0, set()
        while parent.get(sid) is not None and sid not in seen:
            seen.add(sid)
            sid = parent[sid]
            d += 1
        return d

    return {sid: depth(sid) for sid in parent}


def _check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise MoveCancelled()


def _stream(conn: Connection, stmt: Any):
    """Rows of `stmt` in small chunks, off a server-side cursor where the
    driver has one -- never the whole result set in memory."""
    result = conn.execution_options(stream_results=True).execute(stmt)
    try:
        yield from result.partitions(READ_CHUNK)
    finally:
        result.close()


def _row_bytes(row: Any) -> int:
    """A cheap upper-ish estimate of how much memory a row holds -- exact
    enough to cap a batch; the JSON columns are what can be large."""
    total = 0
    for value in row:
        if isinstance(value, (str, bytes)):
            total += len(value)
        elif isinstance(value, (dict, list)):
            total += len(json.dumps(value, default=str))
        else:
            total += 32
    return total


class _Batcher:
    """Buffers rows for one table and INSERTs them when the buffer reaches
    `max_rows` or `max_bytes`, whichever comes first."""

    def __init__(
        self,
        dst: Connection,
        table: Table,
        names: list[str],
        max_rows: int,
        on_rows: Callable[[int], None],
        max_bytes: int = MAX_BATCH_BYTES,
    ) -> None:
        self._dst, self._table, self._names = dst, table, names
        self._max_rows, self._max_bytes, self._on_rows = max_rows, max_bytes, on_rows
        self._rows: list[Any] = []
        self._bytes = 0

    def add(self, rows: list[Any]) -> None:
        for row in rows:
            self._rows.append(row)
            self._bytes += _row_bytes(row)
            if len(self._rows) >= self._max_rows or self._bytes >= self._max_bytes:
                self.flush()

    def flush(self) -> None:
        if not self._rows:
            return
        n = len(self._rows)
        self._dst.execute(
            self._table.insert(), [dict(zip(self._names, r)) for r in self._rows]
        )
        self._rows, self._bytes = [], 0
        self._on_rows(n)


def _copy_table(
    src: Connection,
    dst: Connection,
    table: Table,
    depths: dict[Any, int],
    batch: int,
    on_rows: Callable[[int], None],
    cancel: threading.Event | None,
) -> None:
    cols = _columns(table)
    names = [c.name for c in cols]
    if table.name == "sync_meta":
        # The project's identity moves with its data: replace the id the new
        # database was seeded with.
        dst.execute(table.delete())
    out = _Batcher(dst, table, names, batch, on_rows)

    if table.name == "schemas":
        # Few rows; order by depth so a parent schema precedes its children.
        rows = sorted(
            src.execute(select(*cols)).all(), key=lambda r: depths.get(r.id, 0)
        )
        _check(cancel)
        out.add(rows)
    elif table.name == "records":
        # A record's parent lives in its schema's parent schema, so copying
        # one schema at a time, shallowest first, always inserts parents first.
        for sid in sorted(depths, key=lambda sid: depths[sid]):
            for rows in _stream(src, select(*cols).where(table.c.schema_id == sid)):
                _check(cancel)
                out.add(rows)
    else:
        for rows in _stream(src, select(*cols)):
            _check(cancel)
            out.add(rows)
    out.flush()


def _sample_problems(s: Connection, d: Connection, sample: int) -> list[str]:
    """Compare a random sample of records field by field -- counts alone would
    miss a column that copied as NULL or a value that changed type."""
    records = Base.metadata.tables["records"]
    cols = _columns(records)
    problems: list[str] = []
    # `ORDER BY random() LIMIT n` keeps only n ids at a time, so the sample
    # costs one scan of the table and no memory -- not a list of every id.
    ids = [
        r[0]
        for r in s.execute(select(records.c.id).order_by(func.random()).limit(sample))
    ]
    for rid in ids:
        want = s.execute(select(*cols).where(records.c.id == rid)).one()
        got = d.execute(select(*cols).where(records.c.id == rid)).one_or_none()
        if got is None:
            problems.append(f"record {rid} is missing from the copy")
            continue
        for name in want._fields:
            if want._mapping[name] != got._mapping[name]:
                problems.append(f"record {rid}: column '{name}' differs")
    return problems[:20]


def _analyze(conn: Connection) -> None:
    """Give the new database's query planner statistics. A freshly loaded
    database has none, and without them the planner can pick a table scan for
    a query an index would answer instantly."""
    conn.execute(text("ANALYZE"))


# ---------------------------------------------------------------------------
# Nothing is written to the source meanwhile
# ---------------------------------------------------------------------------


@contextmanager
def _holding_writes(source: Engine, tables: list[Table]) -> Iterator[Connection]:
    """A connection that reads the source as at one moment, and lets nobody
    else write to it (reading goes on) until the block ends.

    SQLite: the database's one write lock. PostgreSQL: a SHARE lock on every
    table, taken before the snapshot, so whatever was saved before it is in
    the copy. Both are the database's own, so they hold back other processes
    too, and both go when this one dies. Waits for a save under way, up to
    LOCK_WAIT_SECONDS, then raises SourceInUse."""
    with source.connect() as conn:
        try:
            if source.dialect.name == "sqlite":
                conn.exec_driver_sql(f"PRAGMA busy_timeout={LOCK_WAIT_SECONDS * 1000}")
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
                # A long copy leaves this transaction idle between reads.
                conn.execute(text("SET LOCAL idle_in_transaction_session_timeout = 0"))
                conn.execute(text("SET LOCAL statement_timeout = 0"))
                conn.execute(text(f"SET LOCAL lock_timeout = '{LOCK_WAIT_SECONDS}s'"))
                quote = source.dialect.identifier_preparer.format_table
                names = ", ".join(quote(t) for t in tables)
                conn.execute(text(f"LOCK TABLE {names} IN SHARE MODE"))
        except DBAPIError as exc:
            if not _is_lock_wait(exc):
                raise
            raise SourceInUse(
                "Something is still saving to this project, so the move was not "
                "started. Try again when it has finished."
            ) from exc
        try:
            yield conn
        finally:
            conn.rollback()


def _is_lock_wait(exc: DBAPIError) -> bool:
    state = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
    return state in ("55P03", "40P01") or "locked" in str(exc.orig).lower()


class _Unwritten:
    """Whether anything was written to the source since this was made, asked
    without trusting the lock.

    SQLite counts every commit by another connection, whatever it changed
    (`PRAGMA data_version`). PostgreSQL has nothing like it to ask, so there:
    the transaction holding the locks is still open (a lost connection loses
    them), and history is what it was (`local_seq` and how many entries, which
    an edit changes too). What writes no history (runs, transfers, the file
    inventory, sync's own state) is covered on PostgreSQL by the lock only."""

    def __init__(self, source: Engine, held: Connection, tables: list[Table]) -> None:
        self._source, self._held = source, held
        self._log = next((t for t in tables if t.name == "audit_log"), None)
        self._watch: Connection | None = None
        if source.dialect.name == "sqlite":
            self._watch = source.connect()
        self._before = self._now()

    def _now(self) -> Any:
        if self._watch is not None:
            seen = self._watch.exec_driver_sql("PRAGMA data_version").scalar_one()
            self._watch.rollback()
            return seen
        self._held.execute(text("SELECT 1"))
        if self._log is None:
            return None
        with self._source.connect() as conn:
            log = self._log.c
            return tuple(
                conn.execute(select(func.count(), func.max(log.local_seq))).one()
            )

    def check(self) -> None:
        if self._now() != self._before:
            raise SourceChanged(
                "Something was saved to this project while it was being copied, so "
                "it was not switched. Nothing is lost: it still uses its current "
                "database. Try again when nothing else is using it."
            )

    def close(self) -> None:
        if self._watch is not None:
            self._watch.close()


# ---------------------------------------------------------------------------
# History goes on being numbered from where it was
# ---------------------------------------------------------------------------

_TRIGGER = "audit_log_local_seq"  # SQLite's trigger, and PostgreSQL's sequence


@contextmanager
def _numbers_as_they_are(dst: Connection) -> Iterator[None]:
    """Copy history with the numbers it has. SQLite numbers an entry that comes
    without one (from before there were numbers) with a trigger, which would
    put the oldest entries last: it is taken off for the copy and put back, in
    the copy's own transaction. (PostgreSQL's default leaves a NULL alone.)"""
    trigger = None
    if dst.dialect.name == "sqlite":
        trigger = dst.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (_TRIGGER,),
        ).scalar()
    if trigger:
        dst.exec_driver_sql(f"DROP TRIGGER {_TRIGGER}")
    yield
    if trigger:
        dst.exec_driver_sql(trigger)


def _carry_on_numbering(dst: Connection) -> None:
    """Have the next history entry numbered after every one copied. SQLite's
    trigger asks for the highest there is; PostgreSQL's sequence knows nothing
    of rows that came with a number, so it is told."""
    if dst.dialect.name != "postgresql":
        return
    dst.execute(
        text(
            f"SELECT setval('{_TRIGGER}', GREATEST(h.top, s.last_value)) "
            f"FROM (SELECT max(local_seq) AS top FROM audit_log) h, {_TRIGGER} s "
            "WHERE h.top IS NOT NULL"
        )
    )


def copy_database(
    source: Engine,
    target: Engine,
    progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    batch: int = BATCH,
    sample: int = VERIFY_SAMPLE,
    switch: Callable[[], None] | None = None,
) -> CopyResult:
    """Copy every civex table from `source` to `target` and verify it.

    `target` must be empty (see `is_empty`) and at the same schema revision as
    `source`. `switch` is called once the copy is verified and committed, while
    the source still can't be written to: the caller points the project at the
    copy there, so nothing can be saved in between. Raises MoveCancelled if
    `cancel` is set, SourceInUse or SourceChanged when something else writes to
    the source; any exception before the switch leaves the target untouched,
    because the whole copy is one transaction. Does not raise on a failed
    verification -- the problems are on the result, nothing is kept in the
    target and `switch` is not called."""
    started = time.monotonic()
    report: ProgressFn = progress or (lambda p: None)

    held = app_tables(source)
    src_tables = {t.name for t in held}
    tables = [t for t in app_tables(target) if t.name in src_tables]
    state = Progress("copy", tables_total=len(tables))
    state.message = "Waiting for anything being saved"
    report(state)

    with _holding_writes(source, held) as src, target.connect() as dst:
        unwritten = _Unwritten(source, src, held)
        try:
            before = _counts(src, tables)
            state.rows_total = sum(before.values())
            report(state)
            if dst.dialect.name == "sqlite":
                # The driver begins one only at the first INSERT; what comes
                # before it (the trigger taken off) must be undone with the rest.
                dst.exec_driver_sql("BEGIN IMMEDIATE")
            depths = _schema_depths(src)
            for table in tables:
                state.table = table.name
                state.message = f"Copying {table.name}"
                report(state)

                def on_rows(n: int, _s: Progress = state) -> None:
                    _s.rows_done += n
                    report(_s)

                if table.name == "audit_log":
                    with _numbers_as_they_are(dst):
                        _copy_table(src, dst, table, depths, batch, on_rows, cancel)
                    _carry_on_numbering(dst)
                else:
                    _copy_table(src, dst, table, depths, batch, on_rows, cancel)
                state.tables_done += 1
                report(state)

            state.phase, state.table, state.message = (
                "verify",
                None,
                "Checking the copy",
            )
            report(state)
            after = _counts(dst, tables)
            problems = [
                f"{name}: {n} rows in the original, {after[name]} in the copy"
                for name, n in before.items()
                if n != after[name]
            ]
            if not problems:
                problems = _sample_problems(src, dst, sample)

            state.phase, state.message = "finalize", "Optimising the new database"
            report(state)
            if problems:
                dst.rollback()
            else:
                _analyze(dst)
                _check(cancel)
                unwritten.check()  # before the copy is kept, so none is left behind
                dst.commit()
                unwritten.check()  # and as the last thing before the switch
                if switch is not None:
                    switch()
        finally:
            unwritten.close()

    return CopyResult(
        counts=after,
        seconds=time.monotonic() - started,
        problems=problems,
    )
