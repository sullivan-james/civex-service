"""audit_log: index on a thing's numbered changes in the authority's order

`ix_audit_log_entity_seq (entity_id, hub_seq) WHERE hub_seq IS NOT NULL`:
"this thing's numbered changes from number n on" (applying the authority's
entries for a thing, its collection trail, its latest change) becomes a range
read instead of reading every change to the thing. Unnumbered changes (a
device's own, not sent yet) are left out. On a partitioned `audit_log`
PostgreSQL creates it on every partition. Nothing is rewritten.

Revision ID: c9f4a2e6b8d1
Revises: a6e3c9d1f4b7
Create Date: 2026-12-23 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c9f4a2e6b8d1"
down_revision: Union[str, None] = "a6e3c9d1f4b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NUMBERED = sa.text("hub_seq IS NOT NULL")


def upgrade() -> None:
    indexes = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("audit_log")}
    if "ix_audit_log_entity_seq" not in indexes:
        op.create_index(
            "ix_audit_log_entity_seq",
            "audit_log",
            ["entity_id", "hub_seq"],
            postgresql_where=_NUMBERED,
            sqlite_where=_NUMBERED,
        )


def downgrade() -> None:
    op.drop_index("ix_audit_log_entity_seq", table_name="audit_log")
