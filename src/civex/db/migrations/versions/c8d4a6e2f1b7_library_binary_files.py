"""library: files that are not text, kept as bytes in the object store

A library version may be a file of a workflow's folder that is not editable text (a
JAR, a model): the row holds path, hash and size and `binary`, the bytes are in the
object store, and the version is a fourth kind of owner in `file_references` (beside a
record, a workflow run and a release), so garbage collection frees the bytes once no
version of any item names them.

Revision ID: c8d4a6e2f1b7
Revises: b3e8d2f4a6c1
Create Date: 2026-11-30 00:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c8d4a6e2f1b7"
down_revision: Union[str, None] = "b3e8d2f4a6c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FOUR = (
    "(CASE WHEN record_id IS NULL THEN 0 ELSE 1 END"
    " + CASE WHEN job_id IS NULL THEN 0 ELSE 1 END"
    " + CASE WHEN release_id IS NULL THEN 0 ELSE 1 END"
    " + CASE WHEN library_item_id IS NULL THEN 0 ELSE 1 END) = 1"
)
_THREE = (
    "(CASE WHEN record_id IS NULL THEN 0 ELSE 1 END"
    " + CASE WHEN job_id IS NULL THEN 0 ELSE 1 END"
    " + CASE WHEN release_id IS NULL THEN 0 ELSE 1 END) = 1"
)


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("library_items")}
    if "binary" in cols:
        return
    with op.batch_alter_table("library_items") as batch:
        batch.add_column(
            sa.Column("binary", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    with op.batch_alter_table("file_references") as batch:
        batch.add_column(sa.Column("library_item_id", sa.Uuid(), nullable=True))
        batch.drop_constraint("ck_file_references_one_owner", type_="check")
        batch.create_check_constraint("ck_file_references_one_owner", _FOUR)
        batch.create_foreign_key(
            "fk_file_references_library",
            "library_items",
            ["library_item_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_unique_constraint(
            "uq_file_refs_library_sha", ["library_item_id", "sha256"]
        )


def downgrade() -> None:
    op.execute("DELETE FROM file_references WHERE library_item_id IS NOT NULL")
    op.execute("DELETE FROM library_items WHERE binary")
    with op.batch_alter_table("file_references") as batch:
        batch.drop_constraint("uq_file_refs_library_sha", type_="unique")
        batch.drop_constraint("fk_file_references_library", type_="foreignkey")
        batch.drop_constraint("ck_file_references_one_owner", type_="check")
        batch.create_check_constraint("ck_file_references_one_owner", _THREE)
        batch.drop_column("library_item_id")
    with op.batch_alter_table("library_items") as batch:
        batch.drop_column("binary")
