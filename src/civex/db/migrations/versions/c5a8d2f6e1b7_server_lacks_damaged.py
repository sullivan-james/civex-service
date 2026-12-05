"""server_lacks: a file the server sent with the wrong content

Revision ID: c5a8d2f6e1b7
Revises: b4e7c2a9d5f1
Create Date: 2026-12-04 18:00:00.000000

A download whose bytes do not hash to the file's name is noted here as damaged
(not as missing), so it waits out its own backoff and the rest keep coming.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5a8d2f6e1b7"
down_revision: Union[str, None] = "b4e7c2a9d5f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("server_lacks") as batch:
        batch.add_column(
            sa.Column(
                "damaged", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("server_lacks") as batch:
        batch.drop_column("damaged")
