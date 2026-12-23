"""c9f4a2e6b8d1 adds `ix_audit_log_entity_seq (entity_id, hub_seq) WHERE hub_seq
IS NOT NULL`, on SQLite and on every partition of a partitioned PostgreSQL
`audit_log`; history is kept, and it goes down and comes back up."""

from __future__ import annotations

import uuid
from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from civex.db.migrate import ensure_schema_current

from .test_partitioning import _alembic, needs_pg, pg_schema  # noqa: F401 (fixture)

_PRE = "a6e3c9d1f4b7"
_POST = "c9f4a2e6b8d1"
_INDEX = "ix_audit_log_entity_seq"


def _history(conn) -> list:
    return conn.execute(
        text("SELECT id, entity_id, hub_seq FROM audit_log ORDER BY id")
    ).all()


def _sqlite_indexes(conn) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            text("SELECT name FROM sqlite_master WHERE tbl_name = 'audit_log'")
        )
    }


def test_sqlite_up_down_up_keeps_history(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'seq.db'}")
    cfg = _alembic()
    with engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        for seq in (1, None):
            conn.execute(
                text(
                    "INSERT INTO audit_log (id, action, entity_type, entity_id, "
                    "timestamp, hub_seq) VALUES (:i, 'create', 'record', :e, "
                    "'2025-01-01', :s)"
                ),
                {"i": str(uuid.uuid4()), "e": str(uuid.uuid4()), "s": seq},
            )
        conn.commit()
        history = _history(conn)
        command.upgrade(cfg, _POST)
        conn.commit()
        assert _INDEX in _sqlite_indexes(conn)
        sql = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE name = :n"), {"n": _INDEX}
        ).scalar_one()
        assert "hub_seq IS NOT NULL" in sql
        command.downgrade(cfg, _PRE)
        conn.commit()
        assert _INDEX not in _sqlite_indexes(conn)
        command.upgrade(cfg, _POST)
        conn.commit()
        assert _INDEX in _sqlite_indexes(conn)
        assert _history(conn) == history


def _on_partitions(engine: Engine) -> tuple[int, int]:
    """(partitions of audit_log, of them with the index's child)."""
    with engine.connect() as c:
        parts = c.execute(
            text(
                "SELECT count(*) FROM pg_inherits i JOIN pg_class p"
                " ON p.oid = i.inhparent WHERE p.relname = 'audit_log'"
            )
        ).scalar_one()
        indexed = c.execute(
            text(
                "SELECT count(*) FROM pg_inherits i JOIN pg_class p"
                " ON p.oid = i.inhparent WHERE p.relname = :n"
            ),
            {"n": _INDEX},
        ).scalar_one()
    return parts, indexed


@needs_pg
def test_postgres_partitioned_up_down_up_keeps_history(pg_schema: Engine) -> None:
    ensure_schema_current(pg_schema)  # partitioned, at head
    with pg_schema.begin() as c:
        c.execute(
            text(
                "INSERT INTO audit_log (id, action, entity_type, entity_id, "
                "timestamp, hub_seq) VALUES (:i, 'create', 'record', :e, now(), 1)"
            ),
            {"i": uuid.uuid4(), "e": uuid.uuid4()},
        )
        history = _history(c)
    parts, indexed = _on_partitions(pg_schema)
    assert parts > 0 and indexed == parts
    cfg = _alembic()
    with pg_schema.connect() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, _PRE)
        conn.commit()
    assert _on_partitions(pg_schema) == (parts, 0)
    with pg_schema.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _POST)
        conn.commit()
        assert _history(conn) == history
        where = conn.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = :n"), {"n": _INDEX}
        ).scalar_one()
    assert "hub_seq IS NOT NULL" in where
    assert _on_partitions(pg_schema) == (parts, parts)
