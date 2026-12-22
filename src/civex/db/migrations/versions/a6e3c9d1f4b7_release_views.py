"""A release says which views it offers (open standards it can be had in)
and whether descriptions go with it, and the code it holds for review

`releases.views`: the keys of the views every download and deposit of the
release gives (`domain.release_views`). Every release made before offers the
default set: the Civex copy, BagIt, Data Package and DataCite.
`releases.descriptions`: whether kinds' and fields' descriptions and terms go
with every view of it; yes for every release made before. `releases.code`:
the workflow files it holds (each with its hash and what the secret check
found), and `releases.code_confirmed`: who looked at them, when, and the hash
of what they saw. A release made before that holds workflows (and was not
yanked) gets `{"unread": true}`: its files are in its bundle, in the object
store, out of a migration's reach. It waits for its maker to look at them
(civex reads the listing from the bundle when the release is shown, and keeps
it when the maker confirms), one release at a time, so nothing is lost if it
stops part way.

Revision ID: a6e3c9d1f4b7
Revises: b2c7e4a9d3f1
Create Date: 2026-12-21 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "a6e3c9d1f4b7"
down_revision: Union[str, None] = "b2c7e4a9d3f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON
# domain.release_views.DEFAULT at this revision, copied so this migration
# never changes.
_DEFAULT = '["civex", "bagit", "datapackage", "datacite"]'
# deposit.CODE_UNREAD at this revision.
_UNREAD = {"unread": True}


def upgrade() -> None:
    with op.batch_alter_table("releases") as batch:
        batch.add_column(
            sa.Column(
                "views", _JSON, nullable=False, server_default=sa.text(f"'{_DEFAULT}'")
            )
        )
        batch.add_column(
            sa.Column(
                "descriptions", sa.Boolean(), nullable=False, server_default=sa.true()
            )
        )
        batch.add_column(sa.Column("code", _JSON, nullable=True))
        batch.add_column(sa.Column("code_confirmed", _JSON, nullable=True))
    releases = sa.table(
        "releases",
        sa.column("id", sa.Uuid()),
        sa.column("counts", _JSON),
        sa.column("yanked_at", sa.DateTime()),
        sa.column("code", _JSON),
    )
    conn = op.get_bind()
    rows = conn.execute(
        sa.select(releases.c.id, releases.c.counts)
        .where(releases.c.yanked_at.is_(None))
        .execution_options(yield_per=500)
    )
    holding = [
        rid
        for part in rows.partitions()
        for rid, counts in part
        if isinstance(counts, dict) and int(counts.get("workflows") or 0) > 0
    ]
    for at in range(0, len(holding), 500):
        conn.execute(
            releases.update()
            .where(releases.c.id.in_(holding[at : at + 500]))
            .values(code=_UNREAD)
        )


def downgrade() -> None:
    with op.batch_alter_table("releases") as batch:
        batch.drop_column("code_confirmed")
        batch.drop_column("code")
        batch.drop_column("descriptions")
        batch.drop_column("views")
