"""b5d1f7a3c9e2: a release's query scope says `collection` (and back)."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine

from civex.db.models import _JSON


_PRE = "a8e4c2f6d1b9"
_POST = "b5d1f7a3c9e2"

_releases = sa.table(
    "releases",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("title", sa.String()),
    sa.column("authors", _JSON),
    sa.column("scope", _JSON),
    sa.column("keywords", _JSON),
    sa.column("content_hash", sa.String()),
    sa.column("bundle_sha256", sa.String()),
    sa.column("bundle_size", sa.BigInteger()),
    sa.column("counts", _JSON),
    sa.column("civex_version", sa.String()),
    sa.column("created_at", sa.DateTime()),
)


def _scopes(conn) -> list[dict]:
    rows = conn.execute(sa.select(_releases.c.scope).order_by(_releases.c.name))
    return [s for s in rows.scalars().all()]


def test_a_release_query_scope_names_its_collection(
    migration_engine: Engine, alembic_cfg: Config
) -> None:
    cfg = alembic_cfg
    queried = {"query": {"dataset": "study", "schema": "sample"}, "below": True}
    whole = {"collections": ["study"]}
    with migration_engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        for name, scope in (("a", queried), ("b", whole)):
            conn.execute(
                _releases.insert().values(
                    id=uuid.uuid4(),
                    name=name,
                    title="T",
                    authors=[],
                    scope=scope,
                    keywords=[],
                    content_hash="sha256:x",
                    bundle_sha256="x",
                    bundle_size=0,
                    counts={},
                    civex_version="2",
                    created_at=datetime(2026, 12, 1),
                )
            )
        conn.commit()

        command.upgrade(cfg, _POST)
        conn.commit()
        assert _scopes(conn) == [
            {"query": {"collection": "study", "schema": "sample"}, "below": True},
            whole,
        ]

        command.downgrade(cfg, _PRE)
        conn.commit()
        assert _scopes(conn) == [queried, whole]
