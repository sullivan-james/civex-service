"""sync_meta.last_hlc: the newest clock stamp, stored; audit_log.hlc unindexed

Every change stamped while a project syncs follows the newest stamp held. It
was read as `max(audit_log.hlc)`, which needed an index on `hlc`: one more
index entry per change, for one value. The value is now kept in `sync_meta`
(`civex.db.newest_stamp`), filled here from the log (while the index still
makes that one read quick), and the index goes.

Revision ID: e2b7d4a9c6f1
Revises: c5a8d2f6e1b7
Create Date: 2026-12-04 22:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e2b7d4a9c6f1"
down_revision: Union[str, None] = "c5a8d2f6e1b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("sync_meta") as batch:
        batch.add_column(sa.Column("last_hlc", sa.String(40), nullable=True))
    op.execute("UPDATE sync_meta SET last_hlc = (SELECT max(hlc) FROM audit_log)")
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # On a partitioned audit_log this drops every partition's index too.
        op.execute("DROP INDEX IF EXISTS ix_audit_log_hlc")
    elif "ix_audit_log_hlc" in {
        i["name"] for i in sa.inspect(bind).get_indexes("audit_log")
    }:
        op.drop_index("ix_audit_log_hlc", table_name="audit_log")


def downgrade() -> None:
    op.create_index("ix_audit_log_hlc", "audit_log", ["hlc"])
    with op.batch_alter_table("sync_meta") as batch:
        batch.drop_column("last_hlc")
