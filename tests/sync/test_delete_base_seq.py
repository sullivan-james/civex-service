"""A record's delete carries the deleting device's feed position (`base_seq`),
not the record's values (protocol 8): the authority refuses it when anyone
else changed the record after that position."""

from __future__ import annotations

import dataclasses

from civex.domain.audit_diff import SLIM
from civex.db.models import AuditLog, SyncMeta

from .test_bulk_changes import Flow, edit_entry, pair  # noqa: F401 (fixture)
from .test_bulk_push import send


def _start(project, pair):  # noqa: F811
    f = Flow(project)
    ids = f.many(2)
    made = f.take()
    for a in pair:
        send(a, f.structure + made)
    mine = {e.entity_id: e for e in made if e.entity_type == "record"}
    return f, ids, mine


def _status(answers) -> list[str]:
    return [r[1] for r in answers[0]]


def test_a_delete_is_identity_and_a_position_not_values(project, pair):  # noqa: F811
    f, ids, _ = _start(project, pair)
    f.laptop.sync_repo.set_cursor(41)
    f.laptop.commit()
    gone = f.deleted(ids[:1])
    (entry,) = gone
    assert entry.base_seq == 41
    assert "data" not in entry.old_data and entry.old_data["dataset_id"]
    row = f.laptop._session.get(AuditLog, entry.id)
    assert row.format == SLIM and row.base_seq == 41
    # undoing it still brings the record back, from its row
    f.laptop.history_svc.revert(entry.id)
    f.laptop.commit()
    assert f.laptop.record_svc.get(str(ids[0])).data["site"] == "s0"


def test_an_edit_the_deleting_device_never_pulled_keeps_the_record(
    project,
    pair,  # noqa: F811
):
    """The phone edits; the laptop, which never pulled that edit, edits too
    (numbered after the phone's) and then deletes: a last-number-of-the-record
    stamp would say the laptop saw everything, the feed position does not."""
    f, ids, mine = _start(project, pair)
    head = pair[0].sync_repo.head_seq()
    pair_edit = [edit_entry(mine[ids[0]])]
    for a in pair:
        send(a, pair_edit, "phone")
    f.laptop.record_svc.update(str(ids[0]), {"depth": 9.0})
    f.laptop.commit()
    own = f.take()
    for a in pair:
        send(a, own)
    f.laptop.sync_repo.set_cursor(head)  # (read up to its own creates only)
    f.laptop.commit()
    gone = f.deleted(ids[:1])
    for a in pair:
        answers = send(a, gone)
        assert _status(answers) == ["conflict"]
        assert answers[0][0][3][0]["kind"] == "edit_vs_delete"


def test_a_delete_made_after_seeing_the_edit_goes_in(project, pair):  # noqa: F811
    f, ids, mine = _start(project, pair)
    for a in pair:
        send(a, [edit_entry(mine[ids[0]])], "phone")
    f.laptop.sync_repo.set_cursor(pair[0].sync_repo.head_seq())
    f.laptop.commit()
    gone = f.deleted(ids[:1])
    for a in pair:
        assert _status(send(a, gone)) == ["applied"]


def test_a_delete_without_a_position_is_judged_as_seeing_nothing(
    project,
    pair,  # noqa: F811
):
    f, ids, mine = _start(project, pair)
    for a in pair:
        send(a, [edit_entry(mine[ids[0]])], "phone")
    f.laptop.sync_repo.set_cursor(pair[0].sync_repo.head_seq())
    f.laptop.commit()
    gone = [dataclasses.replace(e, base_seq=None) for e in f.deleted(ids[:1])]
    for a in pair:
        assert _status(send(a, gone)) == ["conflict"]
    # (its own changes never count against it)
    untouched = [dataclasses.replace(e, base_seq=None) for e in f.deleted(ids[1:])]
    for a in pair:
        assert _status(send(a, untouched)) == ["applied"]


def test_a_delete_made_below_the_feed_floor_is_not_taken_on_trust(
    project,
    pair,  # noqa: F811
):
    """Retention may have removed the edit it never saw: below the floor the
    authority cannot tell, so it keeps the record."""
    f, ids, mine = _start(project, pair)
    base = pair[0].sync_repo.head_seq()
    for a in pair:
        send(a, [edit_entry(mine[ids[0]])], "phone")
        edits = a._session.query(AuditLog).filter(
            AuditLog.entity_id == ids[0], AuditLog.action == "update"
        )
        edits.delete()  # (pruned)
        a._session.query(SyncMeta).update({"feed_floor": a.sync_repo.head_seq()})
        a.commit()
    f.laptop.sync_repo.set_cursor(base)
    f.laptop.commit()
    gone = f.deleted(ids)
    for a in pair:
        assert _status(send(a, gone)) == ["conflict", "conflict"]


def test_an_old_delete_never_shows_what_the_record_holds_now(project):
    f_ctx = project("p")
    f_ctx.schema_svc.create("thing")
    f_ctx.schema_svc.add_field("thing", "title", "string")
    f_ctx.collection_svc.create("box")
    made = f_ctx.record_svc.add("box", "thing", {"title": "first"})
    f_ctx.commit()
    f_ctx.record_svc.delete(str(made.id))
    f_ctx.commit()
    (gone,) = f_ctx.history_svc.page(entity_id=made.id, action="delete", limit=5)
    assert [c["before"] for c in gone.changes if c["field"] == "title"] == ["first"]
    assert f_ctx.history_svc.events(search="first")[0]
    f_ctx.record_svc.restore(str(made.id))
    f_ctx.record_svc.update(str(made.id), {"title": "later"})
    f_ctx.commit()
    (gone,) = f_ctx.history_svc.page(entity_id=made.id, action="delete", limit=5)
    assert gone.changes == []
    deletes = {"and": [{"field": "change", "op": "eq", "value": "delete"}]}
    assert f_ctx.history_svc.events(where=deletes, search="later")[0] == []
