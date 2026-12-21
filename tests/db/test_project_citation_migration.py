"""b2c7e4a9d3f1: a release's authors, licence and keywords become its frozen
citation; the project's citation starts as the newest release's."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine

from civex.db.models import _JSON

_PRE = "e7d3b9c5a2f8"
_POST = "b2c7e4a9d3f1"

_before = sa.table(
    "releases",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("title", sa.String()),
    sa.column("description", sa.Text()),
    sa.column("authors", _JSON),
    sa.column("licence", sa.String()),
    sa.column("scope", _JSON),
    sa.column("keywords", _JSON),
    sa.column("content_hash", sa.String()),
    sa.column("bundle_sha256", sa.String()),
    sa.column("bundle_size", sa.BigInteger()),
    sa.column("counts", _JSON),
    sa.column("civex_version", sa.String()),
    sa.column("created_at", sa.DateTime()),
    sa.column("published_at", sa.DateTime()),
    sa.column("yanked_at", sa.DateTime()),
)
_after = sa.table(
    "releases", sa.column("name", sa.String()), sa.column("citation", _JSON)
)
_project = sa.table(
    "project_citation", sa.column("id", sa.Integer()), sa.column("citation", _JSON)
)


def test_authors_are_split_once_and_the_newest_release_seeds_the_project(
    migration_engine: Engine, alembic_cfg: Config
) -> None:
    cfg = alembic_cfg
    rows = [
        (
            "v1",
            datetime(2026, 1, 1),
            [
                {
                    "name": "Ada Lovelace",
                    "orcid": "0000-0002-1825-009x",
                    "affiliation": "Uni",
                },
                {"name": "van der Berg, Jan"},
                {"name": "Cher"},
            ],
            "CC BY 4.0",
            ["seals"],
        ),
        ("v2", datetime(2026, 2, 1), [], "Our own terms", []),
        ("v3", datetime(2026, 3, 1), [], "CC0", []),
        (
            "v4",
            datetime(2026, 4, 1),
            [],
            "https://creativecommons.org/licenses/by-sa/4.0/",
            [],
        ),
    ]
    # v2 is the newest published release that was not yanked: v3 was never
    # published, v4 was yanked.
    published = {
        "v1": datetime(2026, 1, 2),
        "v2": datetime(2026, 2, 2),
        "v4": datetime(2026, 4, 2),
    }
    with migration_engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, _PRE)
        for name, when, authors, licence, keywords in rows:
            conn.execute(
                _before.insert().values(
                    id=uuid.uuid4(),
                    name=name,
                    title=f"Survey {name}",
                    description="Seals." if name == "v2" else None,
                    authors=authors,
                    licence=licence,
                    scope={},
                    keywords=keywords,
                    content_hash="sha256:x",
                    bundle_sha256="x",
                    bundle_size=0,
                    counts={},
                    civex_version="2",
                    created_at=when,
                    published_at=published.get(name),
                    yanked_at=datetime(2026, 5, 1) if name == "v4" else None,
                )
            )
        conn.commit()

        command.upgrade(cfg, _POST)
        conn.commit()

        got = dict(conn.execute(sa.select(_after.c.name, _after.c.citation)).all())
        assert got["v1"] == {
            "creators": [
                {
                    "type": "person",
                    "given": "Ada",
                    "family": "Lovelace",
                    "orcid": "0000-0002-1825-009X",
                    "affiliations": [{"name": "Uni"}],
                },
                {"type": "person", "given": "Jan", "family": "van der Berg"},
                {"type": "organisation", "name": "Cher"},
            ],
            "licence": {"spdx_id": "CC-BY-4.0"},
            "keywords": ["seals"],
            "resource_type": "Dataset",
        }
        assert got["v2"] == {
            "licence": {"name": "Our own terms"},
            "resource_type": "Dataset",
        }
        # A licence is read as the deposit code read it, so a deposit made
        # before keeps its Zenodo licence id.
        assert got["v3"]["licence"] == {"spdx_id": "CC0-1.0"}
        assert got["v4"]["licence"] == {"spdx_id": "CC-BY-SA-4.0"}
        (project,) = conn.execute(sa.select(_project.c.id, _project.c.citation)).all()
        assert project.id == 1
        assert project.citation == {
            "title": "Survey v2",
            "description": "Seals.",
            **got["v2"],
        }
        columns = {c["name"] for c in sa.inspect(conn).get_columns("releases")}
        assert (
            "citation" in columns and not {"authors", "licence", "keywords"} & columns
        )

        command.downgrade(cfg, _PRE)
        conn.commit()
        back = conn.execute(
            sa.select(_before.c.name, _before.c.authors, _before.c.licence)
        ).all()
        by_name = {r.name: r for r in back}
        assert by_name["v1"].authors[1] == {"name": "Jan van der Berg"}
        assert by_name["v2"].licence == "Our own terms"
