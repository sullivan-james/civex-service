"""workflow_jobs.saving: what a run's saving refused, and what it holds for review

Revision ID: b6e2d9a4c7f1
Revises: a4c7e2b9d6f3
Create Date: 2026-12-02 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "b6e2d9a4c7f1"
down_revision: Union[str, None] = "a4c7e2b9d6f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("workflow_jobs") as batch:
        batch.add_column(
            sa.Column(
                "saving",
                sa.JSON().with_variant(JSONB(), "postgresql"),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("workflow_jobs") as batch:
        batch.drop_column("saving")
