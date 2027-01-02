"""b8e5a1c4d7f2: a new history entry is numbered above every entry there is, in a
project moved to another database before moves carried the numbering on. What
is there is left as it is."""

from __future__ import annotations

import uuid
from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from civex.db.migrate import ensure_schema_current

from .test_partitioning import _alembic, needs_pg, pg_schema  # noqa: F401 (fixture)

_PRE = "a9d4c1f7e3b2"
_POST = "b8e5a1c4d7f2"


def _entry(conn: Connection, number: int | None = None) -> int:
    """Write an entry (with a number of its own: as a move copied it)."""
    entry = str(uuid.uuid4())
    named, value = (", local_seq", ", :n") if number is not None else ("", "")
    conn.execute(
        text(
            f"INSERT INTO audit_log (id, action, entity_type, entity_id, timestamp"
            f"{named}) VALUES (:i, 'create', 'record', :i, '2025-01-01'{value})"
        ),
        {"i": entry, "n": number} if named else {"i": entry},
    )
    return conn.scalar(
        text("SELECT local_seq FROM audit_log WHERE id = :i"), {"i": entry}
    )


def _numbers(conn: Connection) -> list[int]:
    return sorted(conn.scalars(text("SELECT local_seq FROM audit_log")))


def _moved_project_goes_on(engine: Engine) -> None:
    cfg = _alembic()
    with engine.connect() as conn:
        cfg.attributes["connection"] = conn
        for number in (16, 17, 18, 19, 20):
            _entry(conn, number)
        since = [_entry(conn) for _ in range(3)]
        assert max(since) < 16  # the fault
        conn.commit()
        before = _numbers(conn)

        command.upgrade(cfg, _POST)
        conn.commit()

        assert _numbers(conn) == before
        assert [_entry(conn) for _ in range(3)] == [21, 22, 23]
        conn.commit()


def test_a_moved_sqlite_project_is_numbered_on(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    cfg = _alembic()
    with engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        conn.commit()
    _moved_project_goes_on(engine)
    with engine.connect() as conn:
        plan = conn.exec_driver_sql(
            "EXPLAIN QUERY PLAN SELECT coalesce(max(local_seq), 0) + 1 FROM audit_log"
        ).all()
        assert "ix_audit_log_local_seq" in str(plan)  # never a scan for each entry
        conn.execute(text("DELETE FROM audit_log WHERE local_seq < 23"))
        assert _entry(conn) == 24  # whatever was removed below it
        conn.commit()

        cfg.attributes["connection"] = conn
        command.downgrade(cfg, _PRE)
        command.upgrade(cfg, _POST)
        assert _entry(conn) == 25


@needs_pg
def test_a_moved_postgres_project_is_numbered_on(pg_schema: Engine) -> None:  # noqa: F811
    """In a schema of its own that isn't `public`, as a host keeps projects."""
    ensure_schema_current(pg_schema)
    cfg = _alembic()
    with pg_schema.connect() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, _PRE)
        conn.commit()
    _moved_project_goes_on(pg_schema)


@needs_pg
def test_a_postgres_project_that_is_not_behind_is_left_alone(
    pg_schema: Engine,  # noqa: F811
) -> None:
    ensure_schema_current(pg_schema)
    cfg = _alembic()
    with pg_schema.connect() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, _PRE)
        conn.commit()
        _entry(conn)
        last = _entry(conn)
        conn.execute(
            text("DELETE FROM audit_log WHERE local_seq = :n"), {"n": last}
        )  # the newest removed: its number is not given again
        conn.commit()
        command.upgrade(cfg, _POST)
        held = conn.scalar(
            text(
                "SELECT count(*) FROM pg_locks WHERE mode = 'ShareLock' AND relation = to_regclass('audit_log')"
            )
        )
        conn.commit()
        assert held == 0
        assert _entry(conn) == last + 1
        conn.commit()


@needs_pg
def test_the_first_entry_after_one_copied_entry(pg_schema: Engine) -> None:  # noqa: F811
    """A sequence not used yet has given out nothing, though it says 1."""
    ensure_schema_current(pg_schema)
    cfg = _alembic()
    with pg_schema.connect() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, _PRE)
        _entry(conn, 1)
        conn.commit()
        command.upgrade(cfg, _POST)
        assert _entry(conn) == 2
        conn.commit()
