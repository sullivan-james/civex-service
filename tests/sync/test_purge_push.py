"""Changes that travel with a purge: what a permanent delete takes with it, and
what it leaves, on the authority and on every device."""

from __future__ import annotations

from civex.db.models import Record
from civex.testing.convergence import differences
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
