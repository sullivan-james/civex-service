"""history: a new entry is always numbered after every entry there is

`audit_log.local_seq` is the order entries were written in. A project moved to
another database kept its numbers but not where the numbering had got to, so
what was written afterwards could be numbered below what was there before.

- SQLite: the trigger numbered an entry by its row number, which starts again
  in a new file. It now takes the highest number there is, plus one, read from
  an index (`ix_audit_log_local_seq`, made here; the table is not rebuilt).
- PostgreSQL: a sequence that is behind the highest number is moved up to it.
  Nothing is changed or locked where it isn't behind.

Numbers already given are left as they are, whichever database they are in:
which of two entries was written first can't be told from them for certain.

Note for later migrations: a batch rebuild of `audit_log` on SQLite drops the
trigger, so one must create this one again (not that of e8b4f2c6a917).

Revision ID: b8e5a1c4d7f2
Revises: a9d4c1f7e3b2
Create Date: 2026-12-31 22:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b8e5a1c4d7f2"
down_revision: Union[str, None] = "a9d4c1f7e3b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SQLITE_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_audit_log_local_seq ON audit_log (local_seq)"
)
_SQLITE_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS audit_log_local_seq
AFTER INSERT ON audit_log
FOR EACH ROW WHEN NEW.local_seq IS NULL
BEGIN
    UPDATE audit_log
    SET local_seq = (SELECT coalesce(max(local_seq), 0) + 1 FROM audit_log)
    WHERE rowid = NEW.rowid;
END
"""
_SQLITE_TRIGGER_BEFORE = """
CREATE TRIGGER IF NOT EXISTS audit_log_local_seq
AFTER INSERT ON audit_log
FOR EACH ROW WHEN NEW.local_seq IS NULL
BEGIN
    UPDATE audit_log SET local_seq = NEW.rowid WHERE rowid = NEW.rowid;
END
"""
_DROP_TRIGGER = "DROP TRIGGER IF EXISTS audit_log_local_seq"

# How far the numbering has got (a sequence not used yet has given nothing).
_GIVEN = (
    "SELECT CASE WHEN is_called THEN last_value ELSE last_value - 1 END "
    "FROM audit_log_local_seq"
)
_HIGHEST = "SELECT max(local_seq) FROM audit_log"


def _postgres_catches_up() -> None:
    # Unqualified names: a host keeps each project in a schema of its own,
    # which is the one the connection's `search_path` finds.
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT to_regclass('audit_log_local_seq')")) is None:
        return
    # In this order: an entry written in between only makes the second higher.
    highest = bind.scalar(sa.text(_HIGHEST))
    if highest is None or highest <= bind.scalar(sa.text(_GIVEN)):
        return
    # Behind. Nobody takes a number between reading the highest and setting it.
    op.execute("LOCK TABLE audit_log IN SHARE MODE")
    op.execute(
        f"SELECT setval('audit_log_local_seq', GREATEST(({_HIGHEST}), ({_GIVEN})))"
    )


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _postgres_catches_up()
        return
    op.execute(_SQLITE_INDEX)
    op.execute(_DROP_TRIGGER)
    op.execute(_SQLITE_TRIGGER)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        return
    op.execute(_DROP_TRIGGER)
    op.execute(_SQLITE_TRIGGER_BEFORE)
    op.execute("DROP INDEX IF EXISTS ix_audit_log_local_seq")
