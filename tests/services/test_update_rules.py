"""An update keeps a record's required fields filled and its unique keys
unique, as a create does: one check behind create, update, patch, a bulk
edit, a workflow's save and the assistant's update.

Required is judged against what the record holds now: a change that empties
a required field is refused, but a record that was already missing one (the
field became required later) can still be edited, and may stay empty. An
undo puts back what the record held, so it may empty one again; it still
refuses a unique clash, as a restore does."""

from __future__ import annotations

import pytest

from civex.context import AppContext
from civex.domain.exceptions import DuplicateRecordError, ValidationError
from civex.domain.query import RecordQuery
from civex.workflows.workflow_context import WorkflowContext


@pytest.fixture()
def trials(ctx: AppContext, make_schema, make_collection):
    """`trial`: code (required, unique), site (required), note."""
    make_schema("trial", fields=[("code", "string"), ("note", "string")])
    ctx.schema_svc.add_field("trial", "site", "string")
    ctx.schema_svc.update_field("trial", "code", required=True)
    ctx.schema_svc.set_unique_keys("trial", [["code"]])
    ctx.commit()
    return make_collection("study")


def _add(ctx: AppContext, **data):
    rec = ctx.record_svc.add("study", "trial", data)
    ctx.commit()
    return rec


def _data(ctx: AppContext, rec) -> dict:
    return ctx.record_svc.get(str(rec.id)).data


def _make_site_required(ctx: AppContext) -> None:
    ctx.schema_svc.update_field("trial", "site", required=True)
    ctx.commit()


# -- create and update share the rule and the message ------------------------


@pytest.mark.parametrize("empty", [None, ""])
def test_create_refuses_a_required_field_left_empty(ctx, trials, empty):
    with pytest.raises(ValidationError, match="^Missing required fields: code$"):
        ctx.record_svc.add("study", "trial", {"code": empty})


@pytest.mark.parametrize("empty", [None, "", "absent"])
def test_update_refuses_emptying_a_required_field(ctx, trials, empty):
    rec = _add(ctx, code="A", note="n")
    data = {"note": "m"} if empty == "absent" else {"code": empty, "note": "m"}
    with pytest.raises(ValidationError, match="^Missing required fields: code$"):
        ctx.record_svc.update(str(rec.id), data)
    ctx.rollback()
    assert _data(ctx, rec) == {"code": "A", "note": "n"}


def test_patch_refuses_emptying_a_required_field(ctx, trials):
    rec = _add(ctx, code="A")
    with pytest.raises(ValidationError, match="^Missing required fields: code$"):
        ctx.record_svc.patch(str(rec.id), {"code": None})


def test_a_patch_that_leaves_a_required_field_alone_passes(ctx, trials):
    rec = _add(ctx, code="A")
    ctx.record_svc.patch(str(rec.id), {"note": "n"})
    assert _data(ctx, rec) == {"code": "A", "note": "n"}


def test_a_record_already_missing_a_required_field_stays_editable(ctx, trials):
    """`site` became required after the record was made without it: editing
    another field, or leaving `site` blank in a different way, is no new
    problem; filling it in is fine; emptying it again is refused."""
    rec = _add(ctx, code="A")
    _make_site_required(ctx)

    ctx.record_svc.patch(str(rec.id), {"note": "n"})
    ctx.record_svc.update(str(rec.id), {"code": "A", "site": "", "note": "n2"})
    assert _data(ctx, rec)["note"] == "n2"

    ctx.record_svc.patch(str(rec.id), {"site": "north"})
    with pytest.raises(ValidationError, match="^Missing required fields: site$"):
        ctx.record_svc.patch(str(rec.id), {"site": None})


def test_an_inherited_required_field_is_the_parent_records(
    ctx, trials, make_schema, make_record
):
    """A child record holds only its own fields: a required field of the kind
    above lives on the parent and is not asked of the child's update."""
    make_schema("visit", fields=[("day", "integer")], parent="trial")
    parent = _add(ctx, code="A")
    child = make_record("study", "visit", {"day": 1}, parent_record_id=str(parent.id))
    ctx.record_svc.patch(str(child.id), {"day": 2})
    assert _data(ctx, child) == {"day": 2}


# -- unique ------------------------------------------------------------------


def test_update_refuses_another_live_records_unique_value(ctx, trials):
    _add(ctx, code="A")
    b = _add(ctx, code="B")
    with pytest.raises(DuplicateRecordError, match="Code must be unique"):
        ctx.record_svc.patch(str(b.id), {"code": "A"})
    with pytest.raises(DuplicateRecordError):
        ctx.record_svc.update(str(b.id), {"code": "A"})


def test_keeping_its_own_unique_value_is_no_clash(ctx, trials):
    a = _add(ctx, code="A")
    ctx.record_svc.update(str(a.id), {"code": "A", "note": "n"})
    assert _data(ctx, a) == {"code": "A", "note": "n"}


def test_a_deleted_records_unique_value_can_be_taken(ctx, trials):
    gone = _add(ctx, code="A")
    b = _add(ctx, code="B")
    ctx.record_svc.delete(str(gone.id))
    ctx.commit()
    ctx.record_svc.patch(str(b.id), {"code": "A"})
    assert _data(ctx, b)["code"] == "A"


# -- bulk edit ---------------------------------------------------------------


def test_a_bulk_edit_skips_records_it_would_leave_without_a_required_value(ctx, trials):
    """Clearing `site` (required since) is refused where a record held one,
    and passes where it was already blank, in a different way or not; the plan
    says the same as the edit."""
    held = [_add(ctx, code=c, site="x") for c in "AB"]
    blank = _add(ctx, code="C", site="")
    absent = _add(ctx, code="D")
    _make_site_required(ctx)
    ids = [str(r.id) for r in [*held, blank, absent]]

    plan = ctx.record_svc.plan_bulk_edit({"site": None}, ids=ids)
    assert (plan.changing, plan.unchanged, plan.skipped) == (1, 1, 2)
    assert {s.reason for s in plan.skipped_records} == {"Missing required fields: site"}

    result = ctx.record_svc.bulk_edit({"site": None}, ids=ids)
    ctx.commit()
    assert (result.changed, result.unchanged, result.skipped) == (1, 1, 2)
    assert [_data(ctx, r).get("site") for r in held] == ["x", "x"]


def test_a_bulk_edit_refuses_a_unique_clash(ctx, trials):
    _add(ctx, code="A")
    b = _add(ctx, code="B")
    plan = ctx.record_svc.plan_bulk_edit({"code": "A"}, ids=[str(b.id)])
    assert plan.skipped == 1
    result = ctx.record_svc.bulk_edit({"code": "A"}, ids=[str(b.id)])
    assert result.skipped == 1 and _data(ctx, b)["code"] == "B"


# -- undo --------------------------------------------------------------------


def _last_entry(ctx: AppContext):
    return ctx.audit_svc.list_audit(limit=1)[0]


def test_undo_may_empty_a_required_field_again(ctx, trials):
    """Undoing the edit that filled in `site` puts back what the record held:
    an empty `site`, though it is required now."""
    rec = _add(ctx, code="A")
    _make_site_required(ctx)
    ctx.record_svc.patch(str(rec.id), {"site": "north"})
    ctx.commit()

    ctx.history_svc.revert(_last_entry(ctx).id)
    ctx.commit()
    assert "site" not in _data(ctx, rec)


def test_undo_still_refuses_a_unique_clash(ctx, trials):
    """B's code changed from B to C, then A took B: undoing B's change would
    give two records the code B, so it is left, as a restore is."""
    a = _add(ctx, code="A")
    b = _add(ctx, code="B")
    ctx.record_svc.patch(str(b.id), {"code": "C"})
    ctx.commit()
    entry = _last_entry(ctx)
    ctx.record_svc.patch(str(a.id), {"code": "B"})
    ctx.commit()

    try:
        ctx.history_svc.revert(entry.id)
    except ValidationError:
        pass
    ctx.commit()
    assert _data(ctx, b)["code"] == "C"


# -- a workflow's save and the HTTP route ------------------------------------


def test_a_workflow_save_is_held_to_the_same_rules(ctx, trials):
    _add(ctx, code="A")
    b = _add(ctx, code="B")
    wf = WorkflowContext(record=b, dataset=trials, _app_ctx=ctx)
    with pytest.raises(ValidationError, match="^Missing required fields: code$"):
        wf.patch_record(str(b.id), {"code": None})
    with pytest.raises(DuplicateRecordError):
        wf.patch_record(str(b.id), {"code": "A"})


def test_the_patch_route_answers_as_create_does(ctx, trials, client):
    _add(ctx, code="A")
    b = _add(ctx, code="B")
    made = client.post(
        "/api/collections/study/records",
        json={"schema_name": "trial", "data": {"code": ""}},
    )
    assert made.status_code == 422, made.text
    for merge in (True, False):
        res = client.patch(
            f"/api/records/{b.id}", json={"data": {"code": None}, "merge": merge}
        )
        assert res.status_code == 422, res.text
        assert res.json()["detail"] == made.json()["detail"]
        assert made.json()["detail"] == "Missing required fields: code"
    clash = client.patch(
        f"/api/records/{b.id}", json={"data": {"code": "A"}, "merge": True}
    )
    assert clash.status_code == 422 and "must be unique" in clash.json()["detail"]


def test_a_record_brought_in_with_its_id_keeps_an_empty_required_field(ctx, trials):
    """A record from a bundle or a copied project (`record_id` given) is the
    state it held there: an empty required field doesn't keep it out, but a
    unique clash still does."""
    import uuid

    _add(ctx, code="A")
    kept = ctx.record_svc.add(
        "study", "trial", {"code": "K", "site": None}, record_id=uuid.uuid4()
    )
    _make_site_required(ctx)
    came = ctx.record_svc.add(
        "study", "trial", {"code": "B", "site": None}, record_id=uuid.uuid4()
    )
    assert came.data["site"] is None and kept.data["code"] == "K"
    with pytest.raises(DuplicateRecordError):
        ctx.record_svc.add("study", "trial", {"code": "A"}, record_id=uuid.uuid4())


# -- a filter's "contains" ---------------------------------------------------


@pytest.mark.parametrize(
    "term, found", [("50%", ["50% done"]), ("a_b", ["a_b"]), ("a\\", ["a\\b"])]
)
def test_contains_finds_the_characters_as_written(ctx, trials, term, found):
    for code in ("50% done", "500", "a_b", "axb", "a\\b"):
        _add(ctx, code=code)
    tree = {"field": "code", "op": "contains", "value": term}
    rows = ctx.record_svc.query_records(
        RecordQuery(collection="study", schema="trial", filter_tree=tree)
    )
    assert [r.data["code"] for r in rows] == found
