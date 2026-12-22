"""c3f8a1d6e9b4: format 1 runs and library workflows go, everything else stays."""

from __future__ import annotations

import uuid
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

_PRE = "d2a7f5c9e3b1"
_POST = "c3f8a1d6e9b4"
_AT = "2026-12-01"


def _config() -> Config:
    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "src/civex/db/migrations"))
    return cfg


def _item(conn, kind: str, name: str, version: int, content: str) -> None:
    item = uuid.uuid4().hex
    conn.execute(
        text(
            "INSERT INTO library_items (id, kind, name, content, sha256, size, version,"
            " triggers, pins, binary, published_at) VALUES (:id, :k, :n, :c, :sha, 1, :v,"
            " '[]', '{}', 0, :at)"
        ),
        {
            "id": item,
            "k": kind,
            "n": name,
            "c": content,
            "sha": item * 2,
            "v": version,
            "at": _AT,
        },
    )
    conn.execute(
        text(
            "INSERT INTO file_references (id, sha256, library_item_id)"
            " VALUES (:id, :sha, :item)"
        ),
        {"id": uuid.uuid4().hex, "sha": item * 2, "item": item},
    )


def _names(conn, table: str) -> list[str]:
    return sorted(conn.execute(text(f"SELECT name FROM {table}")).scalars())


def test_what_format_1_left_goes_and_the_rest_stays(tmp_path: Path) -> None:
    cfg = _config()
    with create_engine(f"sqlite:///{tmp_path / 'f.db'}").connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        job, batch = uuid.uuid4().hex, uuid.uuid4().hex
        conn.execute(
            text(
                "INSERT INTO workflow_jobs (id, workflow_name, trigger, status, depth,"
                " created_at, warning_count) VALUES (:j, 'old', 'manual', 'review', 0,"
                " :at, 1)"
            ),
            {"j": job, "at": _AT},
        )
        for sql in (
            "INSERT INTO step_executions (id, job_id, position, step_id, plugin, status)"
            " VALUES (:x, :j, 0, 's', 'civex.table@1', 'success')",
            "INSERT INTO job_warnings (job_id, position, step_id, level, message)"
            " VALUES (:j, 0, 's', 'warn', 'm')",
            "INSERT INTO job_affected_records (job_id, record_id) VALUES (:j, :x)",
            "INSERT INTO file_references (id, sha256, job_id) VALUES (:x, 'a', :j)",
        ):
            conn.execute(text(sql), {"j": job, "x": uuid.uuid4().hex})
        conn.execute(
            text(
                "INSERT INTO audit_batches (id, kind, label, ref, created_at)"
                " VALUES (:b, 'workflow', 'old', :j, :at)"
            ),
            {"b": batch, "j": job, "at": _AT},
        )
        _item(conn, "workflow", "old", 1, "steps: []")
        _item(conn, "workflow", "old", 2, "format: 1\nsteps: []")
        _item(conn, "script", "steps/old/a.py", 1, "pass")
        _item(conn, "script", "steps/older/a.py", 1, "pass")
        _item(conn, "workflow", "new", 1, "steps: []")
        _item(conn, "workflow", "new", 2, "format: 2\nsteps: []")
        _item(conn, "script", "steps/new/a.py", 1, "pass")
        _item(conn, "workflow", "broken", 1, "steps: [")
        for name, version in (("old", 2), ("new", 2), ("broken", 1)):
            conn.execute(
                text(
                    "INSERT INTO workflow_running (name, version, enabled, changed_at)"
                    " VALUES (:n, :v, 1, :at)"
                ),
                {"n": name, "v": version, "at": _AT},
            )
            conn.execute(
                text(
                    "INSERT INTO workflow_changes (id, name, kind, at)"
                    " VALUES (:x, :n, 'on', :at)"
                ),
                {"x": uuid.uuid4().hex, "n": name, "at": _AT},
            )
        conn.commit()

        command.upgrade(cfg, _POST)
        conn.commit()

        for table in (
            "workflow_jobs",
            "step_executions",
            "job_warnings",
            "job_affected_records",
        ):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table
        kept = ["broken", "new", "steps/new/a.py", "steps/older/a.py"]
        assert _names(conn, "library_items") == kept
        assert conn.scalar(text("SELECT count(*) FROM file_references")) == len(kept)
        assert _names(conn, "workflow_running") == ["broken", "new"]
        assert _names(conn, "workflow_changes") == ["broken", "new"]
        # What the run did to records is still history, as one event.
        assert conn.scalar(text("SELECT ref FROM audit_batches")) == job

        command.downgrade(cfg, _PRE)
        conn.commit()
        columns = {c["name"] for c in inspect(conn).get_columns("step_executions")}
        assert "provenance" not in columns
        command.upgrade(cfg, _POST)
