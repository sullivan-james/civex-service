"""sync_meta.log_mark: which change a device's cursor stands at

The authority says it with every page of the feed and is told it with the next
request, so a device notices an authority restored from a backup, whose numbers
mean other changes from then on.

Revision ID: d2a7f5c9e3b1
Revises: c9f4a2e6b8d1
Create Date: 2026-12-24 09:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d2a7f5c9e3b1"
down_revision: Union[str, None] = "c9f4a2e6b8d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("sync_meta")}
    if "log_mark" not in columns:
        op.add_column("sync_meta", sa.Column("log_mark", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("sync_meta", "log_mark")
