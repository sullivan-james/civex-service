"""library: plugins are gone

Revision ID: a1c7e9d3b582
Revises: e5b9a3c7d142
Create Date: 2026-11-30 12:00:00.000000

Custom plugins were removed. The library no longer holds items of kind
`plugin`, so those rows are deleted; the workflows that pinned their versions
keep only the pins of their own folder's files (`script:<path>`); and the
columns that described a plugin (`provides`, `needs`, `contract`) go. The
dashboard's "Failures by plugin" card is now "step_failures".
"""

from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "a1c7e9d3b582"
down_revision: Union[str, None] = "e5b9a3c7d142"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("library_items")}
    op.execute(sa.text("DELETE FROM library_items WHERE kind = 'plugin'"))
    rows = bind.execute(
        sa.text("SELECT id, pins FROM library_items WHERE kind = 'workflow'")
    ).fetchall()
    for row_id, pins in rows:
        if isinstance(pins, str):
            pins = json.loads(pins)
        kept = {k: v for k, v in (pins or {}).items() if k.startswith("script:")}
        if kept != (pins or {}):
            bind.execute(
                sa.text(
                    "UPDATE library_items SET pins = :pins WHERE id = :id"
                ).bindparams(sa.bindparam("pins", type_=_JSON)),
                {"pins": kept, "id": row_id},
            )
    cards_rows = bind.execute(sa.text("SELECT id, cards FROM dashboards")).fetchall()
    for row_id, cards in cards_rows:
        if isinstance(cards, str):
            cards = json.loads(cards)
        renamed = [
            {**c, "widget": "step_failures"}
            if isinstance(c, dict) and c.get("widget") == "plugin_failures"
            else c
            for c in (cards or [])
        ]
        if renamed != (cards or []):
            bind.execute(
                sa.text(
                    "UPDATE dashboards SET cards = :cards WHERE id = :id"
                ).bindparams(sa.bindparam("cards", type_=_JSON)),
                {"cards": renamed, "id": row_id},
            )
    with op.batch_alter_table("library_items") as batch:
        for name in ("provides", "needs", "contract"):
            if name in columns:
                batch.drop_column(name)


def downgrade() -> None:
    with op.batch_alter_table("library_items") as batch:
        batch.add_column(sa.Column("provides", sa.String(200), nullable=True))
        batch.add_column(
            sa.Column("needs", _JSON, nullable=False, server_default=sa.text("'[]'"))
        )
        batch.add_column(sa.Column("contract", _JSON, nullable=True))
