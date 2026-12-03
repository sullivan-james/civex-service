"""sync_meta.stores_files: the kinds of file a device's authority stores

Revision ID: a4c7e2b9d6f3
Revises: d2a7f4c9e3b8
Create Date: 2026-12-01 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4c7e2b9d6f3"
down_revision: Union[str, None] = "d2a7f4c9e3b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("sync_meta") as batch:
        batch.add_column(sa.Column("stores_files", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sync_meta") as batch:
        batch.drop_column("stores_files")
