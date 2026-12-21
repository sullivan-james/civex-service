"""a6e3c9d1f4b7: every release made before offers the default views, with
descriptions."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine

from civex.db.models import _JSON
from civex.domain import release_views

_PRE = "b2c7e4a9d3f1"
_POST = "a6e3c9d1f4b7"

_releases = sa.table(
    "releases",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("title", sa.String()),
    sa.column("citation", _JSON),
    sa.column("scope", _JSON),
    sa.column("content_hash", sa.String()),
    sa.column("bundle_sha256", sa.String()),
    sa.column("bundle_size", sa.BigInteger()),
    sa.column("counts", _JSON),
    sa.column("civex_version", sa.String()),
    sa.column("created_at", sa.DateTime()),
)
_after = sa.table(
    "releases",
    sa.column("name", sa.String()),
    sa.column("views", _JSON),
    sa.column("descriptions", sa.Boolean()),
)


def test_releases_made_before_offer_the_default_views(
    migration_engine: Engine, alembic_cfg: Config
) -> None:
    cfg = alembic_cfg
    with migration_engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        conn.execute(
            _releases.insert().values(
                id=uuid.uuid4(),
                name="v1",
                title="Survey",
                citation={},
                scope={},
                content_hash="sha256:x",
                bundle_sha256="x",
                bundle_size=0,
                counts={},
                civex_version="2",
                created_at=datetime(2026, 1, 1),
            )
        )
        conn.commit()
        command.upgrade(cfg, _POST)
        conn.commit()
        got = dict(conn.execute(sa.select(_after.c.name, _after.c.views)).all())
        assert got == {"v1": list(release_views.DEFAULT)}
        # ... with descriptions, as every view gave them before.
        assert conn.execute(sa.select(_after.c.descriptions)).scalar() is True
        command.downgrade(cfg, _PRE)
        conn.commit()
