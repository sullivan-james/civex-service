"""audit_log.base_seq: a record's delete says how far into the feed it was made

A record's delete no longer carries the record's values (they stay in the
soft-deleted row); whether the record was changed since is judged by feed
number: the deleting copy's position, kept here until the delete is sent and
by the authority with the entry. Nullable, no default: on PostgreSQL adding it
rewrites nothing.

Revision ID: f4c8a2e6b1d9
Revises: e2b7d4a9c6f1
Create Date: 2026-12-04 23:30:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4c8a2e6b1d9"
down_revision: Union[str, None] = "e2b7d4a9c6f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("audit_log") as batch:
        batch.add_column(sa.Column("base_seq", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("audit_log") as batch:
        batch.drop_column("base_seq")
