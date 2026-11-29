"""workflow_jobs: record_id may be empty

Revision ID: e5b9a3c7d142
Revises: b7c2e5a9d134
Create Date: 2026-11-30 09:00:00.000000

A run started by a schedule need not be about a record, so a job's record is
optional.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5b9a3c7d142"
down_revision: Union[str, None] = "b7c2e5a9d134"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("workflow_jobs", schema=None) as batch_op:
        batch_op.alter_column("record_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM workflow_jobs WHERE record_id IS NULL")
    with op.batch_alter_table("workflow_jobs", schema=None) as batch_op:
        batch_op.alter_column("record_id", existing_type=sa.Uuid(), nullable=False)
