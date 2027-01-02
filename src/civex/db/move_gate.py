"""Keeping a project's saves out of the way of a database move.

A move (`db/move.py`) copies one database into another and then points the
project at the copy. Anything saved to the old one after its table was copied
would stay behind there, so:

- While a move runs, this process refuses to write to the database being moved
  (`refusing`, asked by `guard` before every statement), at once and in plain
  words. A save that had already begun to write is let finish: the move waits
  for it before it reads anything.
- Every process is held back by the lock the move takes on the database itself
  (`move._holding_writes`), which lasts until the project has been switched.
- A save that began before the switch and reaches its commit after it (it was
  waiting for that lock, or it is a long run in another process) would go into
  the database the project has just left. So a session that has written asks,
  before it commits, whether its database is still the project's
  (`only_while_current`). The write holds the database's lock by then, and the
  move switches while it holds the same lock, so the two can't cross.

A host that brings its own engine moves databases its own way: none of this
applies to it.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import URL, Connection, Engine, make_url
from sqlalchemy.orm import Session

from civex.domain.exceptions import ProjectMovingError

MOVING = (
    "This project is being moved to another database, so nothing can be saved "
    "until that has finished. Nothing was saved: try again then."
)
MOVED = (
    "This project was switched to another database while this was being saved. "
    "Nothing was saved: try again."
)

_WROTE = "civex_wrote_in"  # in a connection's `info`: the transaction it wrote in
_CHANGES = re.compile(
    r"\s*(?:(?:INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER|TRUNCATE|VACUUM"
    r"|ANALYZE|REINDEX)\b"
    r"|WITH\b.*\b(?:INSERT\s+INTO|DELETE\s+FROM|UPDATE\s+\S+\s+SET)\b)",
    re.IGNORECASE | re.DOTALL,
)

_lock = threading.Lock()
_moving: list[URL] = []


@contextmanager
def refusing(url: str) -> Iterator[None]:
    """While the database at `url` is moved: this process saves nothing to it."""
    key = make_url(url)
    with _lock:
        _moving.append(key)
    try:
        yield
    finally:
        with _lock:
            _moving.remove(key)


def _has_written(conn: Connection) -> bool:
    """Whether the transaction `conn` is in has changed anything."""
    wrote = conn.info.get(_WROTE)
    return wrote is not None and wrote is conn.get_transaction()


def guard(engine: Engine) -> Engine:
    """Have an engine's writes refused while its database is moved."""

    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn: Connection, cursor: Any, statement: str, *args: Any) -> None:
        if not _CHANGES.match(statement):
            return
        if _moving and engine.url in _moving and not _has_written(conn):
            raise ProjectMovingError(MOVING)
        conn.info[_WROTE] = conn.get_transaction()

    return engine


def only_while_current(session: Session, url: str, current: Callable[[], str]) -> None:
    """Refuse a commit that would leave its changes in a database the project no
    longer uses: `url` is the session's, `current` says which one the
    project's settings name now."""

    @event.listens_for(session, "before_commit")
    def _before(session: Session) -> None:
        if session.in_nested_transaction():
            return  # a savepoint: the transaction around it is asked
        session.flush()  # everything written, so the database's lock is held
        if not session.in_transaction() or not _has_written(session.connection()):
            return
        if current() != url:
            raise ProjectMovingError(MOVED)
