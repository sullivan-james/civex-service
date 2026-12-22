"""a6e3c9d1f4b7: every release made before offers the default views, with
descriptions; one holding workflows waits for its code to be looked at."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine

from civex.db.models import _JSON
from civex.domain import release_views
from civex.domain.deposit import CODE_UNREAD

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
    sa.column("yanked_at", sa.DateTime()),
)
_after = sa.table(
    "releases",
    sa.column("name", sa.String()),
    sa.column("views", _JSON),
    sa.column("descriptions", sa.Boolean()),
    sa.column("code", _JSON),
)


def test_releases_made_before_offer_the_default_views(
    migration_engine: Engine, alembic_cfg: Config
) -> None:
    cfg = alembic_cfg
    with migration_engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        for name, counts, yanked in (
            ("v1", {}, None),
            ("v2", {"workflows": 2}, None),
            ("v3", {"workflows": 1}, datetime(2026, 2, 1)),
        ):
            conn.execute(
                _releases.insert().values(
                    id=uuid.uuid4(),
                    name=name,
                    title="Survey",
                    citation={},
                    scope={},
                    content_hash="sha256:" + name,
                    bundle_sha256=name,
                    bundle_size=0,
                    counts=counts,
                    civex_version="2",
                    created_at=datetime(2026, 1, 1),
                    yanked_at=yanked,
                )
            )
        conn.commit()
        command.upgrade(cfg, _POST)
        conn.commit()
        got = dict(conn.execute(sa.select(_after.c.name, _after.c.views)).all())
        assert got == dict.fromkeys(("v1", "v2", "v3"), list(release_views.DEFAULT))
        # Only the one holding workflows (and not yanked) waits for a look.
        code = dict(conn.execute(sa.select(_after.c.name, _after.c.code)).all())
        assert code == {"v1": None, "v2": CODE_UNREAD, "v3": None}
        # ... with descriptions, as every view gave them before.
        assert conn.execute(sa.select(_after.c.descriptions)).scalar() is True
        command.downgrade(cfg, _PRE)
        conn.commit()
        left = {c["name"] for c in sa.inspect(conn).get_columns("releases")}
        assert not left & {"views", "descriptions", "code", "code_confirmed"}
