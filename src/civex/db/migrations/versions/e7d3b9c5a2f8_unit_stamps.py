"""A device remembers the unit values not yet sent were entered in
(`sync_meta.unit_stamps`)

When a change from the authority gives a field another unit while changes not
yet sent give it values, the unit they were entered in is kept, so they are
sent stamped with it (`SyncEntry.units`). NULL for every project that exists.

Revision ID: e7d3b9c5a2f8
Revises: d8b2f6a4c1e7
Create Date: 2026-12-19 21:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "e7d3b9c5a2f8"
down_revision: Union[str, None] = "d8b2f6a4c1e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON


def upgrade() -> None:
    with op.batch_alter_table("sync_meta", schema=None) as batch_op:
        batch_op.add_column(sa.Column("unit_stamps", _JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sync_meta", schema=None) as batch_op:
        batch_op.drop_column("unit_stamps")
