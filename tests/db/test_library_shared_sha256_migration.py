"""d2a7f4c9e3b8: a workflow version kept before is matched without its `enabled:` line."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

_PRE = "c8d4a6e2f1b7"
_POST = "d2a7f4c9e3b8"


def _config() -> Config:
    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "src/civex/db/migrations"))
    return cfg


def _add(conn, kind: str, name: str, content: str) -> None:
    conn.execute(
        text(
            "INSERT INTO library_items (id, kind, name, content, sha256, size, "
            "version, triggers, pins, published_at) VALUES (:id, :k, :n, :c, :sha, "
            ":size, 1, '[]', '{}', '2026-11-30')"
        ),
        {
            "id": uuid.uuid4().hex,
            "k": kind,
            "n": name,
            "c": content,
            "sha": hashlib.sha256(content.encode()).hexdigest(),
            "size": len(content),
        },
    )


def test_kept_workflow_versions_get_the_hash_they_are_matched_by(
    tmp_path: Path,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'l.db'}")
    cfg = _config()
    with engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        _add(conn, "workflow", "tidy", "enabled: true\nname: tidy\nsteps: []\n")
        _add(conn, "script", "steps/tidy/a.py", "enabled: true\n")
        conn.commit()

        command.upgrade(cfg, _POST)
        conn.commit()
        found = dict(
            conn.execute(text("SELECT kind, shared_sha256 FROM library_items")).all()
        )
        assert found == {
            "workflow": hashlib.sha256(b"name: tidy\nsteps: []\n").hexdigest(),
            "script": None,
        }

        command.downgrade(cfg, _PRE)
        conn.commit()
        assert "shared_sha256" not in {
            c["name"] for c in inspect(conn).get_columns("library_items")
        }
