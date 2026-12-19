"""tracked_files: files Civex reads where they are on a tracked drive

One new table, this computer's only: the path, size, modification time and
hash of each file fingerprinted on a tracked drive. Nothing existing changes.

Revision ID: c3e8a1f5d7b2
Revises: b7c4e1d9a2f6
Create Date: 2026-12-19 02:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "c3e8a1f5d7b2"
down_revision: Union[str, None] = "b7c4e1d9a2f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_WHEN = civex.db.models._UTCDateTime


def upgrade() -> None:
    op.create_table(
        "tracked_files",
        sa.Column("volume", sa.String(255), primary_key=True),
        sa.Column("path", sa.Text(), primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("checked_at", _WHEN(timezone=True), nullable=False),
    )
    op.create_index("ix_tracked_files_sha", "tracked_files", ["volume", "sha256"])


def downgrade() -> None:
    op.drop_index("ix_tracked_files_sha", table_name="tracked_files")
    op.drop_table("tracked_files")
