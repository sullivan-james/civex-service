"""Deadlines for PostgreSQL work, so nothing outlives the request or process
that asked for it.

Two kinds, both PostgreSQL only (SQLite is untouched):

- On every connection of an engine civex makes itself (a computer's own
  project, `civex serve`): `client_connection_check_interval`, so a query whose
  process has died is cancelled instead of running on for minutes
  (`check_client_connection`; PostgreSQL 14+, skipped on older servers).
- On the session of a request to civex's own server: `statement_timeout` and
  `idle_in_transaction_session_timeout`, set per transaction with `SET LOCAL`
  (`limit_session`). Only requests: the sync, transfers and other work in the
  background, migrations and partition conversion use their own sessions and
  connections, so they never get them.

A host passes its own engine (`Project.engine`), and nothing here touches it:
a host sets what it wants on its own engine. Long work that may run inside a
request (an import, retention, a release, the file clean-up) is wrapped in
`without_limits`, which lifts both deadlines for as long as it runs, on any
engine, a host's included.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Any, Iterator

from sqlalchemy import event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, SessionTransaction

# session.info key: (statement_timeout ms, idle_in_transaction ms or None).
_LIMITS = "civex.db_limits"
_OFF = (0, 0)
# session.info key: extra per-transaction settings, {name: value}.
_EXTRA = "civex.db_local_settings"


def check_client_connection(engine: Engine, seconds: int) -> Engine:
    """Have the server check every `seconds` that this engine's process is still
    there while a query runs, and cancel the query when it is not. Best effort:
    a server older than PostgreSQL 14, or one that refuses the setting, is
    left as it is. 0 turns it off."""
    if engine.dialect.name != "postgresql" or seconds <= 0:
        return engine
    ms = int(seconds) * 1000

    @event.listens_for(engine, "connect")
    def _check_client(dbapi_connection: Any, connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SHOW server_version_num")
            row = cursor.fetchone()
            if row and int(row[0]) >= 140000:
                cursor.execute(f"SET client_connection_check_interval = {ms}")
            # A session SET is undone by a rollback of its transaction.
            dbapi_connection.commit()
        except Exception:
            dbapi_connection.rollback()
        finally:
            cursor.close()

    return engine


def _apply(connection: Connection, limits: tuple[int, int | None]) -> None:
    if connection.dialect.name != "postgresql":
        return
    statement, idle = limits
    connection.execute(text(f"SET LOCAL statement_timeout = {int(statement)}"))
    if idle is not None:
        connection.execute(
            text(f"SET LOCAL idle_in_transaction_session_timeout = {int(idle)}")
        )


def _after_begin(
    session: Session, transaction: SessionTransaction, connection: Connection
) -> None:
    limits = session.info.get(_LIMITS)
    if limits is not None:
        _apply(connection, limits)
    _apply_extra(connection, session.info.get(_EXTRA))


_SETTING = re.compile(r"[a-z_]+")


def _apply_extra(connection: Connection, extra: dict[str, int] | None) -> None:
    if not extra or connection.dialect.name != "postgresql":
        return
    for name, value in extra.items():
        connection.execute(text(f"SET LOCAL {name} = {int(value)}"))


def local_settings(session: Session, **settings: int) -> None:
    """`SET LOCAL name = value` (milliseconds, e.g. `lock_timeout`) in this
    transaction AND in every one the session begins later: a request that
    commits to release its connection (a body is read, a bucket is called)
    keeps its deadlines for the work after it. PostgreSQL only."""
    for name in settings:
        if not _SETTING.fullmatch(name):
            raise ValueError(f"Not a setting name: {name}")
    extra = dict(session.info.get(_EXTRA) or {})
    extra.update(settings)
    session.info[_EXTRA] = extra
    _hook(session)
    if session.in_transaction():
        _apply_extra(session.connection(), settings)


def _hook(session: Session) -> None:
    if not event.contains(session, "after_begin", _after_begin):
        event.listen(session, "after_begin", _after_begin)


def limit_session(
    session: Session, statement_seconds: int, idle_seconds: int | None
) -> None:
    """Give every transaction of `session` these deadlines: a statement running
    longer than `statement_seconds`, or a transaction left idle for longer than
    `idle_seconds` (None: no idle deadline), is ended by the server. 0 turns
    either off. A transaction already open gets them at once."""
    limits = (
        int(statement_seconds) * 1000,
        None if idle_seconds is None else int(idle_seconds) * 1000,
    )
    session.info[_LIMITS] = limits
    _hook(session)
    if session.in_transaction():
        _apply(session.connection(), limits)


@contextmanager
def without_limits(session: Session) -> Iterator[None]:
    """Run long work (an import, retention, a release) without either deadline,
    across however many transactions it commits. A no-op on SQLite. A
    transaction still open at the end stays without them until it ends; the
    next one has the session's own again."""
    if session.get_bind().dialect.name != "postgresql":
        yield
        return
    before = session.info.get(_LIMITS)
    session.info[_LIMITS] = _OFF
    _hook(session)
    if session.in_transaction():
        _apply(session.connection(), _OFF)
    try:
        yield
    finally:
        if before is None:
            session.info.pop(_LIMITS, None)
        else:
            session.info[_LIMITS] = before
