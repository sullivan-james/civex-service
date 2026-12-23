"""workflow_jobs.kept: the outputs a run keeps for people to download

Revision ID: a9d4c1f7e3b2
Revises: f4b1d8e2a6c7
Create Date: 2026-12-24 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "a9d4c1f7e3b2"
down_revision: Union[str, None] = "f4b1d8e2a6c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {
        c["name"] for c in sa.inspect(op.get_bind()).get_columns("workflow_jobs")
    }
    if "kept" not in columns:
        op.add_column(
            "workflow_jobs",
            sa.Column(
                "kept", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=True
            ),
        )


def downgrade() -> None:
    with op.batch_alter_table("workflow_jobs") as batch:
        batch.drop_column("kept")
