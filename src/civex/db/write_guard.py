"""A check that no write transaction is open while a sync waits on the network.

A transaction that has written holds the database's write lock on SQLite (the
app and other threads then wait, up to the busy timeout) and row locks on
PostgreSQL, for as long as it stays open. Sync commits before every request it
makes; this module is how tests make sure of it. Off by default (nothing is
listened to); `enable()` (the test suite does) watches every engine, and
`check(what)`, called where a request goes out, raises `OpenWrite` when this
thread has written and not yet committed or rolled back.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import Pool

_WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE")
_lock = threading.Lock()
# id of a DB-API connection with an uncommitted write -> the thread that wrote,
# and the first statement that wrote (for the message).
_open: dict[int, tuple[int, int, str]] = {}
_enabled = False


class OpenWrite(AssertionError):
    """A request went out while this thread held an uncommitted write."""


def _dbapi_id(conn: Any) -> int:
    return id(conn.connection.dbapi_connection)


def _wrote(conn, cursor, statement, parameters, context, executemany) -> None:  # type: ignore[no-untyped-def]
    word = statement.lstrip().split(None, 1)[0].upper() if statement else ""
    if word in _WRITES:
        with _lock:
            _open.setdefault(
                _dbapi_id(conn),
                (
                    threading.get_ident(),
                    id(conn.engine),
                    " ".join(statement.split())[:120],
                ),
            )


def _ended(conn) -> None:  # type: ignore[no-untyped-def]
    with _lock:
        _open.pop(_dbapi_id(conn), None)


def _returned(dbapi_connection, *args) -> None:  # type: ignore[no-untyped-def]
    with _lock:
        _open.pop(id(dbapi_connection), None)


def enable() -> None:
    """Start watching every engine (once; for tests)."""
    global _enabled
    if _enabled:
        return
    _enabled = True
    event.listen(Engine, "after_cursor_execute", _wrote)
    event.listen(Engine, "commit", _ended)
    event.listen(Engine, "rollback", _ended)
    event.listen(Pool, "reset", _returned)
    event.listen(Pool, "checkin", _returned)
    event.listen(Pool, "close", _returned)


def reset() -> None:
    """Forget every open write (tests, between one test and the next: a test
    that ends with an uncommitted write on a connection it never gave back
    must not make the next test's request look like it was made with one)."""
    with _lock:
        _open.clear()


def open_write(only: Engine | None = None) -> str | None:
    """The first statement this thread wrote and has not committed (when
    enabled), else None; with `only`, writes through that engine alone."""
    me = threading.get_ident()
    with _lock:
        return next(
            (
                w
                for t, e, w in _open.values()
                if t == me and (only is None or e == id(only))
            ),
            None,
        )


_allowed = threading.local()


@contextmanager
def allowed(why: str) -> Iterator[None]:
    """Let a request go out with a write open, for a reason that is known and
    named (`why`): kept to the few places that still need it."""
    depth = getattr(_allowed, "depth", 0)
    _allowed.depth = depth + 1
    try:
        yield
    finally:
        _allowed.depth = depth


def check(what: str, only: Engine | None = None) -> None:
    """Raise `OpenWrite` if this thread holds an uncommitted write while it is
    about to do `what` (a network request). `only`: count the writes through
    this engine alone (a test whose server answers on the same thread)."""
    wrote = open_write(only) if _enabled and not getattr(_allowed, "depth", 0) else None
    if wrote:
        raise OpenWrite(
            f"{what} was asked with a write transaction open (it began: {wrote})"
        )
