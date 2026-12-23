"""What must not be overtaken: a kept change by the delete of the collection it
leaves, an edit by the copy it is made during, a page by the thinning of the
history it is read from, a person's choice by a retry already on its way. Each
left a copy different from the authority for good, or nothing to be done."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from civex.context import build_context
from civex.db.models import SyncConflict
from civex.domain.exceptions import ValidationError
from civex.domain.sync import SyncError
from civex.services.sync_authority import SyncAuthorityService
from civex.testing.convergence import differences, thin
from civex.testing.peers import connect, device, flaky, snapshots

from .test_total_apply import _refused_unit, _unit


def _settle(*devices) -> None:
    for _ in range(3):
        for ctx in devices:
            ctx.sync_svc.sync()


def _agree(authority, *devices) -> None:
    _settle(*devices)
    for ctx in devices:
        assert differences(snapshots(authority), snapshots(ctx)) == []
        assert [c for c in ctx.sync_svc.conflicts() if c.kind == "waiting"] == []


@pytest.fixture()
def two(pair, authority):
    laptop, phone, record = pair
    laptop.collection_svc.create("other")
    laptop.commit()
    _agree(authority, laptop, phone)
    return laptop, phone, str(record.id)


def _drop(ctx, collection: str, purge: bool = True) -> None:
    ctx.collection_svc.delete(collection)
    ctx.commit()
    if purge:
        ctx.collection_svc.purge(collection)
        ctx.commit()


@pytest.mark.parametrize("purge", [False, True])
def test_a_record_that_left_outlives_the_collection_it_left(two, authority, purge):
    """The move waits for the phone's own edit; the delete that came after the
    move waits for it, or it would take the record too."""
    laptop, phone, rid = two
    phone.record_svc.update(rid, {"site": "typed on the phone"})
    phone.commit()
    laptop.record_svc.move("other", ids=[rid])
    laptop.commit()
    _drop(laptop, "study", purge)
    laptop.sync_svc.sync()
    _agree(authority, phone, laptop)
    there = phone.record_svc.get(rid)
    assert there.data["site"] == "typed on the phone" and not there.deleted_at


def test_a_device_that_purged_a_collection_gets_back_what_had_left_it(two, authority):
    laptop, phone, rid = two
    phone.record_svc.move("other", ids=[rid])
    phone.commit()
    phone.sync_svc.sync()
    _drop(laptop, "study")
    _agree(authority, laptop, phone)
    assert laptop.record_svc.get(rid) is not None


@pytest.mark.parametrize("what", ["edit", "delete"])
def test_a_change_made_while_copying_again_stays(two, authority, monkeypatch, what):
    laptop, phone, rid = two
    phone.record_svc.patch(rid, {"depth": 9.0})
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_repo.copy_again()
    laptop.commit()
    wire = laptop._holder["inner"]
    real, done = wire.snapshot, []

    def snapshot(kind, *args, **kwargs):
        if kind == "record" and not done:
            done.append(kind)
            if what == "edit":
                laptop.record_svc.patch(rid, {"site": "typed meanwhile"})
            else:
                laptop.record_svc.delete(rid)
            laptop.commit()
        return real(kind, *args, **kwargs)

    monkeypatch.setattr(wire, "snapshot", snapshot)
    laptop.sync_svc.sync()
    assert done
    if what == "edit":
        assert laptop.record_svc.get(rid).data["site"] == "typed meanwhile"
    _agree(authority, laptop, phone)
    if what == "edit":
        data = authority.record_svc.get(rid).data
        assert (data["site"], data["depth"]) == ("typed meanwhile", 9.0)


def test_an_edit_made_while_a_page_is_on_its_way_stays(two, authority, monkeypatch):
    laptop, phone, rid = two
    phone.record_svc.patch(rid, {"depth": 9.0})
    phone.commit()
    phone.sync_svc.sync()
    wire = laptop._holder["inner"]
    real, done = wire.feed, []

    def feed(*args, **kwargs):
        page = real(*args, **kwargs)
        if not done:
            done.append(page)
            laptop.record_svc.patch(rid, {"site": "typed meanwhile"})
            laptop.commit()
        return page

    monkeypatch.setattr(wire, "feed", feed)
    laptop.sync_svc.sync()
    _agree(authority, laptop, phone)
    data = laptop.record_svc.get(rid).data
    assert (data["site"], data["depth"]) == ("typed meanwhile", 9.0)


def test_history_thinned_as_a_page_is_read_is_noticed(two, authority, monkeypatch):
    laptop, phone, rid = two
    laptop.record_svc.update(rid, {"site": "changed", "depth": 5.0})
    laptop.commit()
    laptop.sync_svc.sync()
    other = build_context(authority.project)
    real, done = SyncAuthorityService._page, []

    def page(self, after, limit, head):
        if not done:
            done.append(after)
            thin(other)
        return real(self, after, limit, head)

    monkeypatch.setattr(SyncAuthorityService, "_page", page)
    try:
        phone.sync_svc.sync()
    finally:
        other.close()
    assert done
    _agree(authority, phone, laptop)


def test_a_purge_and_a_delete_see_the_authoritys_own_unnumbered_edit(two, authority):
    _, _, rid = two
    seq = authority.sync_repo.head_seq()
    record = authority.record_svc.get(rid)
    authority.record_svc.update(rid, {"site": "edited there"})
    authority.commit()
    assert authority.sync_repo.changed_since("record", record.id, seq, None)
    assert authority.sync_repo.changed_by_others([record.id], None)[record.id] > seq


def test_a_refused_purge_is_never_sent_again_by_itself(two, authority):
    """Sent again it would take what was done since: a person purges again."""
    laptop, phone, rid = two
    laptop.collection_svc.create("codes", scope="global")
    laptop.schema_svc.add_field("encounter", "code", "reference")
    laptop.commit()
    code = str(laptop.record_svc.add("codes", "encounter", {"site": "code"}).id)
    laptop.commit()
    _agree(authority, laptop, phone)
    phone.record_svc.update(rid, {"code": code})  # (so the delete is refused)
    phone.commit()
    phone.sync_svc.sync()
    _drop(laptop, "codes")
    _settle(laptop, phone)
    phone.record_svc.update(code, {"site": "weeks of work"})
    phone.record_svc.update(rid, {"code": None})
    phone.commit()
    phone.sync_svc.sync()
    for c in laptop.sync_svc.conflicts():
        assert "retry" not in c.takes, c.message
    laptop._session.execute(
        update(SyncConflict).values(
            created_at=datetime.now(timezone.utc) - timedelta(days=2), retried_at=None
        )
    )
    laptop.commit()
    assert laptop.sync_svc.sync().retried == 0
    _settle(laptop, phone)
    assert authority.record_svc.get(code).data["site"] == "weeks of work"


def test_a_change_let_go_is_not_sent_though_it_was_on_its_way(pair, authority):
    laptop, phone, record = pair
    item = _refused_unit(pair)
    phone.record_svc.update(str(record.id), {"len": None})
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.resolve_conflict(item.id, "retry")
    laptop.sync_svc.resolve_conflict(item.id, "theirs")
    _agree(authority, laptop, phone)
    assert _unit(authority) == "m" and laptop.sync_svc.conflicts() == []


def test_a_retry_of_something_since_purged_says_so(pair, authority):
    laptop, phone, _ = pair
    item = _refused_unit(pair)
    phone.schema_svc.delete("encounter")
    phone.commit()
    phone.schema_svc.purge("encounter")
    phone.commit()
    _settle(phone, laptop)
    for c in laptop.sync_svc.conflicts():
        if c.id == item.id:
            with pytest.raises(ValidationError, match="no longer"):
                laptop.sync_svc.resolve_conflict(item.id, "retry")
    assert [c for c in laptop.sync_svc.conflicts() if c.resolution == "retrying"] == []


def test_a_clash_whose_answer_was_lost_is_still_told(project, authority, two):
    """The feed shows a device its own change before it has the answer to it,
    and only the answer says what clashed."""
    laptop, _, rid = two
    tablet = device(project, authority, "tablet", flaky=True)
    connect(tablet)
    tablet.sync_svc.sync()
    tablet.record_svc.patch(rid, {"site": "from the tablet"})
    tablet.commit()
    laptop.record_svc.patch(rid, {"site": "from the laptop"})
    laptop.commit()
    laptop.sync_svc.sync()
    flaky(tablet).fail("push", "lose_reply")
    with pytest.raises(SyncError):
        tablet.sync_svc.sync()
    _agree(authority, tablet, laptop)
    assert authority.record_svc.get(rid).data["site"] == "from the laptop"
    assert [c.yours for c in tablet.sync_svc.conflicts()] == ["from the tablet"]


@pytest.mark.parametrize("first", ["encounter", "study"])
@pytest.mark.parametrize("back", ["encounter", "study"])
def test_records_deleted_with_two_things_come_back_with_both(
    two, authority, first, back
):
    """With the first restored they would sit in what is still deleted."""
    laptop, phone, rid = two
    of = {"encounter": laptop.schema_svc, "study": laptop.collection_svc}
    second = {"encounter": "study", "study": "encounter"}
    for name in (first, second[first]):
        of[name].delete(name)
        laptop.commit()
    of[back].restore(back)
    laptop.commit()
    assert laptop.sync_repo.snapshot("record", uuid.UUID(rid))["deleted_at"]
    _agree(authority, laptop, phone)
    of[second[back]].restore(second[back])
    laptop.commit()
    _agree(authority, laptop, phone)
    assert authority.record_svc.get(rid).deleted_at is None
