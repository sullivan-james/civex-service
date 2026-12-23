"""What an authority keeps of each thing's latest change
(`repositories/local/_versions.py`) against what it holds and what its history
says, read here one entry at a time in Python."""

from __future__ import annotations

from sqlalchemy import select

from civex.db.models import AuditLog, EntityDeparture, EntityVersion
from civex.domain.audit_diff import entry_snapshots
from civex.domain.sync import ENTITY_ORDER, NOT_SYNCED_KINDS


def versions_wrong(authority) -> list[str]:
    repo, session = authority.sync_repo, authority._session
    repo.sequence_local_entries()
    repo.versions()
    authority.commit()
    rows = {v.id: v for v in session.scalars(select(EntityVersion))}
    moved = {
        (d.record_id, d.dataset_id): d.seq
        for d in session.scalars(select(EntityDeparture))
    }
    wrong = []
    live = {i for kind in ENTITY_ORDER for i in repo.all_ids(kind)}
    for thing in live - {str(i) for i, v in rows.items() if not v.gone}:
        wrong.append(f"{thing[:8]} is there and its version does not say so")
    for thing, v in rows.items():
        if not v.gone and str(thing) not in live:
            wrong.append(f"{v.kind} {str(thing)[:8]} is gone and not said to be")
        if v.kind == "record" and v.gone and v.was_in is None:
            wrong.append(f"record {str(thing)[:8]} is gone from nobody knows where")
    history = select(AuditLog).where(
        AuditLog.hub_seq.is_not(None),
        AuditLog.entity_type.not_in(sorted(NOT_SYNCED_KINDS)),
    )
    for e in session.scalars(history):
        v = rows.get(e.entity_id)
        if v is None or not v.first_seq <= e.hub_seq <= v.last_seq:
            wrong.append(f"change {e.hub_seq} is outside what its version says")
        old, new = entry_snapshots(e.old_data, e.new_data, e.delta)
        was, now = (s and s.get("dataset_id") for s in (old, new))
        if e.entity_type != "record" or not was or not now or was == now:
            continue
        if not any(
            str(place) == str(was) and seq >= e.hub_seq
            for (record, place), seq in moved.items()
            if record == e.entity_id
        ):
            wrong.append(f"the move of change {e.hub_seq} is not kept")
    for kind, thing, there in repo.unsaid():
        what = "is there" if there else "is gone"
        wrong.append(f"{kind} {str(thing)[:8]} {what} and the history does not say so")
    return wrong
