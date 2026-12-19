"""A release's query scope names its collection as `collection`

`RecordQuery.dataset` became `RecordQuery.collection`, and a release's scope
(and a capture's) keeps its query by those names: a stored `dataset` key
becomes `collection`.

Revision ID: b5d1f7a3c9e2
Revises: a8e4c2f6d1b9
Create Date: 2026-12-19 13:00:00.000000
"""

from __future__ import annotations

from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "b5d1f7a3c9e2"
down_revision: Union[str, None] = "a8e4c2f6d1b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON


def _renamed(scope: Any, old: str, new: str) -> Any:
    query = scope.get("query") if isinstance(scope, dict) else None
    if not isinstance(query, dict) or old not in query:
        return None
    query = {(new if k == old else k): v for k, v in query.items()}
    return {**scope, "query": query}


def _rename(old: str, new: str) -> None:
    bind = op.get_bind()
    for name in ("releases", "release_captures"):
        table = sa.table(name, sa.column("id", sa.Uuid()), sa.column("scope", _JSON))
        for row in bind.execute(sa.select(table.c.id, table.c.scope)).all():
            scope = _renamed(row.scope, old, new)
            if scope is not None:
                bind.execute(
                    table.update().where(table.c.id == row.id).values(scope=scope)
                )


def upgrade() -> None:
    _rename("dataset", "collection")


def downgrade() -> None:
    _rename("collection", "dataset")
