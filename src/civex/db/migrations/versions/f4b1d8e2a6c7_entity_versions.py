"""entity_versions, entity_departures: each synced thing's latest change

Empty tables: an authority fills them from its history the first time they are
needed (`repositories/local/_versions.py`), so a large project upgrades at once.

Revision ID: f4b1d8e2a6c7
Revises: c3f8a1d6e9b4
Create Date: 2026-12-23 16:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4b1d8e2a6c7"
down_revision: Union[str, None] = "c3f8a1d6e9b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    there = sa.inspect(op.get_bind())
    tables = set(there.get_table_names())
    if "entity_versions" not in tables:
        op.create_table(
            "entity_versions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("first_seq", sa.BigInteger(), nullable=False),
            sa.Column("last_seq", sa.BigInteger(), nullable=False),
            sa.Column("gone", sa.Boolean(), nullable=False),
            sa.Column("was_in", sa.Uuid(), nullable=True),
        )
        op.create_index("ix_entity_versions_seq", "entity_versions", ["last_seq", "id"])
    if "entity_departures" not in tables:
        op.create_table(
            "entity_departures",
            sa.Column("record_id", sa.Uuid(), primary_key=True),
            sa.Column("dataset_id", sa.Uuid(), primary_key=True),
            sa.Column("seq", sa.BigInteger(), nullable=False),
        )
        op.create_index(
            "ix_entity_departures_seq", "entity_departures", ["dataset_id", "seq"]
        )
    columns = {c["name"] for c in there.get_columns("sync_meta")}
    if "versions_to" not in columns:
        op.add_column("sync_meta", sa.Column("versions_to", sa.BigInteger()))
    if "versions_from" not in columns:
        op.add_column(
            "sync_meta",
            sa.Column(
                "versions_from", sa.BigInteger(), nullable=False, server_default="0"
            ),
        )


def downgrade() -> None:
    with op.batch_alter_table("sync_meta") as batch:
        batch.drop_column("versions_from")
        batch.drop_column("versions_to")
    op.drop_table("entity_departures")
    op.drop_table("entity_versions")
