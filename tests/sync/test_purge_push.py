"""Changes that travel with a purge: what a permanent delete takes with it, and
what it leaves, on the authority and on every device."""

from __future__ import annotations

import pytest

from civex.db.models import Record
from civex.domain.sync import SyncError
from civex.testing.convergence import differences, limited_to, open_items, thin
from civex.testing.peers import connect, device, snapshots


def test_a_purge_and_a_run_of_deletes_go_in_one_push(pair, authority):
    """The authority held the purged record, which a bulk delete then read
    again to know its id: the push failed, and so did every retry."""
    laptop, phone, _ = pair
    made = [
        laptop.record_svc.add("study", "encounter", {"site": f"s{i}"}) for i in range(6)
    ]
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.record_svc.delete(str(made[0].id))
    laptop.commit()
    laptop.sync_svc.sync()
    held = authority._session.get(Record, made[0].id)  # (as a host's request may)
    laptop.record_svc.purge(str(made[0].id))
    laptop.commit()
    for record in made[1:]:
        laptop.record_svc.delete(str(record.id))
        laptop.commit()
    report = laptop.sync_svc.sync()
    assert report.pushed and not report.waiting
    phone.sync_svc.sync()
    assert held is not None
    assert differences(snapshots(authority), snapshots(phone)) == []


def _kept_child(pair):
    """The phone puts a record under one the authority knows, of a kind that
    was deleted there meanwhile: refused, and kept on the phone."""
    laptop, phone, record = pair
    laptop.schema_svc.create("sample", parent="encounter")
    laptop.schema_svc.add_field("sample", "label", "string")
    laptop.collection_svc.create("extra")
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    laptop.schema_svc.delete("sample")
    laptop.commit()
    laptop.sync_svc.sync()
    child = phone.record_svc.add(
        "study", "sample", {"label": "mine"}, parent_record_id=str(record.id)
    )
    phone.commit()
    return record, child


@pytest.mark.parametrize("copies_again", [False, True])
def test_a_refused_record_follows_the_one_above_it(pair, authority, copies_again):
    """The phone moved both; the authority refused the move with the child, and
    says the parent is where it was. The child, which it lacks, goes with its
    parent: left behind, the database refused every sync from then on."""
    laptop, phone, _ = pair
    record, child = _kept_child(pair)
    phone.record_svc.move("extra", ids=[str(record.id)])
    phone.commit()
    if copies_again:
        thin(authority)
    for _ in range(2):
        phone.sync_svc.sync()
    kept = phone.sync_repo.snapshot("record", child.id)
    assert kept["parent_record_id"] == str(record.id)
    assert (
        kept["dataset_id"]
        == authority.sync_repo.snapshot("record", record.id)["dataset_id"]
    )
    assert str(child.id) in open_items(phone)
    assert differences(snapshots(authority), snapshots(phone), open_items(phone)) == []


@pytest.mark.parametrize("copies_again", [False, True])
def test_a_refused_record_outlives_the_one_above_it(pair, authority, copies_again):
    """The record above it is purged elsewhere: the refused one stays, under
    nothing, for the person to settle."""
    laptop, phone, _ = pair
    record, child = _kept_child(pair)
    phone.sync_svc.sync()
    laptop.record_svc.delete(str(record.id))
    laptop.record_svc.purge(str(record.id))
    laptop.commit()
    laptop.sync_svc.sync()
    if copies_again:
        thin(authority)
    for _ in range(2):
        phone.sync_svc.sync()
    assert phone.sync_repo.snapshot("record", record.id) is None
    kept = phone.sync_repo.snapshot("record", child.id)
    assert kept["parent_record_id"] is None and kept["data"]
    assert str(child.id) in open_items(phone)
    assert differences(snapshots(authority), snapshots(phone), open_items(phone)) == []


def _same(authority, *devices) -> None:
    for ctx in devices:
        ctx.sync_svc.sync()
        assert differences(snapshots(authority), snapshots(ctx)) == []


@pytest.mark.parametrize("when", ["before the pull", "between pull and push"])
def test_a_device_loses_what_was_moved_into_the_collection_it_purged(
    pair, authority, monkeypatch, when
):
    """The laptop purges a collection not knowing that the phone moved a record
    into it: the record goes with it, and the laptop is told so."""
    laptop, phone, record = pair
    laptop.collection_svc.create("scratch")
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    phone.record_svc.move("scratch", ids=[str(record.id)])
    phone.commit()
    laptop.collection_svc.delete("scratch")
    laptop.commit()
    laptop.collection_svc.purge("scratch")
    laptop.commit()
    if when == "before the pull":
        phone.sync_svc.sync()
    else:
        wire = laptop._holder["inner"]
        send = wire.push

        def after_the_phone(entries):
            monkeypatch.setattr(wire, "push", send)
            phone.sync_svc.sync()
            return send(entries)

        monkeypatch.setattr(wire, "push", after_the_phone)
    _same(authority, laptop, phone)
    assert authority.sync_repo.snapshot("record", record.id) is None
    assert laptop.sync_svc.conflicts() == []


def test_a_copy_drops_what_a_clash_was_about(pair, authority):
    """The laptop's delete of a record met an edit, and the item saying so is
    open. The record is then purged elsewhere and the laptop, behind the feed's
    floor, copies the project again: only its own unsent or refused work stays."""
    laptop, phone, record = pair
    phone.record_svc.update(str(record.id), {"site": "edited"})
    phone.commit()
    phone.sync_svc.sync()
    laptop.record_svc.delete(str(record.id))
    laptop.commit()
    laptop.sync_svc.sync()
    assert [c.kind for c in laptop.sync_svc.conflicts()] == ["edit_vs_delete"]
    phone.sync_svc.sync()
    phone.record_svc.delete(str(record.id))
    phone.record_svc.purge(str(record.id))
    other = phone.record_svc.add("study", "encounter", {"site": "o"})
    phone.record_svc.update(str(other.id), {"site": "p"})
    phone.commit()
    phone.sync_svc.sync()
    thin(authority)
    assert authority.sync_repo.meta().feed_floor > laptop.sync_repo.meta().cursor
    _same(authority, laptop, phone)


def _cut_off(entries):
    raise SyncError("The connection was lost")


def test_a_copy_drops_a_change_held_from_before_it(pair, authority, monkeypatch):
    """A change to a record waits while this device's own edit of it is unsent,
    and the sync breaks before that goes. The feed then moves on past what this
    device read: the copy has what came after, and the one that waited must not
    be put on top of it."""
    laptop, phone, record = pair

    def depth(value: int) -> None:
        phone.record_svc.update(str(record.id), {"depth": value})
        phone.commit()
        phone.sync_svc.sync()

    depth(1)
    laptop.record_svc.update(str(record.id), {"site": "mine"})
    laptop.commit()
    wire = laptop._holder["inner"]
    with monkeypatch.context() as broken:
        broken.setattr(wire, "push", _cut_off)
        with pytest.raises(SyncError):
            laptop.sync_svc.sync()
    depth(2)
    authority.sync_repo._meta_row().feed_floor = authority.sync_repo.head_seq()
    authority.commit()
    _same(authority, laptop, phone)
    [held] = [
        r
        for r in laptop.sync_repo.snapshots_page("record", None, 100)
        if r["id"] == str(record.id)
    ]
    assert 2 in held["data"].values()


@pytest.mark.parametrize("purged", ["the record", "the collection"])
@pytest.mark.parametrize("by", ["a device", "the authority"])
def test_a_limited_device_loses_a_record_that_left_its_sight(
    project, pair, authority, purged, by
):
    """A device that reads `study` only was away while a record moved out of it
    and was then purged where the device may not look: it must not keep it."""
    laptop, _, record = pair
    laptop.collection_svc.create("hidden")
    laptop.commit()
    laptop.sync_svc.sync()
    view = limited_to(authority, authority.collection_svc.get("study").id)
    limited = device(project, view, "limited")
    connect(limited)
    assert limited.sync_repo.snapshot("record", record.id)
    other = laptop if by == "a device" else authority
    other.record_svc.move("hidden", ids=[str(record.id)])
    if purged == "the record":
        other.record_svc.delete(str(record.id))
        other.record_svc.purge(str(record.id))
    else:
        other.collection_svc.delete("hidden")
        other.commit()
        other.collection_svc.purge("hidden")
    other.commit()
    laptop.sync_svc.sync()
    limited.sync_svc.sync()
    assert limited.sync_repo.snapshot("record", record.id) is None
    _same(authority, laptop)
    view.close()


@pytest.mark.xfail(
    strict=True,
    reason="critical, needs a decision: the authority refuses the delete, then "
    "takes the purge that came with it, and the edit is lost",
)
@pytest.mark.parametrize("purged", ["the record", "the collection"])
def test_an_edit_outlives_a_purge_by_a_device_that_had_not_seen_it(
    pair, authority, purged
):
    """An edit to a record someone deleted is kept (docs/guides/sync.md), and
    deleting it for good right after, still unsynced, must not get round that."""
    laptop, phone, record = pair
    if purged == "the record":
        laptop.record_svc.delete(str(record.id))
        laptop.record_svc.purge(str(record.id))
    else:
        laptop.collection_svc.delete("study")
        laptop.commit()
        laptop.collection_svc.purge("study")
    laptop.commit()
    phone.record_svc.update(str(record.id), {"site": "edited"})
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    assert authority.sync_repo.snapshot("record", record.id) is not None
