"""The unit values not yet sent were entered in.

A record change is sent stamped with the unit its device had for each field
it gives a value (`SyncEntry.units`, `sync_repo.stamp_units`), and the
authority refuses it where its own unit differs. A change is sent later than
it is made, and a field's unit may change in between: by this copy itself (a
unit given to a field that had none, which the lock allows) or by a change
from the authority. So whenever a field's unit changes here, the unit it had
is kept for the changes written before that and not taken by the authority
yet, waiting or refused (`sync_meta.unit_stamps`), and let go once none is
left (`prune`, after each push). Both ways a field changes here call `freeze`
(`schema_repo.update_field`, `SyncApplier.apply_state`).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from civex.db.models import AuditLog, SyncConflict, SyncMeta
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
    """This field's unit is changing: what was written here up to now and the
    authority has not taken was entered in `stamp`. Nothing is kept when no
    such record change is left (`_first_untaken`)."""
    row = session.get(SyncMeta, 1)
    if row is None:
        return
    first = _first_untaken(session)
    kept = _live(row.unit_stamps, first)
    if first is not None:
        upto = session.scalar(select(func.max(AuditLog.local_seq))) or 0
        kept.setdefault(str(field_id), []).append([int(upto), stamp])
    if kept or row.unit_stamps:
        row.unit_stamps = kept or None
        session.flush()


def prune(session: Session) -> None:
    """Let go of what is kept for changes the authority has all taken now (or
    that were let go): after a push is answered. Nothing to read when nothing
    is kept."""
    row = session.get(SyncMeta, 1)
    if row is None or not row.unit_stamps:
        return
    kept = _live(row.unit_stamps, _first_untaken(session))
    if kept != row.unit_stamps:
        row.unit_stamps = kept or None
        session.flush()


def _live(marks: dict[str, Any] | None, first: int | None) -> dict[str, Any]:
    """The marks still covering a change not taken (`first`: the earliest)."""
    if first is None:
        return {}
    kept: dict[str, Any] = {}
    for key, listed in (marks or {}).items():
        if live := [m for m in listed if m[0] >= first]:
            kept[key] = live
    return kept


def _first_untaken(session: Session) -> int | None:
    """The `local_seq` of the earliest record change here the authority has
    not taken: one waiting to be sent, or one of a record it refused and that
    is still kept for review (an open refusal: its values are sent again with
    the next edit, `SyncService._send_whole`). None: there is none."""
    pending = session.scalar(
        select(func.min(AuditLog.local_seq)).where(
            AuditLog.sync_state == "pending",
            AuditLog.hub_seq.is_(None),
            AuditLog.entity_type == "record",
        )
    )
    refused = session.scalar(
        select(func.min(AuditLog.local_seq)).where(
            AuditLog.entity_id.in_(
                select(SyncConflict.entity_id).where(
                    SyncConflict.kind == "rejected",
                    SyncConflict.status == "open",
                    SyncConflict.entity_type == "record",
                )
            ),
            AuditLog.entity_type == "record",
        )
    )
    found = [int(v) for v in (pending, refused) if v is not None]
    return min(found) if found else None


def held(session: Session) -> dict[str, list[list[Any]]]:
    """Field id -> [[the last local_seq written under it, its stamp], ...],
    oldest first."""
    row = session.get(SyncMeta, 1)
    return dict(row.unit_stamps or {}) if row is not None else {}
