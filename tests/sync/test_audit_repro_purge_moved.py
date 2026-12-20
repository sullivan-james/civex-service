"""Audit reproduction (BUG 1, civex-model-audit §6.1): purging a collection
forgets history by matching the collection's id as text in each entry
(`forget_records_matching`). A record that was made in that collection and
has since moved to another, live one matches too, so its numbered `create`
leaves the authority's feed, and `feed_floor` is not raised. A device whose
cursor is before that `create` reads the rest of the feed as complete: the
move arrives for a record it never had ("It is not here to change", an open
`not_applied` conflict) and the record stays missing there.

Marked xfail(strict) while it reproduces: it flips to a failure once fixed.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from civex.db.models import AuditLog
from civex.testing.convergence import differences
from civex.testing.peers import snapshots


def _record_rows(ctx, record_id) -> list[tuple[str, int | None]]:
    ctx._session.expire_all()  # noqa: SLF001 - test inspection only
    rows = ctx._session.execute(  # noqa: SLF001 - test inspection only
        select(AuditLog.action, AuditLog.hub_seq)
        .where(AuditLog.entity_type == "record", AuditLog.entity_id == record_id)
        .order_by(AuditLog.local_seq)
    ).all()
    return [(a, s) for a, s in rows]


def _scenario(pair, authority):
    """The phone falls behind; meanwhile the laptop makes a record in a
    scratch collection, moves it to a live one, then deletes and purges the
    scratch collection. Returns the moved record, the phone's cursor and the
    authority's history of the record just before the purge."""
    laptop, phone, _ = pair
    laptop.dataset_svc.create("elsewhere")
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    behind = phone.sync_repo.meta().cursor

    laptop.dataset_svc.create("scratch")
    moved = laptop.record_svc.add(
        "scratch", "encounter", {"site": "kept", "depth": 7.0}
    )
    laptop.commit()
    laptop.record_svc.move("elsewhere", ids=[str(moved.id)])
    laptop.commit()
    laptop.sync_svc.sync()
    before = _record_rows(authority, moved.id)

    laptop.dataset_svc.delete("scratch")
    laptop.commit()
    laptop.dataset_svc.purge("scratch")
    laptop.commit()
    laptop.sync_svc.sync()
    return laptop, phone, moved, behind, before


def test_the_moved_record_lives_on_at_the_authority(pair, authority):
    """The scenario holds (passes): the record survives the purge, in the
    live collection, and the phone is behind its create."""
    _, phone, moved, behind, before = _scenario(pair, authority)
    assert [a for a, _ in before] == ["create", "update"]
    create_seq = before[0][1]
    assert create_seq is not None and behind < create_seq
    alive = {r["id"]: r for r in snapshots(authority)["record"]}
    assert str(moved.id) in alive and alive[str(moved.id)]["deleted_at"] is None


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="BUG 1: collection purge deletes the numbered create of a record "
    "that moved to a live collection, and does not raise feed_floor",
)
def test_purge_keeps_the_feed_whole_for_a_record_that_moved_away(pair, authority):
    _, _, moved, _, before = _scenario(pair, authority)
    after = _record_rows(authority, moved.id)
    floor = authority.sync_repo.meta().feed_floor or 0
    create_seq = before[0][1]
    # Either the create is still in the feed, or the floor says it is not.
    assert ("create", create_seq) in after or floor >= create_seq


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="BUG 1: a device behind the purge never receives a record that "
    "moved out of the purged collection (not_applied conflict, record missing)",
)
def test_a_lagging_device_converges_after_purge_of_a_moved_records_origin(
    pair, authority
):
    laptop, phone, moved, _, _ = _scenario(pair, authority)
    for _ in range(2):
        phone.sync_svc.sync()
        laptop.sync_svc.sync()
    assert differences(snapshots(authority), snapshots(phone)) == []
    assert phone.sync_repo.list_conflicts() == []


def test_a_device_that_had_the_moved_record_keeps_it_across_the_purge(pair, authority):
    """The commoner ordering (passes): the phone synced after the move, then
    was away across the purge. It converges and keeps the record; only its
    own history of the record loses the create, as the authority's does."""
    laptop, phone, _ = pair
    laptop.dataset_svc.create("elsewhere")
    laptop.dataset_svc.create("scratch")
    moved = laptop.record_svc.add(
        "scratch", "encounter", {"site": "kept", "depth": 7.0}
    )
    laptop.commit()
    laptop.record_svc.move("elsewhere", ids=[str(moved.id)])
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    assert [a for a, _ in _record_rows(phone, moved.id)] == ["create", "update"]

    laptop.dataset_svc.delete("scratch")
    laptop.commit()
    laptop.dataset_svc.purge("scratch")
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()

    assert differences(snapshots(authority), snapshots(phone)) == []
    assert phone.sync_repo.list_conflicts() == []


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="BUG 1: the history of a record that is still alive loses its "
    "create when the collection it started in is purged",
)
def test_a_live_record_keeps_its_create_in_history_after_the_purge(pair, authority):
    _, _, moved, _, _ = _scenario(pair, authority)
    assert "create" in [a for a, _ in _record_rows(authority, moved.id)]
