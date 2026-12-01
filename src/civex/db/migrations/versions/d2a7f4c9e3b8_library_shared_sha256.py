"""library: a workflow's hash without its `enabled:` line

Whether a workflow is on is each place's own, never part of what was shared, so a
computer's copy is matched against a library version by the hash of the text without
its top-level `enabled:` line (`shared_sha256`). Filled in here for the workflow
versions already kept.

Revision ID: d2a7f4c9e3b8
Revises: c8d4a6e2f1b7
Create Date: 2026-12-01 00:00:00.000000
"""

from __future__ import annotations

import hashlib
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d2a7f4c9e3b8"
down_revision: Union[str, None] = "c8d4a6e2f1b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# As `civex.workflows.definition.strip_enabled_text` (copied: a migration does not
# follow the code after it).
_ENABLED = re.compile(r"(?m)^enabled\s*:.*\n?")


def upgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("library_items")}
    if "shared_sha256" not in cols:
        with op.batch_alter_table("library_items") as batch:
            batch.add_column(sa.Column("shared_sha256", sa.String(64), nullable=True))
    items = sa.table(
        "library_items",
        sa.column("id", sa.Uuid()),
        sa.column("kind", sa.String()),
        sa.column("content", sa.Text()),
        sa.column("shared_sha256", sa.String()),
    )
    ids = [
        row.id
        for row in bind.execute(
            sa.select(items.c.id).where(
                items.c.kind == "workflow", items.c.shared_sha256.is_(None)
            )
        )
    ]
    for at in range(0, len(ids), 200):  # a few versions' text at a time
        rows = bind.execute(
            sa.select(items.c.id, items.c.content).where(
                items.c.id.in_(ids[at : at + 200])
            )
        ).all()
        for row in rows:
            text = _ENABLED.sub("", row.content or "")
            bind.execute(
                items.update()
                .where(items.c.id == row.id)
                .values(shared_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())
            )


def downgrade() -> None:
    with op.batch_alter_table("library_items") as batch:
        batch.drop_column("shared_sha256")
