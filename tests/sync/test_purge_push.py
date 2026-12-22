"""Changes that travel with a purge: what a permanent delete takes with it, and
what it leaves, on the authority and on every device."""

from __future__ import annotations

import pytest

from civex.db.models import Record
from civex.testing.convergence import differences, open_items, thin
from civex.testing.peers import snapshots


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
