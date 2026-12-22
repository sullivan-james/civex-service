"""A run's save is its own stage after the steps: a step only proposes
("Proposed: ..."), the save says per kind and field what was saved, not
allowed (and why) and already so; a trial shows what a run would save."""

from __future__ import annotations

import pytest

from civex.server.models import SaveStageResponse
from civex.workflows.definition import WorkflowDef
from civex.workflows.logs import is_step_mark
from civex.workflows.may_change import ChangeGate, ChangeRule
from civex.workflows.pending import Pending, said_of
from civex.workflows.step_contract import Proposal
from civex.workflows.trial import try_workflow
from civex.workflows.workflow_context import WorkflowContext

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")



@pytest.fixture
def book(ctx, make_collection, make_schema, make_record):
    make_collection("library")
    make_schema(
        "book", fields=[("title", "string"), ("status", "string"), ("shelf", "string")]
    )
    rec = make_record(
        "library", "book", {"title": "Dune", "status": "new", "shelf": "A1"}
    )
    ctx.commit()
    return rec


def _proposal(rid: str, fields: dict) -> Proposal:
    return Proposal(step="score", set={rid: fields}, create=[], delete=[], anchor={})


def test_a_step_proposes_and_never_says_saved() -> None:
    p = _proposal("r1", {f"f{i}": i for i in range(7)})
    line = said_of(p)
    assert line == "Proposed: 7 fields on 1 record (f0, f1, f2, f3, f4, …)"
    assert is_step_mark(f"[score] {line}")
    assert said_of(_proposal("r1", {})) is None


def test_the_save_says_saved_not_allowed_and_unchanged(ctx, book) -> None:
    rid = str(book.id)
    wf_ctx = WorkflowContext(record=book, dataset=None, _app_ctx=ctx, workflow_name="w")
    wf_ctx.gate = ChangeGate(
        [ChangeRule(kind="book", fields=["status"], can=["update"])]
    )
    pending = Pending()
    pending.add(_proposal(rid, {"status": "shelved", "shelf": "B2", "title": "Dune"}))
    pending.apply(wf_ctx)

    assert ctx.record_svc.get(rid).data["status"] == "shelved"
    assert ctx.record_svc.get(rid).data["shelf"] == "A1"
    stage = wf_ctx.gate.save_stage()
    assert (stage["saved"], stage["not_allowed"], stage["unchanged"]) == (1, 1, 1)
    rows = {r["field"]: r for r in stage["rows"]}
    assert rows["shelf"]["not_allowed"] == 1
    assert rows["shelf"]["reason"] == "book: can't edit this field"
    assert rows["status"]["saved"] == 1
    assert rows["title"]["unchanged"] == 1
    assert pending.said == [
        "Saved 1 change",
        "Not allowed: 1 change (book: can't edit this field)",
        "Unchanged: 1 change",
    ]
    assert all(is_step_mark(line) for line in pending.said)
    assert all("may" not in line for line in pending.said)


def test_a_kind_it_cannot_change_at_all() -> None:
    gate = ChangeGate([ChangeRule(kind="loan", can=["add"])])
    gate.by_proposal = True
    assert not gate.check(None, "library", "Selection", "update", "dc_mean")
    assert gate.save_stage()["rows"][0]["reason"] == "Selection: can't edit"


def test_a_trial_shows_what_a_run_would_save(ctx, book) -> None:
    wf = WorkflowDef.model_validate(
        {
            "name": "shelve",
            "permissions": {
                "data": [{"kind": "book", "fields": ["status"], "can": ["update"]}]
            },
            "steps": [
                {
                    "id": "mark",
                    "plugin": "civex.set_fields@1",
                    "config": {"fields": {"status": "shelved", "shelf": "B2"}},
                }
            ],
        }
    )
    result = try_workflow(ctx, wf, str(book.id))
    assert result.ok, result.error
    [change] = result.changes
    assert [f.field for f in change.fields] == ["status"]  # shelf: not allowed
    assert result.save is not None
    assert (result.save["saved"], result.save["not_allowed"]) == (1, 1)
    out = result.to_dict()["save"]
    stage = SaveStageResponse.from_saved(out)
    assert stage is not None and stage.not_allowed == 1


def test_save_stages_of_one_run_add_up() -> None:
    row = {"kind": "book", "collection": "c", "op": "update", "field": "shelf"}
    a = {
        "rows": [
            {
                **row,
                "saved": 0,
                "not_allowed": 2,
                "unchanged": 0,
                "reason": "book: can't edit",
            }
        ],
        "saved": 0,
        "not_allowed": 2,
        "unchanged": 0,
    }
    b = {
        "rows": [
            {
                **row,
                "saved": 0,
                "not_allowed": 3,
                "unchanged": 1,
                "reason": "book: can't edit",
            }
        ],
        "saved": 0,
        "not_allowed": 3,
        "unchanged": 1,
    }
    merged = SaveStageResponse.merged([a, b])
    assert merged is not None
    assert merged.not_allowed == 5 and merged.unchanged == 1
    assert (
        merged.rows[0].not_allowed == 5 and merged.rows[0].reason == "book: can't edit"
    )
    assert SaveStageResponse.merged([]) is None


def test_save_progress_says_at_the_start_about_once_a_second_and_at_the_end() -> None:
    from civex.workflows.progress import SaveProgress

    now = [0.0]
    told: list[tuple[int, int]] = []
    going = SaveProgress(
        5, lambda r: told.append((r["done"], r["total"])), clock=lambda: now[0]
    )
    going.tick()
    now[0] = 1.5
    going.tick()
    going.tick()
    going.end()
    assert told == [(0, 5), (2, 5), (5, 5)]


@pytest.fixture
def items(ctx, make_collection, make_schema, make_record):
    make_collection("things")
    make_schema("item", fields=[("label", "string"), ("state", "string")])
    out = [make_record("things", "item", {"label": f"n{i}"}) for i in range(3)]
    ctx.commit()
    return out


def test_a_save_says_how_far_it_has_got_and_still_saves_all(ctx, items) -> None:
    wf_ctx = WorkflowContext(
        record=items[0], dataset=None, _app_ctx=ctx, workflow_name="w"
    )
    wf_ctx.gate = ChangeGate([ChangeRule(kind="item", can=["update"])])
    pending = Pending()
    pending.add(
        Proposal(
            step="mark",
            set={str(r.id): {"state": "seen"} for r in items},
            create=[],
            delete=[],
            anchor={},
        )
    )
    told: list[dict] = []
    pending.apply(wf_ctx, told.append)
    assert [(r["done"], r["total"]) for r in told] == [(0, 3), (3, 3)]
    assert told[-1]["save"]["saved"] == 3
    assert all(ctx.record_svc.get(str(r.id)).data["state"] == "seen" for r in items)


def test_a_listener_that_fails_never_fails_the_save(ctx, items) -> None:
    wf_ctx = WorkflowContext(
        record=items[0], dataset=None, _app_ctx=ctx, workflow_name="w"
    )
    wf_ctx.gate = ChangeGate([ChangeRule(kind="item", can=["update"])])
    pending = Pending()
    pending.add(
        Proposal(
            step="mark",
            set={str(items[0].id): {"state": "x"}},
            create=[],
            delete=[],
            anchor={},
        )
    )

    def broken(_report: dict) -> None:
        raise RuntimeError("looking on failed")

    pending.apply(wf_ctx, broken)
    assert ctx.record_svc.get(str(items[0].id)).data["state"] == "x"
