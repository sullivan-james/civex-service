"""A copied project remembers where it came from (`sync_meta.derived_from`)

A project made from another's bundle or release keeps `{"project_id",
"release"}` of its origin. NULL for every project that exists: none of them
was recorded as a copy.

Revision ID: d8b2f6a4c1e7
Revises: c4a7e2f9b1d3
Create Date: 2026-12-19 19:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "d8b2f6a4c1e7"
down_revision: Union[str, None] = "c4a7e2f9b1d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON


def upgrade() -> None:
    with op.batch_alter_table("sync_meta", schema=None) as batch_op:
        batch_op.add_column(sa.Column("derived_from", _JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sync_meta", schema=None) as batch_op:
        batch_op.drop_column("derived_from")
