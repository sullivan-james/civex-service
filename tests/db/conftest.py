"""Shared by the data-migration tests: an empty database to migrate."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.engine import Engine

_PG_URL = os.environ.get("CIVEX_TEST_POSTGRES_URL")


@pytest.fixture()
def alembic_cfg() -> Config:
    """Alembic, pointed at civex's own migrations."""
    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "src/civex/db/migrations"))
    return cfg


@pytest.fixture(params=["sqlite", "postgresql"])
def migration_engine(request, tmp_path: Path) -> Iterator[Engine]:
    """An empty database on SQLite, and on PostgreSQL when
    CIVEX_TEST_POSTGRES_URL is set (a schema of its own, dropped afterwards)."""
    if request.param == "sqlite":
        eng = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
        yield eng
        eng.dispose()
        return
    if not _PG_URL:
        pytest.skip("set CIVEX_TEST_POSTGRES_URL to run on PostgreSQL")
    schema = f"mig_{uuid.uuid4().hex[:12]}"
    admin = sa.create_engine(_PG_URL)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    eng = sa.create_engine(_PG_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield eng
    finally:
        eng.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()
