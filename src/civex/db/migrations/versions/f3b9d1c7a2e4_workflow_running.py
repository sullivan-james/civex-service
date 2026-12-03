"""workflow_running / workflow_changes: the version of a workflow that runs is chosen

On a host that keeps workflows in its library, which version runs (and whether
it is on) was the newest one saved, with its `enabled:` line. It is now a row of
`workflow_running`, changed only by a person (or a save in the host's editor),
and every change is a row of `workflow_changes`. Each workflow already in the
library starts on its newest version, on or off as that version's text says.

Revision ID: f3b9d1c7a2e4
Revises: b6e2d9a4c7f1
Create Date: 2026-12-02 12:00:00.000000
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "f3b9d1c7a2e4"
down_revision: Union[str, None] = "b6e2d9a4c7f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OFF = re.compile(r"^enabled\s*:\s*(false|no|off)\s*(#.*)?$", re.M | re.I)


def upgrade() -> None:
    op.create_table(
        "workflow_running",
        sa.Column("name", sa.String(100), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("changed_by", sa.String(100), nullable=True),
        sa.Column(
            "changed_at", civex.db.models._UTCDateTime(timezone=True), nullable=False
        ),
    )
    op.create_table(
        "workflow_changes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("from_version", sa.Integer(), nullable=True),
        sa.Column("to_version", sa.Integer(), nullable=True),
        sa.Column("by", sa.String(100), nullable=True),
        sa.Column("at", civex.db.models._UTCDateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workflow_changes_name_at", "workflow_changes", ["name", "at"])
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT name, version, content FROM library_items l "
            "WHERE kind = 'workflow' AND version = ("
            "  SELECT max(version) FROM library_items m "
            "  WHERE m.kind = 'workflow' AND m.name = l.name)"
        )
    ).fetchall()
    running = sa.table(
        "workflow_running",
        sa.column("name", sa.String()),
        sa.column("version", sa.Integer()),
        sa.column("enabled", sa.Boolean()),
        sa.column("changed_by", sa.String()),
        sa.column("changed_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(timezone.utc)
    if rows:
        op.bulk_insert(
            running,
            [
                {
                    "name": name,
                    "version": version,
                    "enabled": not _OFF.search(content or ""),
                    "changed_by": None,
                    "changed_at": now,
                }
                for name, version, content in rows
            ],
        )


def downgrade() -> None:
    op.drop_index("ix_workflow_changes_name_at", table_name="workflow_changes")
    op.drop_table("workflow_changes")
    op.drop_table("workflow_running")
