"""Undoing a workflow run as one batch, and rolling back to a point in
history: everything after an entry, by anyone, as one event that can itself
be undone."""

from __future__ import annotations

import pytest

from civex.context import AppContext
from civex.domain.exceptions import NotFoundError


@pytest.fixture()
def study(ctx: AppContext, make_schema, make_collection, make_record):
    make_schema("trial", fields=[("subject", "string"), ("status", "string")])
    make_collection("study")
    ctx.schema_svc.add_field("trial", "depth", "integer")
    ctx.commit()
    return make_record


def _last_entry(ctx: AppContext):
    return ctx.history_svc.page(limit=1)[0]


def _live(ctx: AppContext, rid) -> dict | None:
    try:
        r = ctx.record_svc.get(str(rid))
    except NotFoundError:
        return None
    return None if r.deleted_at else r.data


def test_a_workflow_run_is_undone_as_one_batch(ctx: AppContext, study):
    keep = study("study", "trial", {"subject": "keep", "status": "new"})
    gone = study("study", "trial", {"subject": "gone", "status": "new"})
    with ctx.history_svc.batch("workflow", "tidy", "job-1"):
        made = ctx.record_svc.add("study", "trial", {"subject": "made"})
        ctx.record_svc.update(str(made.id), {"status": "x"})  # made and edited
        ctx.record_svc.update(str(keep.id), {"status": "done"})
        ctx.record_svc.delete(str(gone.id))
    ctx.commit()
    event = ctx.history_svc.events(
        where={"field": "how", "op": "eq", "value": "workflow"}
    )[0][0]

    preview = ctx.history_svc.revert_batch(event.batch.id)
    assert (preview.applied, preview.left) == (3, 0)

    done = ctx.history_svc.revert_batch(event.batch.id, dry_run=False)
    ctx.commit()
    assert done.left == 0
    assert _live(ctx, made.id) is None
    assert _live(ctx, keep.id)["status"] == "new"
    assert _live(ctx, gone.id)["subject"] == "gone"
    undo = ctx.history_svc.events(where={"field": "how", "op": "eq", "value": "undo"})[
        0
    ]
    assert len(undo) == 1 and undo[0].batch.label == "Undo tidy"

    # the undo is itself one batch that can be undone
    ctx.history_svc.revert_batch(undo[0].batch.id, dry_run=False)
    ctx.commit()
    assert _live(ctx, keep.id)["status"] == "done"
    assert _live(ctx, gone.id) is None


def test_rolling_back_to_a_point_overwrites_later_edits(ctx: AppContext, study):
    a = study("study", "trial", {"subject": "a", "status": "one", "depth": 1})
    b = study("study", "trial", {"subject": "b", "status": "one"})
    point = _last_entry(ctx)
    ctx.record_svc.update(str(a.id), {"status": "two"})
    ctx.record_svc.update(str(a.id), {"status": "three", "depth": 5})  # twice
    ctx.record_svc.delete(str(b.id))
    c = ctx.record_svc.add("study", "trial", {"subject": "c"})
    ctx.commit()

    plan = ctx.history_svc.revert_after(point.id)
    assert plan.records == 3 and plan.left == 0
    assert plan.fields >= 3
    assert _live(ctx, a.id)["status"] == "three"  # a preview changes nothing

    done = ctx.history_svc.revert_after(point.id, dry_run=False)
    ctx.commit()
    assert done.left == 0
    assert _live(ctx, a.id)["status"] == "one" and _live(ctx, a.id)["depth"] == 1
    assert _live(ctx, b.id)["subject"] == "b"
    assert _live(ctx, c.id) is None
    undo = ctx.history_svc.events(where={"field": "how", "op": "eq", "value": "undo"})[
        0
    ]
    assert len(undo) == 1  # one entry in Activity

    # running it again changes nothing that matters, and the undo undoes
    ctx.history_svc.revert_batch(undo[0].batch.id, dry_run=False)
    ctx.commit()
    assert _live(ctx, a.id)["status"] == "three"
    assert _live(ctx, b.id) is None


def test_the_filter_narrows_what_is_undone(ctx: AppContext, study):
    a = study("study", "trial", {"subject": "a", "status": "one"})
    point = _last_entry(ctx)
    with ctx.history_svc.batch("workflow", "tidy", "job-1"):
        ctx.record_svc.update(str(a.id), {"subject": "a", "status": "by-workflow"})
    ctx.record_svc.update(str(a.id), {"subject": "by-hand", "status": "by-workflow"})
    ctx.commit()
    only = {"and": [{"field": "how", "op": "eq", "value": "workflow"}]}
    ctx.history_svc.revert_after(point.id, where=only, dry_run=False)
    ctx.commit()
    data = _live(ctx, a.id)
    assert data["status"] == "one" and data["subject"] == "by-hand"


def test_structure_changes_are_listed_not_undone(ctx: AppContext, study):
    a = study("study", "trial", {"subject": "a"})
    point = _last_entry(ctx)
    ctx.schema_svc.add_field("trial", "extra", "string")
    ctx.record_svc.update(str(a.id), {"subject": "b"})
    ctx.commit()
    plan = ctx.history_svc.revert_after(point.id)
    assert {(n["kind"], n["action"]) for n in plan.not_undone} == {("field", "create")}
    assert plan.applied == 1


def test_a_batch_can_be_the_point(ctx: AppContext, study):
    a = study("study", "trial", {"subject": "a"})
    with ctx.history_svc.batch("workflow", "w", "j"):
        ctx.record_svc.update(str(a.id), {"status": "w"})
    ctx.record_svc.update(str(a.id), {"status": "later"})
    ctx.commit()
    event = ctx.history_svc.events(
        where={"field": "how", "op": "eq", "value": "workflow"}
    )[0][0]
    ctx.history_svc.revert_after(event.id, dry_run=False)
    ctx.commit()
    assert _live(ctx, a.id)["status"] == "w"


def test_an_unknown_point_is_not_found(ctx: AppContext, study):
    with pytest.raises(NotFoundError):
        ctx.history_svc.revert_after("00000000-0000-0000-0000-000000000000")
