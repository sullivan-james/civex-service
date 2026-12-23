"""What the authority says always has somewhere to go: it is applied, or it
waits (kept, shown, and in by itself once its cause clears), or it takes the
place of this device's own work, which is kept for the person. Nothing is
"could not apply, moved on" (docs/design/sync.md, the total-apply rule)."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from civex.db.models import AuditLog, SyncOp
from civex.domain.sync import SyncError
from civex.testing.convergence import differences, open_items, thin
from civex.testing.peers import snapshots


def _cut_off(*_a, **_k):
    raise SyncError("The connection was lost")


def _same(authority, *devices) -> None:
    for ctx in devices:
        ctx.sync_svc.sync()
    for ctx in devices:
        ctx.sync_svc.sync()
        assert differences(snapshots(authority), snapshots(ctx)) == []


def _kinds(ctx) -> list[str]:
    return sorted(c.kind for c in ctx.sync_svc.conflicts())


# -- waiting ------------------------------------------------------------------


def test_a_change_that_cannot_go_in_waits_and_goes_in_by_itself(
    pair, authority, monkeypatch
):
    """The laptop purged a collection and has not got that through. The phone's
    move of a record into it can't go in on the laptop: it is kept and shown in
    plain words, and is gone once the purge is settled."""
    laptop, phone, record = pair
    laptop.collection_svc.create("scratch")
    laptop.commit()
    _same(authority, laptop, phone)
    phone.record_svc.move("scratch", ids=[str(record.id)])
    phone.commit()
    phone.sync_svc.sync()
    laptop.collection_svc.delete("scratch")
    laptop.commit()
    laptop.collection_svc.purge("scratch")
    laptop.commit()
    with monkeypatch.context() as broken:
        broken.setattr(laptop._holder["inner"], "push", _cut_off)
        with pytest.raises(SyncError):
            laptop.sync_svc.sync()
    [item] = laptop.sync_svc.conflicts()
    assert item.kind == "waiting" and item.entity_id == record.id
    assert item.takes == []  # nobody settles it: it goes when its cause does
    assert "collection" in item.message and "scratch" not in item.message
    assert not [
        w for w in ("constraint", "FOREIGN", str(record.id)) if w in item.message
    ]
    laptop.sync_svc.resolve_many("theirs")
    assert _kinds(laptop) == ["waiting"]
    _same(authority, laptop, phone)
    assert "waiting" not in _kinds(laptop)
    # The move was made after the laptop last looked, so its purge did not count.
    assert authority.sync_repo.snapshot("record", record.id) is not None


def test_a_record_waits_for_the_one_above_it(pair, authority):
    """Its parent is not here: it waits, and is never put in under nothing."""
    laptop, phone, record = pair
    laptop.schema_svc.create("sample", parent="encounter")
    laptop.commit()
    _same(authority, laptop, phone)
    child = laptop.record_svc.add(
        "study", "sample", {}, parent_record_id=str(record.id)
    )
    laptop.commit()
    laptop.sync_svc.sync()
    above = phone.sync_repo.snapshot("record", record.id)
    phone.sync_repo.purge("record", record.id)  # (as a fault would leave it)
    phone.commit()
    phone.sync_svc.sync()
    assert phone.sync_repo.snapshot("record", child.id) is None
    [item] = phone.sync_svc.conflicts()
    assert item.kind == "waiting" and "sits under" in item.message
    phone.sync_repo.apply_snapshot("record", above)
    phone.commit()
    phone.sync_svc.sync()
    assert phone.sync_svc.conflicts() == []
    assert differences(snapshots(authority), snapshots(phone)) == []


@pytest.mark.parametrize("purged_first", [True, False])
def test_a_record_added_under_one_a_device_purged_comes_with_it(
    pair, authority, purged_first
):
    """The authority refuses the purge (something was added beneath), so the
    record comes back; what was added waits for it, never put under nothing."""
    laptop, phone, record = pair
    laptop.schema_svc.create("sample", parent="encounter")
    laptop.commit()
    _same(authority, laptop, phone)

    def purge():
        phone.record_svc.delete(str(record.id))
        phone.commit()
        phone.record_svc.purge(str(record.id))
        phone.commit()

    if purged_first:
        purge()
    child = laptop.record_svc.add(
        "study", "sample", {}, parent_record_id=str(record.id)
    )
    laptop.commit()
    laptop.sync_svc.sync()
    if not purged_first:
        purge()
    _same(authority, phone, laptop)
    there = phone.sync_repo.snapshot("record", child.id)
    assert there["parent_record_id"] == str(record.id)
    assert _kinds(phone) == ["edit_vs_delete"]


def test_an_edit_to_something_purged_is_kept_for_the_person(pair, authority):
    """The authority's purge goes in; what was typed here is in the item."""
    laptop, phone, record = pair
    phone.record_svc.update(str(record.id), {"site": "typed here"})
    phone.commit()
    laptop.record_svc.delete(str(record.id))
    laptop.record_svc.purge(str(record.id))
    laptop.commit()
    laptop.sync_svc.sync()
    _same(authority, phone)
    [item] = phone.sync_svc.conflicts()
    assert item.kind == "rejected"
    assert "typed here" in str(item.yours)


# -- refused structure is parked ----------------------------------------------


def _refused_unit(pair):
    """The laptop changes a unit while the phone's value in the old one is on
    the authority already: the unit lock refuses the change."""
    laptop, phone, record = pair
    laptop.schema_svc.add_field("encounter", "len", "float", restrictions={"unit": "m"})
    laptop.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    phone.record_svc.update(str(record.id), {"len": 2.0})
    phone.commit()
    laptop.schema_svc.update_field("encounter", "len", restrictions={"unit": "cm"})
    laptop.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    [item] = laptop.sync_svc.conflicts()
    assert item.kind == "rejected" and item.entity_type == "field"
    return item


def _unit(ctx) -> str:
    fields = {f.name: f for f in ctx.schema_svc.get("encounter").fields}
    return fields["len"].restrictions["unit"]


def test_a_refused_field_change_is_parked_and_goes_in_when_it_may(pair, authority):
    laptop, phone, record = pair
    item = _refused_unit(pair)
    assert _unit(laptop) == "m"
    assert differences(snapshots(authority), snapshots(laptop)) == []
    laptop.sync_svc.resolve_conflict(item.id, "retry")
    assert _unit(laptop) == "m"  # not live until it is accepted
    laptop.sync_svc.sync()
    assert _unit(laptop) == "m" and _kinds(laptop) == ["rejected"]
    phone.record_svc.update(str(record.id), {"len": None})
    phone.commit()
    phone.sync_svc.sync()
    [item] = laptop.sync_svc.conflicts()
    laptop.sync_svc.resolve_conflict(item.id, "retry")
    _same(authority, laptop, phone)
    assert _unit(authority) == "cm" and laptop.sync_svc.conflicts() == []


@pytest.mark.parametrize("then", ["edit", "delete"])
def test_a_value_refused_before_stays_in_the_item_when_refused_again(
    pair, authority, then
):
    """Copying again writes the server's values over a refused one, so the open
    item is all there is of it: the record's next refusal adds to the item.
    (Seed 90 of the convergence scenario.)"""
    laptop, _, record = pair
    rid = str(record.id)
    for name in ("width", "height"):
        authority.schema_svc.add_field(
            "encounter", name, "float", restrictions={"unit": "m"}
        )
    authority.commit()
    laptop.sync_svc.sync()
    laptop.record_svc.update(rid, {"width": 2.0, "height": 3.0})
    laptop.commit()
    for name in ("width", "height"):  # (no value held there: the unit may change)
        authority.schema_svc.update_field(
            "encounter", name, restrictions={"unit": "cm"}
        )
    authority.record_svc.update(rid, {"width": 150.0})
    authority.commit()
    laptop.sync_svc.sync()
    ids = {f.name: str(f.id) for f in laptop.schema_svc.get("encounter").fields}
    [item] = laptop.sync_svc.conflicts()
    assert item.kind == "rejected" and item.yours["data"][ids["width"]] == 2.0
    laptop.sync_repo.copy_again()
    laptop.commit()
    laptop.sync_svc.sync()
    assert laptop.record_svc.get(rid).data["width"] == 150.0  # the server's
    authority.record_svc.delete(rid)
    authority.commit()
    authority.record_svc.purge(rid)
    authority.commit()
    if then == "edit":
        laptop.record_svc.update(rid, {"width": 150.0, "height": 300.0})
    else:
        laptop.record_svc.delete(rid)
    laptop.commit()
    laptop.sync_svc.sync()
    [item] = [c for c in laptop.sync_svc.conflicts() if c.kind == "rejected"]
    said = item.yours["data"]
    assert said[ids["width"]] == 2.0
    assert said[ids["height"]] == (300.0 if then == "edit" else 3.0)


def test_a_parked_change_is_sent_again_by_the_device_itself(pair, authority):
    laptop, phone, record = pair
    item = _refused_unit(pair)
    phone.record_svc.update(str(record.id), {"len": None})
    phone.commit()
    phone.sync_svc.sync()
    from civex.db.models import SyncConflict

    laptop._session.execute(
        update(SyncConflict)
        .where(SyncConflict.id == item.id)
        .values(created_at=datetime.now(timezone.utc) - timedelta(days=2))
    )
    laptop.commit()
    _same(authority, laptop, phone)
    assert _unit(authority) == "cm" and laptop.sync_svc.conflicts() == []


def test_a_later_change_to_a_parked_thing_goes_in(pair, authority):
    """Two unsent edits of a field: the first is refused, the second is not."""
    laptop, phone, record = pair
    laptop.schema_svc.add_field("encounter", "len", "float", restrictions={"unit": "m"})
    laptop.commit()
    _same(authority, laptop, phone)
    phone.record_svc.update(str(record.id), {"len": 2.0})
    phone.commit()
    phone.sync_svc.sync()
    laptop.schema_svc.update_field("encounter", "depth", restrictions={"unit": "cm"})
    laptop.commit()
    laptop.schema_svc.update_field("encounter", "depth", description="how deep")
    laptop.commit()
    laptop.sync_svc.sync()
    _same(authority, laptop, phone)
    [depth] = [
        f for f in authority.schema_svc.get("encounter").fields if f.name == "depth"
    ]
    assert depth.description == "how deep"


# -- guarded purge --------------------------------------------------------------


@pytest.mark.parametrize("purged", ["the record", "the collection", "the kind"])
def test_a_purge_does_not_take_a_later_restore_and_edit(pair, authority, purged):
    """Everyone saw the delete. Someone then brings the thing back and edits
    it, while the laptop, away, deletes it for good."""
    laptop, phone, record = pair

    def service(ctx):
        return {
            "the record": (ctx.record_svc, str(record.id)),
            "the collection": (ctx.collection_svc, "study"),
            "the kind": (ctx.schema_svc, "encounter"),
        }[purged]

    note = phone.note_svc.add(str(record.id), "keep this")
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()
    for verb, ctx in (("delete", laptop), ("restore", phone)):
        svc, name = service(ctx)
        getattr(svc, verb)(name)
        ctx.commit()
        if verb == "delete":
            _same(authority, laptop, phone)
    phone.record_svc.update(str(record.id), {"site": "edited"})
    phone.commit()
    phone.sync_svc.sync()
    svc, name = service(laptop)
    svc.purge(name)
    laptop.commit()
    laptop.sync_svc.sync()
    assert "edited" in str(authority.sync_repo.snapshot("record", record.id))
    items = laptop.sync_svc.conflicts()
    assert [c.kind for c in items] == ["edit_vs_delete"]
    _same(authority, laptop, phone)
    assert laptop.sync_repo.snapshot("note", note.id) is not None


def test_a_purge_of_what_nobody_else_touched_goes_in(pair, authority):
    laptop, phone, record = pair
    laptop.record_svc.update(str(record.id), {"site": "mine"})
    laptop.record_svc.delete(str(record.id))
    laptop.record_svc.purge(str(record.id))
    laptop.commit()
    _same(authority, laptop, phone)
    assert authority.sync_repo.snapshot("record", record.id) is None
    assert laptop.sync_svc.conflicts() == []


def test_every_record_a_purge_took_has_its_tombstone(pair, authority):
    laptop, phone, record = pair
    other = laptop.record_svc.add("study", "encounter", {"site": "y"})
    laptop.commit()
    _same(authority, laptop, phone)
    laptop.collection_svc.delete("study")
    laptop.commit()
    laptop.collection_svc.purge("study")
    laptop.commit()
    _same(authority, laptop, phone)
    gone = set(
        authority._session.scalars(
            select(AuditLog.entity_id).where(
                AuditLog.action == "purge", AuditLog.entity_type == "record"
            )
        )
    )
    assert {record.id, other.id} <= gone


# -- the floor and the log's identity, on every page ----------------------------


def test_history_thinned_after_hello_is_not_skipped(pair, authority, monkeypatch):
    laptop, phone, record = pair
    laptop.record_svc.update(str(record.id), {"site": "changed", "depth": 5.0})
    laptop.commit()
    laptop.sync_svc.sync()
    wire = phone._holder["inner"]
    hello = wire.hello

    def then_thinned():
        said = hello()
        thin(authority)
        return said

    monkeypatch.setattr(wire, "hello", then_thinned)
    phone.sync_svc.sync()
    assert differences(snapshots(authority), snapshots(phone)) == []


@pytest.mark.parametrize("ahead", [False, True])
def test_an_authority_restored_from_a_backup_is_noticed(
    pair, authority, project, tmp_path, ahead
):
    """The authority goes back to an earlier copy of itself, and is then
    changed past the number the phone had read to (or not yet): the phone must
    not take the new changes for the ones it has. What only the phone still
    holds goes back to the authority."""
    laptop, phone, record = pair
    _same(authority, laptop, phone)
    live = authority.config.project_root / "civex.db"
    saved = tmp_path / "saved.db"
    authority.commit()
    with sqlite3.connect(live) as a, sqlite3.connect(saved) as b:
        a.backup(b)
    lost = laptop.record_svc.add("study", "encounter", {"site": "lost"})
    laptop.commit()
    _same(authority, laptop, phone)
    authority._session.close()
    authority._session.get_bind().dispose()
    with sqlite3.connect(saved) as a, sqlite3.connect(live) as b:
        a.backup(b)
    authority._session.expire_all()
    assert authority.sync_repo.snapshot("record", lost.id) is None
    for n in range(8 if ahead else 0):
        authority.record_svc.add("study", "encounter", {"site": f"after {n}"})
        authority.commit()
    authority.record_svc.update(str(record.id), {"site": "after"})
    authority.commit()
    report = phone.sync_svc.sync()
    assert "backup" in (report.notice or "")
    _same(authority, phone, laptop, phone)
    assert authority.sync_repo.snapshot("record", lost.id) is not None
    assert "after" in str(phone.sync_repo.snapshot("record", record.id))


@pytest.fixture()
def go_back(authority, tmp_path):
    """Save the authority as it is now; called again, it goes back to that."""
    live, saved = authority.config.project_root / "civex.db", tmp_path / "saved.db"

    def copy(a, b) -> None:
        authority.commit()
        authority._session.close()
        authority._session.get_bind().dispose()
        with sqlite3.connect(a) as x, sqlite3.connect(b) as y:
            x.backup(y)
        authority._session.expire_all()

    return lambda: copy(saved, live) if saved.exists() else copy(live, saved)


@pytest.mark.parametrize("ahead", [0, 12])
@pytest.mark.parametrize("first", ["laptop", "phone"])
def test_what_a_restored_authority_lost_is_sent_to_it_again(
    pair, authority, go_back, ahead, first
):
    """Edits, a delete and a purge it had taken since the backup, made on both
    devices, and what was done to it since it was restored."""
    laptop, phone, record = pair
    made = [
        laptop.record_svc.add("study", "encounter", {"site": s, "depth": 1.0})
        for s in "abcd"
    ]
    laptop.commit()
    _same(authority, laptop, phone)
    go_back()
    both, trashed, purged, clash = (str(r.id) for r in made)
    laptop.record_svc.patch(both, {"site": "second"})
    laptop.commit()
    _same(authority, laptop, phone)
    phone.record_svc.patch(both, {"site": "third"})
    phone.record_svc.patch(clash, {"site": "lost edit"})
    phone.record_svc.delete(trashed)
    phone.record_svc.delete(purged)
    phone.record_svc.purge(purged)
    phone.commit()
    _same(authority, laptop, phone)
    go_back()
    assert "third" not in str(authority.sync_repo.snapshot("record", made[0].id))
    for n in range(ahead):
        authority.record_svc.add("study", "encounter", {"site": f"after {n}"})
    authority.record_svc.patch(both, {"depth": 9.0})
    authority.record_svc.patch(clash, {"site": "typed since"})
    authority.commit()
    order = [laptop, phone] if first == "laptop" else [phone, laptop]
    _same(authority, *order)
    values = set(authority.sync_repo.snapshot("record", made[0].id)["data"].values())
    assert values == {"third", 9.0}
    assert authority.sync_repo.snapshot("record", made[1].id)["deleted_at"]
    assert authority.sync_repo.snapshot("record", made[2].id) is None
    # Both changed this one: a clash like any other, and told.
    told = [c for ctx in order for c in ctx.sync_svc.conflicts()]
    assert {str(c.entity_id) for c in told} == {clash}


# -- one action stays one action ------------------------------------------------


def test_an_action_reaches_other_devices_as_one(pair, authority):
    laptop, phone, record = pair
    laptop.schema_svc.create("sample", parent="encounter")
    laptop.record_svc.add("study", "sample", {}, parent_record_id=str(record.id))
    laptop.commit()
    _same(authority, laptop, phone)
    laptop.record_svc.delete(str(record.id))
    laptop.commit()
    _same(authority, laptop, phone)

    def ops(ctx) -> list[uuid.UUID | None]:
        return list(
            ctx._session.scalars(
                select(AuditLog.op_id).where(
                    AuditLog.entity_type == "record", AuditLog.action == "delete"
                )
            )
        )

    for ctx in (laptop, authority, phone):
        found = ops(ctx)
        assert len(found) == 2 and len(set(found)) == 1 and found[0] is not None


# -- a late re-send -------------------------------------------------------------


@pytest.mark.parametrize("op", [None, "action"])
def test_a_change_sent_again_long_after_does_not_bring_back_what_was_purged(
    pair, authority, op
):
    """The answer to a create was lost and the authority has since forgotten it
    (`prune_ops`); the record was purged there. The device sends the create
    again."""
    laptop, phone, _ = pair
    made = phone.record_svc.add("study", "encounter", {"site": "late"})
    phone.commit()
    sent = phone.sync_repo.pending_entries(10)
    if op:
        sent = [replace(e, op=str(uuid.uuid4())) for e in sent]
    phone._holder["inner"].push(sent)  # (the answer never reached the phone)
    laptop.sync_svc.sync()
    laptop.record_svc.delete(str(made.id))
    laptop.record_svc.purge(str(made.id))
    laptop.commit()
    laptop.sync_svc.sync()
    assert authority.sync_repo.snapshot("record", made.id) is None
    authority._session.execute(
        update(SyncOp).values(
            received_at=datetime.now(timezone.utc) - timedelta(days=400)
        )
    )
    authority.commit()
    for _ in authority.retention_svc.thin_values():
        authority.commit()
    phone._holder["inner"].push(sent)
    assert authority.sync_repo.snapshot("record", made.id) is None
    _same(authority, phone, laptop)
    assert phone.sync_svc.conflicts() == []


@pytest.mark.parametrize("by", ["another", "itself"])
def test_what_was_purged_can_be_made_again_on_purpose(pair, authority, by):
    """The same id, made after the delete was seen: brought in from an export."""
    laptop, phone, record = pair
    whole = laptop.sync_repo.snapshot("record", record.id)
    purger = laptop if by == "another" else phone
    purger.record_svc.delete(str(record.id))
    purger.record_svc.purge(str(record.id))
    purger.commit()
    if by == "another":
        _same(authority, laptop, phone)
    phone.sync_repo.apply_snapshot("record", whole)
    phone.record_svc._audit.log_change("create", "record", record.id, None, whole)
    phone.commit()
    _same(authority, phone, laptop)
    assert laptop.record_svc.get(str(record.id)) is not None


def test_open_items_are_the_devices_own_refused_work_and_what_waits(pair, authority):
    _refused_unit(pair)
    assert open_items(pair[0]) == set()  # (parked: this copy is the authority's)
