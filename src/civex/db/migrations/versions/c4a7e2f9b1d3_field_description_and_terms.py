"""A field's description, and a term (an IRI) on fields and schemas

`fields.description` is free text about what a field holds, as schemas
already have. `term` (on both) names the concept in a shared vocabulary that
a field or kind of record stands for, as an absolute IRI. All nullable with
no backfill: none means none given.

Revision ID: c4a7e2f9b1d3
Revises: b5d1f7a3c9e2
Create Date: 2026-12-19 18:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4a7e2f9b1d3"
down_revision: Union[str, None] = "b5d1f7a3c9e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("schemas", schema=None) as batch_op:
        batch_op.add_column(sa.Column("term", sa.String(length=2048), nullable=True))
    with op.batch_alter_table("fields", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("description", sa.String(length=1000), nullable=True)
        )
        batch_op.add_column(sa.Column("term", sa.String(length=2048), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("fields", schema=None) as batch_op:
        batch_op.drop_column("term")
        batch_op.drop_column("description")
    with op.batch_alter_table("schemas", schema=None) as batch_op:
        batch_op.drop_column("term")
