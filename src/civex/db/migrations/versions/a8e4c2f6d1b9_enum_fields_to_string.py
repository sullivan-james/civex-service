"""The legacy `enum` field type becomes `string`

`enum` was text restricted to a list (`choices`); `string` with `choices` is the
same thing, so the type goes. Fields of it become `string` and keep their
choices (the restriction has the same name). Their history is rewritten with
them, because a field entry naming a type civex no longer knows stops sync
(`domain/sync.unreadable_field_type`): every field entry's states and its
`dtype` change, and any kept conflict over a field's type.

Revision ID: a8e4c2f6d1b9
Revises: c3e8a1f5d7b2
Create Date: 2026-12-19 12:00:00.000000
"""

from __future__ import annotations

from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

import civex.db.models

revision: str = "a8e4c2f6d1b9"
down_revision: Union[str, None] = "c3e8a1f5d7b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JSON = civex.db.models._JSON
_OLD, _NEW = "enum", "string"


def _state(value: Any) -> tuple[Any, bool]:
    """A field's whole state with its type renamed, and whether it changed."""
    if isinstance(value, dict) and value.get("dtype") == _OLD:
        return {**value, "dtype": _NEW}, True
    return value, False


def _delta(value: Any) -> tuple[Any, bool]:
    """A field's change (`{path: {before, after}}`) with its type renamed."""
    change = value.get("dtype") if isinstance(value, dict) else None
    if not isinstance(change, dict) or _OLD not in (
        change.get("before"),
        change.get("after"),
    ):
        return value, False
    renamed = {k: _NEW if v == _OLD else v for k, v in change.items()}
    return {**value, "dtype": renamed}, True


def upgrade() -> None:
    op.execute(f"UPDATE fields SET dtype = '{_NEW}' WHERE dtype = '{_OLD}'")
    bind = op.get_bind()
    audit = sa.table(
        "audit_log",
        sa.column("id", sa.Uuid()),
        sa.column("entity_type", sa.String()),
        sa.column("old_data", _JSON),
        sa.column("new_data", _JSON),
        sa.column("delta", _JSON),
    )
    rows = bind.execute(
        sa.select(audit.c.id, audit.c.old_data, audit.c.new_data, audit.c.delta).where(
            audit.c.entity_type == "field"
        )
    ).all()
    for row in rows:
        old, a = _state(row.old_data)
        new, b = _state(row.new_data)
        delta, c = _delta(row.delta)
        if a or b or c:
            bind.execute(
                audit.update()
                .where(audit.c.id == row.id)
                .values(old_data=old, new_data=new, delta=delta)
            )
    conflicts = sa.table(
        "sync_conflicts",
        sa.column("id", sa.Uuid()),
        sa.column("entity_type", sa.String()),
        sa.column("field", sa.String()),
        sa.column("yours", _JSON),
        sa.column("theirs", _JSON),
        sa.column("base", _JSON),
    )
    kept = bind.execute(
        sa.select(
            conflicts.c.id,
            conflicts.c.field,
            conflicts.c.yours,
            conflicts.c.theirs,
            conflicts.c.base,
        ).where(conflicts.c.entity_type == "field")
    ).all()
    for kept_row in kept:
        values: dict[str, Any] = {}
        for name in ("yours", "theirs", "base"):
            value = getattr(kept_row, name)
            if value == _OLD and kept_row.field == "dtype":
                values[name] = _NEW
            else:
                renamed, changed = _state(value)
                if changed:
                    values[name] = renamed
        if values:
            bind.execute(
                conflicts.update().where(conflicts.c.id == kept_row.id).values(**values)
            )


def downgrade() -> None:
    # Nothing to undo: `string` with choices is what `enum` was.
    pass
