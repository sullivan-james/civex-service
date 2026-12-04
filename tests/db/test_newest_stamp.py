"""The newest clock stamp is stored in sync_meta, not read as max(audit_log.hlc)
(migration e2b7d4a9c6f1, `civex.db.newest_stamp`)."""

from __future__ import annotations

import uuid
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, inspect, select, text

from civex.context import AppContext
from civex.db import newest_stamp
from civex.db.models import AuditLog, SyncMeta
from civex.repositories.local.audit_repo import LocalAuditRepository
from civex.repositories.local.sync_repo import LocalSyncRepository

_PRE = "c5a8d2f6e1b7"
_POST = "e2b7d4a9c6f1"


def _config() -> Config:
    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "src/civex/db/migrations"))
    return cfg


def _stored(session) -> str | None:
    return session.scalar(select(SyncMeta.last_hlc).where(SyncMeta.id == 1))


def test_the_migration_stores_the_newest_stamp_and_drops_the_index(
    tmp_path: Path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'c.db'}")
    cfg = _config()
    with engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        for stamp in ("0001796382503342.0000", "0001796382503999.0002", None):
            conn.execute(
                text(
                    "INSERT INTO audit_log (id, action, entity_type, entity_id,"
                    " timestamp, hlc) VALUES (:i, 'create', 'record', :e,"
                    " '2026-12-01 00:00:00', :h)"
                ),
                {"i": uuid.uuid4().hex, "e": uuid.uuid4().hex, "h": stamp},
            )
        conn.commit()

        command.upgrade(cfg, _POST)
        conn.commit()
        assert conn.execute(text("SELECT last_hlc FROM sync_meta")).scalar_one() == (
            "0001796382503999.0002"
        )
        assert "ix_audit_log_hlc" not in {
            i["name"] for i in inspect(conn).get_indexes("audit_log")
        }

        command.downgrade(cfg, _PRE)
        conn.commit()
        assert "ix_audit_log_hlc" in {
            i["name"] for i in inspect(conn).get_indexes("audit_log")
        }
        assert "last_hlc" not in {
            c["name"] for c in inspect(conn).get_columns("sync_meta")
        }


def test_a_stamp_is_stored_on_commit_and_forgotten_on_rollback(
    ctx: AppContext,
) -> None:
    session = ctx._session
    LocalSyncRepository(session).meta()
    session.commit()
    assert _stored(session) is None

    newest_stamp.note(session, "0001800000000000.0000")
    assert newest_stamp.newest(session) == "0001800000000000.0000"
    session.rollback()
    assert newest_stamp.newest(session) is None

    newest_stamp.note(session, "0001800000000005.0000")
    newest_stamp.note(session, "0001800000000001.0000")  # older: kept the newest
    session.commit()
    assert _stored(session) == "0001800000000005.0000"

    # never lowered
    newest_stamp.note(session, "0001700000000000.0000")
    session.commit()
    assert _stored(session) == "0001800000000005.0000"


def test_stamped_writes_keep_the_stored_stamp_at_the_newest_entry(
    ctx: AppContext,
) -> None:
    session = ctx._session
    sync = LocalSyncRepository(session)
    sync.meta()
    session.commit()
    repo = LocalAuditRepository(session, actor="a", device_id=uuid.uuid4())
    for _ in range(3):
        repo.log_change("create", "record", uuid.uuid4(), None, {"x": 1})
    repo.log_changes(
        "delete",
        "record",
        [(uuid.uuid4(), {"x": 1}, None) for _ in range(5)],
    )
    session.commit()
    newest_in_log = session.scalar(select(func.max(AuditLog.hlc)))
    assert newest_in_log is not None
    assert _stored(session) == newest_in_log == sync.latest_hlc()

    # a new repository (a new request) ticks from the stored stamp
    again = LocalAuditRepository(session, actor="a", device_id=uuid.uuid4())
    again.log_change("create", "record", uuid.uuid4(), None, {"x": 2})
    session.commit()
    assert _stored(session) > newest_in_log


def test_a_project_without_its_sync_row_gets_one_with_the_stamp(
    ctx: AppContext,
) -> None:
    session = ctx._session
    session.query(SyncMeta).delete()
    session.commit()
    newest_stamp.note(session, "0001800000000000.0000")
    session.commit()
    assert _stored(session) == "0001800000000000.0000"
