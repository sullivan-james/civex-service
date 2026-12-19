"""The unit values not yet sent were entered in.

A record change is sent stamped with the unit its device had for each field
it gives a value (`SyncEntry.units`, `sync_repo.stamp_units`), and the
authority refuses it where its own unit differs. A change is sent later than
it is made, and a field's unit may change in between: by this copy itself (a
unit given to a field that had none, which the lock allows) or by a change
from the authority. So whenever a field's unit changes here, the unit it had
is kept for the changes written before that and not sent yet
(`sync_meta.unit_stamps`). Both ways a field changes here call `freeze`
(`schema_repo.update_field`, `SyncApplier.apply_state`).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from civex.db.models import AuditLog, SyncMeta
from civex.domain import units


def changed(
    session: Session,
    field_id: uuid.UUID,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    """A field's restrictions go from `before` to `after` here: if its unit
    changes, what was written before keeps the one it had (`freeze`)."""
    was = units.stamp_of(before)
    if was != units.stamp_of(after):
        freeze(session, field_id, was)


def freeze(
    session: Session, field_id: uuid.UUID, stamp: list[str | None] | None
) -> None:
    """This field's unit is changing: what was written here up to now and is
    not sent yet was entered in `stamp`. Nothing is kept when no record change
    is waiting to be sent; what has all been sent is let go."""
    first = session.scalar(
        select(func.min(AuditLog.local_seq)).where(
            AuditLog.sync_state == "pending",
            AuditLog.hub_seq.is_(None),
            AuditLog.entity_type == "record",
        )
    )
    row = session.get(SyncMeta, 1)
    if row is None:
        return
    kept: dict[str, Any] = {}
    if first is not None:
        for key, marks in (row.unit_stamps or {}).items():
            if live := [m for m in marks if m[0] >= first]:
                kept[key] = live
        upto = session.scalar(select(func.max(AuditLog.local_seq))) or 0
        kept.setdefault(str(field_id), []).append([int(upto), stamp])
    if kept or row.unit_stamps:
        row.unit_stamps = kept or None
        session.flush()


def held(session: Session) -> dict[str, list[list[Any]]]:
    """Field id -> [[the last local_seq written under it, its stamp], ...],
    oldest first."""
    row = session.get(SyncMeta, 1)
    return dict(row.unit_stamps or {}) if row is not None else {}
