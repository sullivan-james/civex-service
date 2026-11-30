"""Warnings a workflow run left: job_warnings and workflow_jobs.warning_count

`civex warn` lets a step go on but flag something; `civex fail` stops it with a
message. The notes are kept per run (and per record they name), and a run keeps
a count so a list can tell "completed with warnings" from a clean run.

Revision ID: b3e8d2f4a6c1
Revises: a1c7e9d3b582
Create Date: 2026-11-30 00:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b3e8d2f4a6c1"
down_revision: Union[str, None] = "a1c7e9d3b582"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    columns = {c["name"] for c in insp.get_columns("workflow_jobs")}
    if "warning_count" not in columns:
        with op.batch_alter_table("workflow_jobs") as batch:
            batch.add_column(
                sa.Column(
                    "warning_count",
                    sa.Integer(),
                    nullable=False,
                    server_default="0",
                )
            )
    if "job_warnings" not in insp.get_table_names():
        op.create_table(
            "job_warnings",
            sa.Column("job_id", sa.Uuid(), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("step_id", sa.String(length=255), nullable=False),
            sa.Column("level", sa.String(length=10), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("record_id", sa.String(length=64), nullable=True),
            sa.ForeignKeyConstraint(
                ["job_id"], ["workflow_jobs.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("job_id", "position"),
        )
        op.create_index("ix_job_warnings_record", "job_warnings", ["record_id"])


def downgrade() -> None:
    op.drop_index("ix_job_warnings_record", table_name="job_warnings")
    op.drop_table("job_warnings")
    with op.batch_alter_table("workflow_jobs") as batch:
        batch.drop_column("warning_count")
