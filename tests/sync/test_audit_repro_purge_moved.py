"""Purging a collection or a kind against the feed (civex-model-audit §6.1,
"BUG 1").

It used to forget history by matching the collection's id as text in each
entry, so a record made in that collection that had since moved to a live
one lost its numbered `create`, and the feed's floor stayed where it was: a
device behind that `create` got the move for a record it never had (an open
`not_applied` conflict) and never had the record. Now the history of the
records in it at the time, by id, goes (`forget_records_in`), and the floor
moves up past any numbered entry removed, so a device behind it copies the
project again.
"""

from __future__ import annotations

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
    laptop.collection_svc.create("elsewhere")
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    behind = phone.sync_repo.meta().cursor

    laptop.collection_svc.create("scratch")
    moved = laptop.record_svc.add(
        "scratch", "encounter", {"site": "kept", "depth": 7.0}
    )
    laptop.commit()
    laptop.record_svc.move("elsewhere", ids=[str(moved.id)])
    laptop.commit()
    laptop.sync_svc.sync()
    before = _record_rows(authority, moved.id)

    laptop.collection_svc.delete("scratch")
    laptop.commit()
    laptop.collection_svc.purge("scratch")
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


def test_purge_keeps_the_feed_whole_for_a_record_that_moved_away(pair, authority):
    _, _, moved, _, before = _scenario(pair, authority)
    after = _record_rows(authority, moved.id)
    floor = authority.sync_repo.meta().feed_floor or 0
    create_seq = before[0][1]
    # Either the create is still in the feed, or the floor says it is not.
    assert ("create", create_seq) in after or floor >= create_seq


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
    history of the record keeps its create."""
    laptop, phone, _ = pair
    laptop.collection_svc.create("elsewhere")
    laptop.collection_svc.create("scratch")
    moved = laptop.record_svc.add(
        "scratch", "encounter", {"site": "kept", "depth": 7.0}
    )
    laptop.commit()
    laptop.record_svc.move("elsewhere", ids=[str(moved.id)])
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    assert [a for a, _ in _record_rows(phone, moved.id)] == ["create", "update"]

    laptop.collection_svc.delete("scratch")
    laptop.commit()
    laptop.collection_svc.purge("scratch")
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()

    assert differences(snapshots(authority), snapshots(phone)) == []
    assert phone.sync_repo.list_conflicts() == []
    assert [a for a, _ in _record_rows(phone, moved.id)] == ["create", "update"]


def test_a_live_record_keeps_its_create_in_history_after_the_purge(pair, authority):
    _, _, moved, _, _ = _scenario(pair, authority)
    assert "create" in [a for a, _ in _record_rows(authority, moved.id)]


def test_a_device_behind_a_record_moved_into_the_purged_collection_loses_it(
    pair, authority
):
    """The phone has a record in a live collection; while it is away the
    record is moved into a collection that is then purged, before the move
    is even sent. The move still goes to the authority (unsent entries
    stay), the history that said so is gone after the purge, so the floor
    rises past it and the phone copies the project again: the record goes
    everywhere."""
    laptop, phone, _ = pair
    laptop.collection_svc.create("elsewhere")
    laptop.collection_svc.create("scratch")
    doomed = laptop.record_svc.add(
        "elsewhere", "encounter", {"site": "doomed", "depth": 3.0}
    )
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    behind = phone.sync_repo.meta().cursor

    laptop.record_svc.move("scratch", ids=[str(doomed.id)])
    laptop.commit()
    laptop.collection_svc.delete("scratch")
    laptop.commit()
    laptop.collection_svc.purge("scratch")
    laptop.commit()
    laptop.sync_svc.sync()
    assert (authority.sync_repo.meta().feed_floor or 0) > behind

    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    expected = snapshots(authority)
    # The move was still to be sent when the laptop purged: it was sent, so
    # the authority purged the record too.
    assert str(doomed.id) not in {r["id"] for r in expected["record"]}
    assert differences(expected, snapshots(laptop)) == []
    assert differences(expected, snapshots(phone)) == []
    assert phone.sync_repo.list_conflicts() == []


def test_a_purge_that_removes_no_numbered_history_leaves_the_floor(pair, authority):
    """An empty collection's purge removes no history: nobody copies again."""
    laptop, phone, _ = pair
    laptop.collection_svc.create("empty")
    laptop.commit()
    laptop.collection_svc.delete("empty")
    laptop.commit()
    laptop.collection_svc.purge("empty")
    laptop.commit()
    laptop.sync_svc.sync()
    assert (authority.sync_repo.meta().feed_floor or 0) == 0


def test_a_lagging_device_converges_after_a_kinds_purge(pair, authority):
    """The same for a kind (schema): the history of its records goes by id
    and the floor rises, and a device away across it ends as the authority."""
    laptop, phone, record = pair
    laptop.schema_svc.create("sample")
    laptop.schema_svc.add_field("sample", "label", "string")
    kept = laptop.record_svc.add("study", "encounter", {"site": "kept", "depth": 1.0})
    gone = laptop.record_svc.add("study", "sample", {"label": "temporary"})
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    behind = phone.sync_repo.meta().cursor

    laptop.record_svc.update(str(gone.id), {"label": "changed while away"})
    laptop.commit()
    laptop.record_svc.delete(str(gone.id))
    laptop.commit()
    laptop.schema_svc.delete("sample")
    laptop.commit()
    laptop.schema_svc.purge("sample")
    laptop.commit()
    laptop.sync_svc.sync()

    assert _record_rows(authority, gone.id) in ([], [("purge", None)]) or all(
        a == "purge" for a, _ in _record_rows(authority, gone.id)
    )
    assert [a for a, _ in _record_rows(authority, kept.id)] == ["create"]
    assert (authority.sync_repo.meta().feed_floor or 0) > behind

    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    expected = snapshots(authority)
    assert differences(expected, snapshots(phone)) == []
    assert differences(expected, snapshots(laptop)) == []
    ids = {r["id"] for r in snapshots(phone)["record"]}
    assert str(gone.id) not in ids and str(record.id) in ids
    assert phone.sync_repo.list_conflicts() == []
