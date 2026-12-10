"""release_captures / release_capture_records: a release taken when asked for

A host that makes a release some time after it was asked for takes a capture
first (`ReleaseService.capture`): the records the release will hold, copied as
they are, and the kinds, collections and field names of that moment, so the
release made later is the data as it was when it was asked for. Three new
tables (the copied rows UNLOGGED on PostgreSQL); nothing existing changes.

Revision ID: b7c4e1d9a2f6
Revises: f4c8a2e6b1d9
Create Date: 2026-12-10 22:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "b7c4e1d9a2f6"
down_revision: Union[str, None] = "f4c8a2e6b1d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON
_WHEN = civex.db.models._UTCDateTime


def upgrade() -> None:
    # The copied rows are scratch (see `models.UNLOGGED_TABLES`).
    scratch = ["UNLOGGED"] if op.get_bind().dialect.name == "postgresql" else []
    op.create_table(
        "release_captures",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", _WHEN(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=True),
        sa.Column("scope", _JSON, nullable=False),
        sa.Column("records", sa.BigInteger(), nullable=False),
        sa.Column("local_seq", sa.BigInteger(), nullable=True),
        sa.Column("feed_seq", sa.BigInteger(), nullable=True),
        sa.Column("structure", _JSON, nullable=False),
        sa.Column("schemas", _JSON, nullable=False),
        sa.Column("collections", _JSON, nullable=False),
        sa.Column("shapes", _JSON, nullable=False),
    )
    op.create_table(
        "release_capture_records",
        sa.Column(
            "capture_id",
            sa.Uuid(),
            sa.ForeignKey("release_captures.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("level", sa.Integer(), primary_key=True),
        sa.Column("created_at", _WHEN(timezone=True), primary_key=True),
        sa.Column("record_id", sa.Uuid(), primary_key=True),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("schema_id", sa.Uuid(), nullable=False),
        sa.Column("parent_record_id", sa.Uuid(), nullable=True),
        sa.Column("data", _JSON, nullable=False),
        sa.Column("updated_at", _WHEN(timezone=True), nullable=False),
        prefixes=scratch,
    )
    op.create_index(
        "ux_release_capture_records_record",
        "release_capture_records",
        ["capture_id", "record_id"],
        unique=True,
    )
    op.create_table(
        "release_capture_files",
        sa.Column(
            "capture_id",
            sa.Uuid(),
            sa.ForeignKey("release_captures.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("sha256", sa.String(64), primary_key=True),
        prefixes=scratch,
    )


def downgrade() -> None:
    op.drop_table("release_capture_files")
    op.drop_table("release_capture_records")
    op.drop_table("release_captures")
