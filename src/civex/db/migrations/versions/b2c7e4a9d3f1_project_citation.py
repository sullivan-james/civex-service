"""The project's citation, typed; each release keeps a frozen copy of it

A new one-row table `project_citation` holds the project's citation
(`domain.citation.Citation`). A release's `authors`, `licence` and `keywords`
become its `citation`: authors `{name, orcid, affiliation}` are split into
given and family names once, here (`Family, Given` or `Given Family`; one
word is an organisation), a licence that has an SPDX id's shape becomes its
id and any other its name. The project's citation starts as the newest
release's, title and description included.

Revision ID: b2c7e4a9d3f1
Revises: e7d3b9c5a2f8
Create Date: 2026-12-20 10:00:00.000000
"""

from __future__ import annotations

import re
from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "b2c7e4a9d3f1"
down_revision: Union[str, None] = "e7d3b9c5a2f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON
_UTC = civex.db.models._UTCDateTime

_SPDX = re.compile(r"^(?:LicenseRef-)?[A-Za-z0-9][A-Za-z0-9.-]*\+?$")


def _creator(author: Any) -> dict[str, Any] | None:
    """An old author as a creator (the one place a name is ever split)."""
    if isinstance(author, str):
        author = {"name": author}
    if not isinstance(author, dict):
        return None
    name = " ".join(str(author.get("name") or "").split())
    if not name:
        return None
    if "," in name:
        family, _, given = name.partition(",")
    else:
        given, _, family = name.rpartition(" ")
    family, given = family.strip(), given.strip()
    out: dict[str, Any]
    if family and given:
        out = {"type": "person", "given": given, "family": family}
        if author.get("orcid"):
            out["orcid"] = str(author["orcid"]).upper()
    else:
        out = {"type": "organisation", "name": name}
    if author.get("affiliation"):
        out["affiliations"] = [{"name": str(author["affiliation"])}]
    return out


def _licence(text: Any) -> dict[str, str] | None:
    text = str(text or "").strip()
    if not text:
        return None
    return {"spdx_id": text} if _SPDX.match(text) else {"name": text}


def _citation(authors: Any, licence: Any, keywords: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    creators = [c for c in (_creator(a) for a in authors or []) if c]
    if creators:
        out["creators"] = creators
    lic = _licence(licence)
    if lic:
        out["licence"] = lic
    if keywords:
        out["keywords"] = list(keywords)
    out["resource_type"] = "Dataset"
    return out


def upgrade() -> None:
    op.create_table(
        "project_citation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("citation", _JSON, nullable=False),
        sa.Column("updated_at", _UTC(), nullable=True),
        sa.Column("updated_by", sa.String(length=200), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("releases", schema=None) as batch_op:
        batch_op.add_column(sa.Column("citation", _JSON, nullable=True))

    releases = sa.table(
        "releases",
        sa.column("id", sa.Uuid()),
        sa.column("title", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("authors", _JSON),
        sa.column("licence", sa.String()),
        sa.column("keywords", _JSON),
        sa.column("citation", _JSON),
        sa.column("created_at", _UTC()),
    )
    conn = op.get_bind()
    newest: dict[str, Any] | None = None
    rows = conn.execute(
        sa.select(
            releases.c.id,
            releases.c.title,
            releases.c.description,
            releases.c.authors,
            releases.c.licence,
            releases.c.keywords,
        ).order_by(releases.c.created_at)
    ).all()
    for row in rows:
        frozen = _citation(row.authors, row.licence, row.keywords)
        conn.execute(
            releases.update().where(releases.c.id == row.id).values(citation=frozen)
        )
        newest = {"title": row.title, **frozen}
        if row.description:
            newest["description"] = row.description
    if newest is not None:
        conn.execute(
            sa.table(
                "project_citation",
                sa.column("id", sa.Integer()),
                sa.column("citation", _JSON),
            )
            .insert()
            .values(id=1, citation=newest)
        )

    with op.batch_alter_table("releases", schema=None) as batch_op:
        batch_op.alter_column("citation", existing_type=_JSON, nullable=False)
        batch_op.drop_column("authors")
        batch_op.drop_column("licence")
        batch_op.drop_column("keywords")


def downgrade() -> None:
    with op.batch_alter_table("releases", schema=None) as batch_op:
        batch_op.add_column(sa.Column("authors", _JSON, nullable=True))
        batch_op.add_column(sa.Column("licence", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("keywords", _JSON, nullable=True))
    releases = sa.table(
        "releases",
        sa.column("id", sa.Uuid()),
        sa.column("authors", _JSON),
        sa.column("licence", sa.String()),
        sa.column("keywords", _JSON),
        sa.column("citation", _JSON),
    )
    conn = op.get_bind()
    for row in conn.execute(sa.select(releases.c.id, releases.c.citation)).all():
        c = row.citation or {}
        authors = []
        for p in c.get("creators") or []:
            name = (
                f"{p.get('given', '')} {p.get('family', '')}".strip()
                if p.get("type") == "person"
                else p.get("name", "")
            )
            a: dict[str, str] = {"name": name}
            if p.get("orcid"):
                a["orcid"] = p["orcid"]
            if p.get("affiliations"):
                a["affiliation"] = p["affiliations"][0]["name"]
            authors.append(a)
        lic = c.get("licence") or {}
        conn.execute(
            releases.update()
            .where(releases.c.id == row.id)
            .values(
                authors=authors,
                licence=lic.get("spdx_id") or lic.get("name"),
                keywords=c.get("keywords") or [],
            )
        )
    with op.batch_alter_table("releases", schema=None) as batch_op:
        batch_op.alter_column("authors", existing_type=_JSON, nullable=False)
        batch_op.alter_column("keywords", existing_type=_JSON, nullable=False)
        batch_op.drop_column("citation")
    op.drop_table("project_citation")
