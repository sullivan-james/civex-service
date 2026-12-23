"""What each synced thing's latest change is, for an authority: one row for
each (`EntityVersion`), kept when the thing is gone for good and when its
history is forgotten, and one for each collection a record has left
(`EntityDeparture`).

Worked out from the numbered history and never written by whoever changes a
thing: `sync_meta.versions_to` is how far it has been read, and `fold` reads on
from there. Two callers need it: whoever reads the tables, and whoever is about
to erase history (`audit_repo`), as what is erased can't be read later. A
project from before the tables existed is read from the start the first time.

Plain tables throughout, not the mapped classes: a session limited to what one
person may see would leave out the rest, for everyone, for good.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import (
    Table,
    and_,
    bindparam,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from civex.db.models import (
    AuditLog,
    Dashboard,
    Dataset,
    EntityDeparture,
    EntityVersion,
    Field,
    Record,
    RecordNote,
    Schema,
    SyncMeta,
    View,
)
from civex.domain.sync import NOT_SYNCED_KINDS

# How many numbers one statement reads.
FOLD_CHUNK = 20_000

_LOG: Table = AuditLog.__table__  # type: ignore[assignment]
_META: Table = SyncMeta.__table__  # type: ignore[assignment]
_VERSIONS: Table = EntityVersion.__table__  # type: ignore[assignment]
_DEPARTURES: Table = EntityDeparture.__table__  # type: ignore[assignment]

# What syncs, and where it is kept.
KINDS: dict[str, Any] = {
    "schema": Schema,
    "field": Field,
    "dataset": Dataset,
    "record": Record,
    "note": RecordNote,
    "view": View,
    "dashboard": Dashboard,
}


def _upsert(session: Session, table: Table) -> Any:
    postgres = session.get_bind().dialect.name == "postgresql"
    return (postgresql if postgres else sqlite).insert(table)


def fold(session: Session) -> int:
    """Read the numbered history the tables have not seen. Returns the number
    they now stand at. Costs one short query when there is nothing new. A
    device's copy numbers nothing itself (`head_seq` is 0): never anything."""
    session.flush()
    where = select(_META.c.versions_to, _META.c.head_seq, _META.c.feed_floor).where(
        _META.c.id == 1
    )
    row = session.execute(where).first()
    if row is None or (row.versions_to or 0) >= row.head_seq:
        return int(row.versions_to or 0) if row else 0
    # One at a time; whoever waited reads where the one before it got to.
    session.execute(
        update(_META).where(_META.c.id == 1).values(head_seq=_META.c.head_seq)
    )
    row = session.execute(where).one()
    done, head = row.versions_to, int(row.head_seq)
    first = {} if done is not None else {"versions_from": row.feed_floor or 0}
    at = int(done or 0)
    while at < head:
        end = min(at + FOLD_CHUNK, head)
        _fold_range(session, at, end)
        at = end
    session.execute(
        update(_META).where(_META.c.id == 1).values(versions_to=at, **first)
    )
    meta = session.get(SyncMeta, 1)
    if meta is not None:
        session.expire(meta)
    return at


def _fold_range(session: Session, after: int, end: int) -> None:
    log = _LOG.c
    numbered = and_(
        log.hub_seq > after,
        log.hub_seq <= end,
        log.entity_type.not_in(sorted(NOT_SYNCED_KINDS)),
    )
    new = _upsert(session, _VERSIONS).from_select(
        ["id", "kind", "first_seq", "last_seq", "gone"],
        select(
            log.entity_id,
            func.max(log.entity_type),
            func.min(log.hub_seq),
            func.max(log.hub_seq),
            false(),
        )
        .where(numbered)
        .group_by(log.entity_id),
    )
    session.execute(
        new.on_conflict_do_update(
            index_elements=["id"], set_={"last_seq": new.excluded.last_seq}
        )
    )
    # Gone is what is not there, whatever the changes were called: one can be
    # deleted by a device that had not heard it was gone for good.
    version = _VERSIONS.c
    for kind, model in KINDS.items():
        table: Any = model.__table__
        session.execute(
            update(_VERSIONS)
            .where(version.kind == kind, version.last_seq > after)
            .values(gone=~exists().where(table.c.id == version.id))
        )
    # Where each record that went was last: who may be told that it did.
    places = {
        thing: where
        for thing, was in session.execute(
            select(log.entity_id, log.old_data["dataset_id"].as_string())
            .where(
                numbered,
                log.action.in_(("delete", "purge")),
                log.entity_type == "record",
            )
            .order_by(log.hub_seq)
        )
        if (where := _uuid(was))
    }
    if places:
        session.execute(
            update(_VERSIONS)
            .where(version.id == bindparam("b_id"), version.gone)
            .values(was_in=bindparam("b_was")),
            [{"b_id": i, "b_was": w} for i, w in places.items()],
        )
    _fold_moves(session, numbered)


def _fold_moves(session: Session, numbered: Any) -> None:
    log = _LOG.c
    delta_from = log.delta[("dataset_id", "before")].as_string()
    old, new = (c["dataset_id"].as_string() for c in (log.old_data, log.new_data))
    left: dict[tuple[uuid.UUID, uuid.UUID], int] = {}
    for record, by_delta, by_old, seq in session.execute(
        select(log.entity_id, delta_from, old, log.hub_seq)
        .where(
            numbered,
            log.entity_type == "record",
            or_(delta_from.is_not(None), and_(old.is_not(None), old != new)),
        )
        .order_by(log.hub_seq)
    ):
        if place := _uuid(by_delta or by_old):
            left[record, place] = seq
    if left:
        new_rows = _upsert(session, _DEPARTURES)
        session.execute(
            new_rows.on_conflict_do_update(
                index_elements=["record_id", "dataset_id"],
                set_={"seq": new_rows.excluded.seq},
            ),
            [{"record_id": r, "dataset_id": d, "seq": s} for (r, d), s in left.items()],
        )


def latest_after(
    session: Session,
    kind: str,
    gone: bool,
    after: int,
    start: tuple[int, uuid.UUID] | None,
    limit: int,
) -> list[tuple[uuid.UUID, int, uuid.UUID | None]]:
    """The things of a kind that are there, or `gone`, whose latest change is
    after `after`, in the order of those changes from `start` on: each with its
    number and, for a record that is gone, the collection it was in."""
    v = _VERSIONS.c
    query = select(v.id, v.last_seq, v.was_in).where(
        v.kind == kind, v.gone.is_(gone), v.last_seq > after
    )
    if start is not None:
        query = query.where(tuple_(v.last_seq, v.id) > tuple_(*_bound(start)))
    rows = session.execute(query.order_by(v.last_seq, v.id).limit(limit))
    return [(i, seq, was_in) for i, seq, was_in in rows]


def moved_since(
    session: Session,
    after: int,
    start: tuple[int, uuid.UUID] | None,
    limit: int,
    left: uuid.UUID | None = None,
) -> list[tuple[uuid.UUID, uuid.UUID, int]]:
    """The records moved after `after`, in that order from `start` on: each
    with a collection it left (`left`, when given) and when it last did."""
    d = _DEPARTURES.c
    query = select(d.record_id, d.dataset_id, d.seq).where(d.seq > after)
    if left is not None:
        query = query.where(d.dataset_id == left)
    if start is not None:
        query = query.where(tuple_(d.seq, d.record_id) > tuple_(*_bound(start)))
    rows = session.execute(query.order_by(d.seq, d.record_id).limit(limit))
    return [(record, left, seq) for record, left, seq in rows]


def latest_seqs(session: Session, ids: set[uuid.UUID]) -> dict[str, int]:
    v, wanted = _VERSIONS.c, list(ids)
    return {
        str(i): seq
        for at in range(0, len(wanted), 500)
        for i, seq in session.execute(
            select(v.id, v.last_seq).where(v.id.in_(wanted[at : at + 500]))
        )
    }


def unsaid(session: Session) -> list[tuple[str, uuid.UUID, bool]]:
    """What is there (True) or gone (False) without the history saying so:
    changed by something that records nothing."""
    v, log = _VERSIONS.c, _LOG.c
    found = []
    for kind, model in KINDS.items():
        here: Any = model.__table__.c
        said = exists().where(v.id == here.id, v.gone.is_(False))
        found += [
            (kind, i, True) for i in session.scalars(select(here.id).where(~said))
        ]
        if kind == "note":
            continue  # (one goes with its record, and nothing more is said)
        # It was made here (the delete of one that was refused is numbered as
        # well), and no change says it is gone for good.
        lost = select(v.id).where(
            v.kind == kind,
            ~exists().where(here.id == v.id),
            exists().where(
                log.entity_id == v.id,
                log.action == "create",
                log.hub_seq.is_not(None),
                log.apply_state != "superseded",
            ),
            ~exists().where(log.entity_id == v.id, log.action == "purge"),
        )
        found += [(kind, i, False) for i in session.scalars(lost)]
    return found


def _bound(start: tuple[int, uuid.UUID]) -> tuple[Any, Any]:
    seq, thing = start
    return literal(seq, _VERSIONS.c.last_seq.type), literal(thing, _VERSIONS.c.id.type)


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None
