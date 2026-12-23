"""Workflow format 2: a step says what its result came from, and what format 1
left is removed

`step_executions.provenance`: the hash of the task a step ran, what it looked up
in the project, and where its time went.

Runs of format 1 workflows are deleted, waiting and held ones too: their steps,
inputs and outputs are in shapes nothing reads any more. So are the format 1
workflows a library holds, with the files of their folders, and what said which
of them ran. What the runs did to records stays, in history. A workflow file in
a project's own folder is never touched: it is shown as one to rewrite. An item
of the library that can't be read is left as it is.

The downgrade takes the column away; what was deleted does not come back.

Revision ID: c3f8a1d6e9b4
Revises: d2a7f5c9e3b1
Create Date: 2026-12-23 12:00:00.000000
"""

from __future__ import annotations

from typing import Any, Sequence, Union

import sqlalchemy as sa
import yaml
from alembic import op

import civex.db.models

revision: str = "c3f8a1d6e9b4"
down_revision: Union[str, None] = "d2a7f5c9e3b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON

_items = sa.table(
    "library_items",
    sa.column("id", sa.Uuid()),
    sa.column("kind", sa.String()),
    sa.column("name", sa.String()),
    sa.column("version", sa.Integer()),
    sa.column("content", sa.Text()),
)
_running = sa.table("workflow_running", sa.column("name", sa.String()))
_changes = sa.table("workflow_changes", sa.column("name", sa.String()))
_refs = sa.table(
    "file_references",
    sa.column("job_id", sa.Uuid()),
    sa.column("library_item_id", sa.Uuid()),
)


def upgrade() -> None:
    with op.batch_alter_table("step_executions") as batch:
        batch.add_column(sa.Column("provenance", _JSON, nullable=True))
    conn = op.get_bind()
    conn.execute(sa.delete(_refs).where(_refs.c.job_id.is_not(None)))
    for table in (
        "step_executions",
        "job_warnings",
        "job_affected_records",
        "job_affected_schemas",
        "workflow_jobs",
    ):
        conn.execute(sa.delete(sa.table(table)))
    _clear_library(conn)


def _clear_library(conn: sa.Connection) -> None:
    """Delete the versions of workflows that are format 1 and, for a workflow
    with no version left, its folder's files and what said it ran."""
    old: list[Any] = []
    gone: set[str] = set()
    names = sa.select(_items.c.name).where(_items.c.kind == "workflow").distinct()
    for name in conn.execute(names).scalars().all():
        versions = conn.execute(
            sa.select(_items.c.id, _items.c.content).where(
                _items.c.kind == "workflow", _items.c.name == name
            )
        ).all()
        format_1 = [v.id for v in versions if _is_format_1(v.content)]
        old += format_1
        if len(format_1) == len(versions):
            gone.add(name)
    for name in gone:
        folder = f"steps/{name}/"
        old += conn.execute(
            sa.select(_items.c.id).where(
                _items.c.kind == "script",
                sa.func.substr(_items.c.name, 1, len(folder)) == folder,
            )
        ).scalars()
        conn.execute(sa.delete(_running).where(_running.c.name == name))
        conn.execute(sa.delete(_changes).where(_changes.c.name == name))
    for item in old:
        conn.execute(sa.delete(_refs).where(_refs.c.library_item_id == item))
        conn.execute(sa.delete(_items).where(_items.c.id == item))
    # A workflow that keeps some versions may have been running one that went.
    conn.execute(
        sa.text(
            "DELETE FROM workflow_running WHERE NOT EXISTS (SELECT 1 FROM "
            "library_items i WHERE i.kind = 'workflow' AND "
            "i.name = workflow_running.name AND i.version = workflow_running.version)"
        )
    )


def _is_format_1(content: str) -> bool:
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError:
        return False
    return isinstance(data, dict) and str(data.get("format", 1)) == "1"


def downgrade() -> None:
    with op.batch_alter_table("step_executions") as batch:
        batch.drop_column("provenance")
