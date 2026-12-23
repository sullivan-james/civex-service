"""Saving when a run ends: what it says of itself, a run held for review, and
what a trial shows of it. That Saves are one, and that a later failure undoes
them, is in `test_records_run_save`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from builtin_steps._steps import about
from civex.domain.exceptions import ValidationError
from civex.server.models import RunChangesResponse, SaveStageResponse
from civex.server.routers.runs import _add_saving
from civex.workflows import executor, review
from civex.workflows.definition import parse_workflow
from civex.workflows.progress import SaveProgress
from civex.workflows.review import REVIEW_DAYS
from civex.workflows.trial import try_workflow

SHELVE = """
format: 2
name: shelve
steps:
  - id: mark
    uses: civex/save
    config: {fields: {status: shelved, shelf: B2, title: Dune}}
"""
REVIEWED = SHELVE + "permissions: {review: true}\n"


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


def _changes(ctx, job) -> RunChangesResponse:
    out = RunChangesResponse(
        kinds=[], fields=[], fields_partial=False, records=[], more_records=0, total=0
    )
    _add_saving(ctx, out, [job.id])
    return out


def test_a_run_says_per_field_what_it_saved_and_what_was_already_so(
    ctx, library
) -> None:
    _write(ctx, SHELVE)
    job = _run(ctx, "shelve", library)
    assert job.status == "completed", job.error
    assert _book(ctx, library) == {"title": "Dune", "status": "shelved", "shelf": "B2"}
    stage = _changes(ctx, job).save
    assert stage is not None and (stage.saved, stage.unchanged) == (2, 1)
    assert {r.field: (r.saved, r.unchanged) for r in stage.rows} == {
        "status": (1, 0),
        "shelf": (1, 0),
        "title": (0, 1),
    }


def test_save_stages_of_one_run_add_up() -> None:
    row = {"kind": "book", "collection": "c", "op": "update", "field": "shelf"}
    a, b = (
        {"rows": [{**row, "saved": s, "unchanged": u}], "saved": s, "unchanged": u}
        for s, u in ((2, 0), (3, 1))
    )
    merged = SaveStageResponse.merged([a, b])
    assert merged is not None and (merged.saved, merged.unchanged) == (5, 1)
    assert merged.rows[0].saved == 5 and SaveStageResponse.merged([]) is None


def test_save_progress_says_at_the_start_about_once_a_second_and_at_the_end() -> None:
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


def test_a_save_says_how_far_it_has_got_and_a_bad_listener_never_stops_it(
    ctx, library
) -> None:
    told: list[dict] = []

    def listen(said: dict) -> None:
        told.append(said)
        raise RuntimeError("the listener broke")

    wf_ctx = about(ctx, library)
    wf_ctx.on_saving = listen
    executor.run(parse_workflow(SHELVE), wf_ctx)
    assert told[0]["done"] == 0 and told[-1]["done"] == told[-1]["total"] == 1
    assert told[-1]["save"]["saved"] == 2
    assert ctx.record_svc.get(str(library.id)).data["status"] == "shelved"


# -- review before saving


def test_a_reviewed_run_holds_its_changes_until_approved(ctx, library) -> None:
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    assert job.status == "review" and not job.affected_records
    assert _book(ctx, library)["status"] == "new"  # held, not saved
    until = datetime.fromisoformat(job.saving["held_until"])
    assert timedelta(days=REVIEW_DAYS - 1) < until - datetime.now(timezone.utc)

    [held] = _changes(ctx, job).held
    assert held.action == "changed" and held.name
    assert {f["name"]: f["after"] for f in held.fields} == {
        "status": "shelved",
        "shelf": "B2",
    }

    done = review.approve(ctx, job.id, ctx.job_svc.find_workflow)
    assert done.status == "completed" and done.saving["approved_count"] == 1
    assert _book(ctx, library)["status"] == "shelved"
    assert {a["record_id"] for a in done.affected_records} == {str(library.id)}
    with pytest.raises(ValidationError, match="isn't waiting for review"):
        review.approve(ctx, job.id, ctx.job_svc.find_workflow)


def test_approving_leaves_out_what_can_no_longer_be_saved(ctx, library) -> None:
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    ctx.record_svc.delete(str(library.id))
    ctx.commit()
    done = review.approve(ctx, job.id, ctx.job_svc.find_workflow)
    assert done.status == "completed" and done.saving["approved_count"] == 0
    [left] = _changes(ctx, done).not_allowed
    assert left.record_id == str(library.id) and "deleted" in left.reason


def test_a_refused_update_is_not_counted_and_not_held(ctx, library) -> None:
    ctx.schema_svc.set_unique_keys("book", [["title"]])
    other = ctx.record_svc.add("library", "book", {"title": "Emma", "status": "new"})
    ctx.commit()
    wf = parse_workflow(
        """
format: 2
name: retitle
steps:
  - id: make
    run: |
      printf 'id,title,status\\n%s,Dune,x\\n%s,Dune,y\\n' OTHER BOOK > out/rows.csv
    gives: {rows: {kind: table}}
  - {id: keep, uses: civex/save, gets: {rows: rows}, config: {schema: book}}
""".replace("OTHER", str(other.id)).replace("BOOK", str(library.id))
    )
    for held in (True, False):
        wf_ctx = about(ctx, library)
        rows = executor.run(wf, wf_ctx, review=held)
        assert rows[-1]["outputs"]["skipped"] == 1
        stage = wf_ctx.changes.save_stage()
        assert (stage["saved"], stage["unchanged"]) == (1, 1)  # the second row's
        if held:
            assert [o["record"] for o in wf_ctx.changes.ops] == [str(library.id)]


def test_what_was_inside_a_refused_record_is_not_counted_as_approved(
    ctx, library
) -> None:
    held = [
        {"op": "create", "collection": "gone", "kind": "book", "parent": None,
         "fields": {"title": "It"}, "ref": "@1"},
        {"op": "set", "record": "@1", "fields": {"shelf": "Z"}},
        {"op": "set", "record": str(library.id), "fields": {"shelf": "Z"}},
    ]  # fmt: skip
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    ctx.job_svc.set_saving(job.id, {**job.saving, "held": held})
    ctx.commit()
    done = review.approve(ctx, job.id, ctx.job_svc.find_workflow)
    assert done.saving["not_allowed_count"] == 1
    assert done.saving["approved_count"] == 1


def test_rejecting_saves_nothing(ctx, library) -> None:
    _write(ctx, REVIEWED)
    job = _run(ctx, "shelve", library)
    done = review.reject(ctx, job.id)
    assert done.status == "rejected" and done.saving["rejected_count"] == 1
    assert "held" not in done.saving
    assert _book(ctx, library)["status"] == "new"


def test_approving_starts_what_follows_and_rejecting_does_not(ctx, library) -> None:
    _write(ctx, REVIEWED)
    _write(
        ctx,
        "format: 2\nname: after\ntriggers:\n"
        "  workflow_finished: {workflow: shelve}\n"
        "steps:\n  - id: s\n    uses: civex/save\n"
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


def test_a_trial_shows_what_a_run_would_save(ctx, library) -> None:
    result = try_workflow(ctx, parse_workflow(SHELVE), str(library.id))
    assert result.ok, result.error
    [change] = result.changes
    assert {f.field for f in change.fields} == {"status", "shelf"}
    stage = SaveStageResponse.from_saved(result.to_dict()["save"])
    assert stage is not None and (stage.saved, stage.unchanged) == (2, 1)
    assert _book(ctx, library)["status"] == "new"
