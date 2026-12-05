"""records: an index on live records by collection and kind

Revision ID: b4e7c2a9d5f1
Revises: f3b9d1c7a2e4
Create Date: 2026-12-04 12:00:00.000000

A collection's counts per kind (the explorer's tabs, `record-counts`) are then
read from the index alone instead of every record's row: on a project with a
quarter of a million records, a few megabytes instead of the whole table. On a
partitioned `records` PostgreSQL creates it on every partition.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4e7c2a9d5f1"
down_revision: Union[str, None] = "f3b9d1c7a2e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NAME = "ix_records_live_dataset_schema"


def upgrade() -> None:
    indexes = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("records")}
    if NAME not in indexes:
        op.create_index(
            NAME,
            "records",
            ["dataset_id", "schema_id"],
            postgresql_where=sa.text("deleted_at IS NULL"),
            sqlite_where=sa.text("deleted_at IS NULL"),
        )


def downgrade() -> None:
    op.drop_index(NAME, table_name="records")
