"""`permissions.data`: what a workflow may change, checked as a run saves; and
`permissions.review`, a run's changes held until someone approves them."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from civex.domain.exceptions import ValidationError
from civex.server.models import RunChangesResponse, WorkflowJobResponse
from civex.server.routers.runs import _add_saving
from civex.workflows import review
from civex.workflows.definition import WorkflowDef, parse_workflow
from civex.workflows.may_change import (
    REVIEW_DAYS,
    ChangeGate,
    ChangeRule,
    field_ops,
)
from civex.workflows.trial import try_workflow


SHELVE = """
name: shelve
permissions: {data: [{kind: book, fields: [status], can: [update]}]}
steps:
  - id: mark
    plugin: civex.set_fields@1
    config: {fields: {status: shelved, shelf: B2}}
"""


@pytest.fixture
def library(ctx, make_collection, make_schema, make_record):
    make_collection("library")
    make_schema(
        "book", fields=[("title", "string"), ("status", "string"), ("shelf", "string")]
    )
    book = make_record(
        "library", "book", {"title": "Dune", "status": "new", "shelf": "A1"}
    )
    ctx.workflow_svc._dir.mkdir(parents=True, exist_ok=True)
    ctx.commit()
    return book


def _write(ctx, text: str) -> None:
    name = parse_workflow(text).name
    (ctx.workflow_svc._dir / f"{name}.yaml").write_text(text)
    ctx.commit()


def _run(ctx, name: str, book):
    from civex.cli.utils import drain_jobs

    job = ctx.job_svc.enqueue_manual(name, book)
    ctx.commit()
    drain_jobs(ctx)
    ctx.rollback()
    return ctx.job_svc.get_job(job.id)


def _book(ctx, book) -> dict:
    ctx.rollback()
    return ctx.record_svc.get(str(book.id)).data


# -- the declaration and the gate


def test_an_entry_names_a_collection_or_a_kind_and_something_it_may_do() -> None:
    with pytest.raises(Exception, match="names a `collection` or a `kind`"):
        ChangeRule.model_validate({"can": ["update"]})
    with pytest.raises(Exception):
        ChangeRule.model_validate({"kind": "book", "can": []})
    with pytest.raises(Exception):
        ChangeRule.model_validate({"kind": "book", "can": ["rename"]})


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_a_new_workflow_may_change_nothing() -> None:
    wf = parse_workflow("name: w\nsteps: [{id: a, run: ls}]\n")
    assert wf.permissions.data is None and wf.permissions.review is False
    gate = ChangeGate(wf.permissions.data)
    gate.by_proposal = True  # what a code step proposed
    assert not gate.check(None, "library", "book", "update", "status")
    declared = ChangeGate([])  # declared empty: not even a built-in step
    assert not declared.check(None, "library", "book", "update", "status")


def test_without_a_declaration_only_built_in_steps_save() -> None:
    gate = ChangeGate(None)
    assert gate.check(None, "library", "book", "update", "status")  # a built-in
    gate.by_proposal = True
    assert not gate.check(None, "library", "book", "update", "status")
    assert gate.refused_count == 1


def test_the_gate_holds_to_kind_collection_field_and_operation() -> None:
    gate = ChangeGate(
        [
            ChangeRule(kind="book", fields=["status"], can=["update"]),
            ChangeRule(collection="loans", can=["add", "delete"]),
        ]
    )
    assert gate.check(None, "library", "book", "update", "status")
    assert not gate.check(None, "library", "book", "update", "shelf", label="Shelf")
    assert not gate.check(None, "library", "book", "delete")
    assert gate.check(None, "loans", "loan", "add")
    assert not gate.check(None, "library", "loan", "add")
    assert [r["reason"] for r in gate.refused] == [
        "changes Shelf, which this workflow may not change",
        "deletes a book record in library, which this workflow may not do",
        "adds a loan record in library, which this workflow may not do",
    ]
    assert gate.refused_count == 3


def test_a_trial_is_never_refused_and_says_what_it_wanted() -> None:
    gate = ChangeGate([], observe=True)
    assert gate.check(None, "library", "book", "update", "status")
    assert gate.check(None, "library", "book", "update", "shelf")
    assert gate.check(None, "loans", "loan", "add")
    assert gate.refused_count == 3
    assert gate.wanted() == [
        {
            "collection": "library",
            "kind": "book",
            "fields": ["shelf", "status"],
            "can": ["update"],
        },
        {"collection": "loans", "kind": "loan", "can": ["add"]},
    ]


def test_file_fields_add_and_remove_files() -> None:
    a, b = {"sha256": "a"}, {"sha256": "b"}
    assert field_ops("file_list", [a], [a, b]) == ["add_files"]
    assert field_ops("file_list", [a, b], [a]) == ["remove_files"]
    assert field_ops("file", a, b) == ["add_files", "remove_files"]
    assert field_ops("string", "x", "y") == ["update"]


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_an_old_save_to_record_step_is_dropped() -> None:
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "steps": [
                {"id": "a", "run": "ls"},
                {"id": "save", "plugin": "civex.apply@1"},
            ],
        }
    )
    assert [s.id for s in wf.steps] == ["a"]


# -- a run


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_a_run_saves_what_is_allowed_and_lists_the_rest(ctx, library) -> None:
    _write(ctx, SHELVE)
    job = _run(ctx, "shelve", library)
    assert job.status == "completed", job.error
    assert _book(ctx, library) == {"title": "Dune", "status": "shelved", "shelf": "A1"}
    assert job.saving["not_allowed_count"] == 1
    [refused] = job.saving["not_allowed"]
    assert refused["field"] == "shelf" and refused["record_id"] == str(library.id)
    assert refused["reason"] == "changes Shelf, which this workflow may not change"

    out = RunChangesResponse(
        kinds=[], fields=[], fields_partial=False, records=[], more_records=0, total=0
    )
    _add_saving(ctx, out, [job.id])
    assert out.not_allowed_count == 1 and out.not_allowed[0].field == "shelf"
    # The runs list says so too.
    assert WorkflowJobResponse.from_dto(job).not_allowed_count == 1


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_a_workflow_of_built_in_steps_alone_needs_no_declaration(ctx, library) -> None:
    """A workflow made before `permissions` existed, of built-in steps only, keeps
    working: what its steps are set to save is saved."""
    _write(
        ctx,
        SHELVE.replace(
            "permissions: {data: [{kind: book, fields: [status], can: [update]}]}\n", ""
        ),
    )
    job = _run(ctx, "shelve", library)
    assert job.status == "completed", job.error
    assert _book(ctx, library) == {"title": "Dune", "status": "shelved", "shelf": "B2"}
    assert not (job.saving or {}).get("not_allowed_count")


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_a_run_that_may_change_nothing_saves_nothing(ctx, library) -> None:
    _write(
        ctx,
        SHELVE.replace(
            "permissions: {data: [{kind: book, fields: [status], can: [update]}]}\n",
            "permissions: {data: []}\n",
        ),
    )
    job = _run(ctx, "shelve", library)
    assert job.status == "completed"
    assert _book(ctx, library)["status"] == "new"
    assert job.saving["not_allowed_count"] == 2


# -- review before saving

REVIEWED = SHELVE.replace("permissions: {data:", "permissions: {review: true, data:")


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_a_reviewed_run_holds_its_changes_until_approved(ctx, library) -> None:
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    assert job.status == "review"
    assert _book(ctx, library)["status"] == "new"  # held, not saved
    assert job.saving["held_count"] == 1 and job.saving["not_allowed_count"] == 1
    until = datetime.fromisoformat(job.saving["held_until"])
    assert timedelta(days=REVIEW_DAYS - 1) < until - datetime.now(timezone.utc)

    out = RunChangesResponse(
        kinds=[], fields=[], fields_partial=False, records=[], more_records=0, total=0
    )
    _add_saving(ctx, out, [job.id])
    [held] = out.held
    assert held.action == "changed" and held.name and held.fields[0]["name"] == "status"
    assert held.fields[0]["after"] == "shelved"

    done = review.approve(ctx, job.id, ctx.job_svc.find_workflow)
    assert done.status == "completed"
    assert _book(ctx, library)["status"] == "shelved"
    assert done.saving["approved_count"] == 1
    assert {a["record_id"] for a in done.affected_records} == {str(library.id)}
    with pytest.raises(ValidationError, match="isn't waiting for review"):
        review.approve(ctx, job.id, ctx.job_svc.find_workflow)


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_approving_checks_the_declaration_as_it_is_now(ctx, library) -> None:
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    _write(ctx, REVIEWED.replace("fields: [status]", "fields: [title]"))
    done = review.approve(ctx, job.id, ctx.job_svc.find_workflow)
    assert done.status == "completed"
    assert _book(ctx, library)["status"] == "new"
    assert done.saving["not_allowed_count"] == 2  # shelf at the run, status now


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_rejecting_saves_nothing(ctx, library) -> None:
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    done = review.reject(ctx, job.id)
    assert done.status == "rejected" and done.saving["rejected_count"] == 1
    assert "held" not in done.saving
    assert _book(ctx, library)["status"] == "new"


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_approving_starts_what_follows_and_rejecting_does_not(ctx, library) -> None:
    _write(ctx, REVIEWED)
    _write(
        ctx,
        "name: after\nrecord_schema: book\ntriggers:\n"
        "  workflow_finished: {workflow: shelve}\n"
        "steps:\n  - id: s\n    plugin: civex.set_fields@1\n"
        "    config: {fields: {shelf: C3}}\n",
    )

    def followers() -> list:
        ctx.rollback()
        return [j for j in ctx.job_svc.list_jobs() if j.workflow_name == "after"]

    held = _run(ctx, "shelve", library)
    assert held.status == "review" and followers() == []
    review.reject(ctx, held.id)
    assert followers() == []

    held = _run(ctx, "shelve", library)
    review.approve(ctx, held.id, ctx.job_svc.find_workflow)
    [after] = followers()
    assert after.record_id == library.id and after.trigger == "workflow_finished"


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_held_changes_lapse(ctx, library) -> None:
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    assert review.expire_held(ctx) == 0
    later = datetime.now(timezone.utc) + timedelta(days=REVIEW_DAYS + 1)
    assert review.expire_held(ctx, later) == 1
    gone = ctx.job_svc.get_job(job.id)
    assert gone.status == "expired" and gone.saving["expired_count"] == 1
    assert _book(ctx, library)["status"] == "new"


# -- a trial


@pytest.mark.skip(reason="format 2: rewritten in C4")
def test_a_trial_says_what_it_would_change_and_what_is_not_allowed(
    ctx, library
) -> None:
    result = try_workflow(ctx, parse_workflow(SHELVE), str(library.id))
    assert [n["field"] for n in result.not_allowed] == ["shelf"]
    assert result.wanted == [
        {
            "collection": "library",
            "kind": "book",
            "fields": ["shelf", "status"],
            "can": ["update"],
        }
    ]
    assert _book(ctx, library)["status"] == "new"
