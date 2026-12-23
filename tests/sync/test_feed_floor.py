"""A device that fell behind further than the authority keeps history copies the
project again, instead of silently skipping what the feed no longer holds; what
it made meanwhile is still sent."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import civex.services.sync_service as sync_service
from civex.domain.sync import SyncError
from civex.testing.convergence import differences, thin
from civex.testing.peers import snapshots


def _prune_everything(authority) -> None:
    authority.audit_svc.prune(datetime.now(timezone.utc) + timedelta(days=1), False)
    authority.commit()


def test_a_device_behind_the_pruned_history_copies_again(pair, authority):
    laptop, phone, record = pair
    gone = laptop.record_svc.add("study", "encounter", {"site": "doomed", "depth": 0.0})
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()

    # The phone is away. Meanwhile the laptop changes and removes things...
    laptop.record_svc.update(str(record.id), {"site": "changed", "depth": 1.0})
    added = laptop.record_svc.add("study", "encounter", {"site": "new", "depth": 2.0})
    laptop.record_svc.delete(str(gone.id))
    laptop.record_svc.purge(str(gone.id))
    laptop.commit()
    laptop.sync_svc.sync()
    # ...and the authority cleans up its history past where the phone read.
    _prune_everything(authority)
    assert authority.sync_repo.meta().feed_floor > phone.sync_repo.meta().cursor

    # The phone made a change of its own while away.
    mine = phone.record_svc.add(
        "study", "encounter", {"site": "from phone", "depth": 3.0}
    )
    phone.commit()

    phone.sync_svc.sync()
    laptop.sync_svc.sync()

    expected = snapshots(authority)
    assert differences(expected, snapshots(phone)) == []
    ids = {r["id"] for r in expected["record"]}
    assert str(added.id) in ids and str(mine.id) in ids and str(gone.id) not in ids
    assert phone.sync_repo.meta().cursor == authority.sync_repo.head_seq()


def test_a_device_that_kept_up_is_not_copied_again(pair, authority):
    laptop, phone, _ = pair
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    _prune_everything(authority)
    calls = phone._holder["inner"].calls
    before = calls.count("changes")
    phone.sync_svc.sync()
    assert calls.count("changes") == before


def _away(pair, authority, monkeypatch):
    """The phone was away; since then much was done, and its history is gone."""
    laptop, phone, record = pair
    for i in range(30):
        laptop.record_svc.add("study", "encounter", {"site": f"old{i}"})
    laptop.commit()
    laptop.record_svc.patch(str(record.id), {"site": "the last it read"})
    laptop.commit()
    for ctx in (laptop, phone, laptop):
        ctx.sync_svc.sync()
    for i in range(6):
        laptop.record_svc.add("study", "encounter", {"site": f"new{i}"})
    laptop.record_svc.patch(str(record.id), {"site": "changed since"})
    laptop.commit()
    laptop.sync_svc.sync()
    thin(authority)
    wire, pages = phone._holder["inner"], []
    real = wire.changes

    def changes(*args, **kwargs):
        pages.append(page := real(*args, **kwargs))
        return page

    monkeypatch.setattr(wire, "changes", changes)
    return phone, pages


def test_a_device_that_was_away_reads_what_changed_and_no_more(
    pair, authority, monkeypatch
):
    phone, pages = _away(pair, authority, monkeypatch)
    phone.sync_svc.sync()
    assert sum(len(p.items) for p in pages) == 7
    assert differences(snapshots(authority), snapshots(phone)) == []
    phone.sync_svc.sync()
    assert len(pages) == 1


def test_a_catch_up_cut_short_is_done_again_from_where_it_began(
    pair, authority, monkeypatch
):
    phone, pages = _away(pair, authority, monkeypatch)
    monkeypatch.setattr(sync_service, "COPY_PAGE", 2)
    wire = phone._holder["inner"]
    real = wire.changes

    def cut(*args, **kwargs):
        if len(pages) == 2:
            pages.append(None)
            raise SyncError("the connection dropped")
        return real(*args, **kwargs)

    monkeypatch.setattr(wire, "changes", cut)
    with pytest.raises(SyncError):
        phone.sync_svc.sync()
    phone.sync_svc.sync()
    assert differences(snapshots(authority), snapshots(phone)) == []
    assert phone.sync_repo.meta().cursor == authority.sync_repo.head_seq()


def test_a_device_whose_place_is_forgotten_reads_everything(
    pair, authority, monkeypatch
):
    """Whether the number it was at is this history's can't be told."""
    phone, pages = _away(pair, authority, monkeypatch)
    _prune_everything(authority)
    phone.sync_svc.sync()
    assert sum(len(p.items) for p in pages) > 36
    assert differences(snapshots(authority), snapshots(phone)) == []


def test_a_collection_whose_purge_is_refused_during_a_catch_up_comes_back_whole(
    pair, authority
):
    """The phone let go of what it held; nothing after its cursor says what
    that was, only everything does."""
    laptop, phone, record = pair
    kept = laptop.record_svc.add("study", "encounter", {"site": "not touched since"})
    laptop.record_svc.delete(str(kept.id))  # (so the collection's does not say it)
    laptop.commit()
    for ctx in (laptop, phone, laptop):
        ctx.sync_svc.sync()
    for _ in range(2):  # (the first is thinned)
        laptop.record_svc.patch(str(record.id), {"site": "in use"})
        laptop.record_svc.patch(str(record.id), {"site": "still"})
    laptop.commit()
    laptop.sync_svc.sync()
    thin(authority)
    phone.collection_svc.delete("study")
    phone.collection_svc.purge("study")
    phone.commit()
    phone.sync_svc.sync()
    assert phone.sync_repo.snapshot("record", kept.id)
    assert differences(snapshots(authority), snapshots(phone)) == []
