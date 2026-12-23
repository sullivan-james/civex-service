"""One workflow after another (`triggers.workflow_finished`) and the
condition on automatic starts (`triggers.where`), on a device."""

from __future__ import annotations

import pytest

from civex.context import AppContext
from civex.domain.dtos import ErrorEnvelope
from civex.domain.query import RecordQuery
from civex.workflows.definition import parse_workflow


_STEP = "steps:\n  - id: s\n    run: 'true'\n"


def _write(ctx: AppContext, name: str, body: str) -> None:
    d = ctx.config.civex_dir / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yaml").write_text(f"format: 2\nname: {name}\n{body}{_STEP}")


@pytest.fixture()
def docs(ctx: AppContext, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string"), ("note", "string")])
    make_collection("c")
    recs = [
        ctx.record_svc.add("c", "doc", {"title": str(i), "note": "x" if i else None})
        for i in range(3)
    ]
    ctx.commit()
    return recs


def _run(ctx: AppContext, name: str, records, trigger_detail=None):
    """A run of `name` on `records`, claimed: as a device would have it."""
    job = ctx.job_svc._repo.enqueue(
        name,
        records[0].id if records else None,
        "manual",
        trigger_detail=trigger_detail
        if trigger_detail is not None
        else (
            {"record_ids": [str(r.id) for r in records]} if len(records) > 1 else None
        ),
    )
    ctx.commit()
    claimed = ctx.job_svc.claim_pending(names=[name])
    assert claimed is not None and claimed.id == job.id
    return job


def _pending(ctx: AppContext, name: str):
    return ctx.job_svc.list_jobs(status="pending", workflow=name)


def _fail(ctx, job, place="device"):
    ctx.job_svc.mark_failed(
        job.id, ErrorEnvelope.from_exception(ValueError("x")), place=place
    )
    ctx.commit()


# -- parsing ---------------------------------------------------------------------


def test_a_workflow_can_follow_another_and_be_held_to_a_condition() -> None:
    wf = parse_workflow(
        "format: 2\nname: b\ntriggers:\n"
        "  workflow_finished: {workflow: a}\n  record_created: {schema: doc}\n"
        "  where: {field: note, op: is_null, value: false}\n" + _STEP
    )
    assert wf.triggers is not None and wf.triggers.workflow_finished is not None
    assert wf.triggers.workflow_finished.workflow == "a"
    assert wf.triggers.workflow_finished.when == "succeeded"
    assert wf.triggers.where == {"field": "note", "op": "is_null", "value": False}


@pytest.mark.parametrize(
    "triggers",
    [
        "  workflow_finished: {workflow: b}\n",  # itself
        "  workflow_finished: {workflow: a, when: sometimes}\n",
        "  where: {field: note, op: nearly}\n",  # not a filter
        "  where: {and: []}\n",
    ],
)
def test_a_bad_trigger_is_refused(triggers: str) -> None:
    with pytest.raises(ValueError):
        parse_workflow("format: 2\nname: b\ntriggers:\n" + triggers + _STEP)


def test_a_condition_needs_a_kind_of_record() -> None:
    with pytest.raises(ValueError, match="records of one kind"):
        parse_workflow(
            "format: 2\nname: b\ntriggers:\n  workflow_finished: {workflow: a}\n"
            "  where: {field: note, op: is_null}\n" + _STEP
        )


# -- RecordQuery.ids and passing -----------------------------------------------


def test_a_query_can_be_held_to_ids(ctx, docs) -> None:
    some = [str(docs[0].id), str(docs[2].id)]
    got = ctx.record_svc.query_records(RecordQuery(schema="doc", ids=some))
    assert sorted(str(r.id) for r in got) == sorted(some)
    assert ctx.record_svc.query_records(RecordQuery(schema="doc", ids=[])) == []
    assert len(ctx.record_svc.query_records(RecordQuery(schema="doc"))) == 3


def test_passing_keeps_the_records_the_condition_lets_through(ctx, docs) -> None:
    ids = [r.id for r in docs]
    base = (
        "format: 2\nname: b\ntriggers:\n  workflow_finished: {workflow: a}\n"
        "  record_created: {schema: doc}\n"
    )
    empty = parse_workflow(
        base + "  where: {field: note, op: is_null, value: true}\n" + _STEP
    )
    filled = parse_workflow(
        base + "  where: {field: note, op: is_null, value: false}\n" + _STEP
    )
    none = parse_workflow(base + _STEP)
    assert ctx.job_svc.passing(empty, ids) == [docs[0].id]
    assert ctx.job_svc.passing(filled, ids) == [docs[1].id, docs[2].id]
    assert ctx.job_svc.passing(none, ids) == ids  # no condition: all, as given
    assert ctx.job_svc.passing(filled, [str(i) for i in reversed(ids)]) == [
        str(docs[2].id),
        str(docs[1].id),
    ]


# -- record triggers and schedules held back ---------------------------------------


def test_record_triggers_are_held_to_the_condition(ctx, docs) -> None:
    _write(
        ctx,
        "tag",
        "triggers:\n  record_created: {schema: doc}\n  record_updated: {schema: doc}\n"
        "  where: {field: title, op: eq, value: go}\n",
    )
    ctx.record_svc.add("c", "doc", {"title": "stay"})
    ctx.commit()
    assert _pending(ctx, "tag") == []
    made = ctx.record_svc.add("c", "doc", {"title": "go"})
    ctx.commit()
    assert {j.trigger for j in _pending(ctx, "tag")} == {
        "record_created",
        "record_updated",
    }
    assert all(j.record_id == made.id for j in _pending(ctx, "tag"))
    # An edit that makes a record match starts it; the record is seen as saved.
    ctx.record_svc.update(str(docs[1].id), {"title": "go"})
    ctx.commit()
    assert docs[1].id in {j.record_id for j in _pending(ctx, "tag")}
    ctx.record_svc.update(str(docs[2].id), {"title": "nope"})
    ctx.commit()
    assert docs[2].id not in {j.record_id for j in _pending(ctx, "tag")}


def test_a_condition_that_cant_be_run_never_fails_a_save(ctx, docs) -> None:
    _write(
        ctx,
        "tag",
        "triggers:\n  record_created: {schema: doc}\n"
        "  where: {field: gone, op: eq, value: 1}\n",
    )
    made = ctx.record_svc.add("c", "doc", {"title": "a"})
    ctx.commit()
    assert made.id is not None and _pending(ctx, "tag") == []


def test_a_manual_run_is_not_held_to_the_condition(ctx, docs) -> None:
    _write(
        ctx,
        "tag",
        "triggers:\n  record_created: {schema: doc}\n"
        "  where: {field: title, op: eq, value: go}\n",
    )
    job = ctx.job_svc.enqueue_manual("tag", docs[0])
    wf = ctx.job_svc.find_workflow("tag")
    assert wf is not None
    many = ctx.job_svc.enqueue_many(wf, [r.id for r in docs])
    assert job.record_id == docs[0].id
    assert [j.batch_size for j in many] == [3]


def test_a_schedule_is_held_to_both_conditions(ctx, docs) -> None:
    wf = parse_workflow(
        "format: 2\nname: s\nenvironment: {image: 'img:1'}\ntriggers:\n"
        "  schedule: {cron: '0 2 * * *', schema: doc, where: {field: note, op: is_null, value: false}}\n"
        "  where: {field: title, op: eq, value: '2'}\n" + _STEP
    )
    (job,) = ctx.job_svc.enqueue_scheduled(wf)
    assert job.record_id == docs[2].id


# -- followers on a device ----------------------------------------------------------


def test_a_follower_runs_on_the_records_of_a_run_that_succeeded(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(ctx, "b", "triggers:\n  workflow_finished: {workflow: a}\n")
    _write(ctx, "c", "triggers:\n  workflow_finished: {workflow: a, when: finished}\n")
    parent = _run(ctx, "a", docs[:2])
    ctx.job_svc.mark_completed(parent.id)
    ctx.commit()
    (b,) = _pending(ctx, "b")
    assert b.trigger == "workflow_finished" and b.depth == 1
    assert b.trigger_detail["caused_by"] == {"job_id": str(parent.id), "workflow": "a"}
    assert b.trigger_detail["record_ids"] == [str(docs[0].id), str(docs[1].id)]
    (c,) = _pending(ctx, "c")
    assert c.trigger_detail["record_ids"] == b.trigger_detail["record_ids"]


def test_a_failed_run_starts_only_what_follows_it_either_way(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(ctx, "b", "triggers:\n  workflow_finished: {workflow: a}\n")
    _write(ctx, "c", "triggers:\n  workflow_finished: {workflow: a, when: finished}\n")
    _fail(ctx, _run(ctx, "a", docs[:1]))
    assert _pending(ctx, "b") == []  # its records failed
    assert [j.record_id for j in _pending(ctx, "c")] == [docs[0].id]


def test_a_stopped_run_starts_nothing(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(ctx, "c", "triggers:\n  workflow_finished: {workflow: a, when: finished}\n")
    ctx.job_svc.mark_cancelled(_run(ctx, "a", docs[:1]).id)
    ctx.commit()
    assert _pending(ctx, "c") == []


def test_a_run_stopped_on_its_last_step_starts_nothing(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(ctx, "c", "triggers:\n  workflow_finished: {workflow: a, when: finished}\n")
    job = _run(ctx, "a", docs[:1])
    ctx.job_svc.cancel_job(job.id)
    ctx.job_svc.mark_completed(job.id)  # the worker finishes anyway
    ctx.commit()
    assert ctx.job_svc.get_job(job.id).status == "cancelled"
    assert _pending(ctx, "c") == []


@pytest.mark.parametrize(("place", "started"), [("device", 1), ("server", 0)])
def test_run_pending_starts_followers_only_on_a_device(
    ctx, docs, place, started
) -> None:
    from civex.config import FileConfigStore, load_config_at
    from civex.domain import permissions as p
    from civex.domain.permissions import Permissions
    from civex.project import Project
    from civex.workflows.host import run_pending

    runs_on = "environment: {image: 'img:1'}\n"
    _write(ctx, "a", runs_on)
    _write(
        ctx,
        "b",
        runs_on + "triggers:\n  workflow_finished: {workflow: a, when: finished}\n",
    )
    ctx.job_svc._repo.enqueue("a", docs[0].id, "manual")
    ctx.commit()
    proj = Project(
        config=load_config_at(ctx.config.project_root),
        config_store=FileConfigStore(ctx.config.project_root),
        actor="bot",
        permissions=Permissions.of(p.READ, p.WRITE_RECORDS),
    )
    wfs = {n: ctx.job_svc.find_workflow(n) for n in ("a", "b")}
    (run,) = run_pending(proj, workflows={"a": wfs["a"]}, place=place)
    assert run.status in ("completed", "failed")
    from civex.context import build_local_context
    from civex.config import load_config

    fresh = build_local_context(load_config())
    try:
        assert len(fresh.job_svc.list_jobs(status="pending", workflow="b")) == started
    finally:
        fresh.close()


def test_a_follower_is_held_to_its_condition(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(
        ctx,
        "b",
        "triggers:\n  workflow_finished: {workflow: a}\n"
        "  record_created: {schema: doc}\n"
        "  where: {field: note, op: is_null, value: false}\n",
    )
    ctx.job_svc.mark_completed(_run(ctx, "a", docs).id)
    ctx.commit()
    (b,) = _pending(ctx, "b")
    assert b.trigger_detail["record_ids"] == [str(r.id) for r in docs[1:]]


def test_a_follower_takes_the_records_a_run_made_of_its_own_kind(
    ctx, docs, make_schema
) -> None:
    """A run on a record of one kind that makes records of another: the follower of
    that other kind gets what was made or changed, never the record it ran on."""
    make_schema("folder", fields=[("name", "string")])
    folder = ctx.record_svc.add("c", "folder", {"name": "f"})
    ctx.commit()
    _write(ctx, "a", "triggers: {record_created: {schema: folder}}\n")
    _write(
        ctx,
        "b",
        "triggers:\n  workflow_finished: {workflow: a}\n"
        "  record_created: {schema: doc}\n",
    )
    _write(
        ctx,
        "f",
        "triggers:\n  workflow_finished: {workflow: a}\n"
        "  record_created: {schema: folder}\n",
    )
    made = [
        {"action": "created", "record_id": str(docs[0].id), "schema_name": "doc"},
        {"action": "updated", "record_id": str(docs[1].id), "schema_name": "doc"},
        {"action": "deleted", "record_id": str(docs[2].id), "schema_name": "doc"},
    ]
    ctx.job_svc.mark_completed(_run(ctx, "a", [folder]).id, affected_records=made)
    ctx.commit()
    (b,) = _pending(ctx, "b")
    assert b.trigger_detail["record_ids"] == [str(docs[0].id), str(docs[1].id)]
    (f,) = _pending(ctx, "f")  # the folder kind still gets the folder
    assert f.record_id == folder.id


def test_passing_can_hold_ids_to_the_workflows_kind(ctx, docs, make_schema) -> None:
    make_schema("folder", fields=[("name", "string")])
    folder = ctx.record_svc.add("c", "folder", {"name": "f"})
    ctx.commit()
    wf = parse_workflow(
        "format: 2\nname: b\ntriggers: {record_created: {schema: doc}}\n" + _STEP
    )
    ids = [folder.id, docs[0].id]
    assert ctx.job_svc.passing(wf, ids) == ids  # no condition: as given
    assert ctx.job_svc.passing(wf, ids, same_kind=True) == [docs[0].id]


def test_a_run_about_no_record_starts_only_a_follower_with_no_kind(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(ctx, "b", "triggers:\n  workflow_finished: {workflow: a}\n")
    _write(
        ctx,
        "k",
        "triggers:\n  workflow_finished: {workflow: a}\n"
        "  record_created: {schema: doc}\n",
    )
    ctx.job_svc.mark_completed(_run(ctx, "a", []).id)
    ctx.commit()
    (b,) = _pending(ctx, "b")
    assert b.record_id is None
    assert _pending(ctx, "k") == []


def test_a_chain_never_repeats_a_workflow(ctx, docs) -> None:
    _write(ctx, "a", "triggers:\n  workflow_finished: {workflow: b}\n")
    _write(ctx, "b", "triggers:\n  workflow_finished: {workflow: a}\n")
    ctx.job_svc.mark_completed(_run(ctx, "a", docs[:1]).id)
    ctx.commit()
    (b,) = _pending(ctx, "b")
    claimed = ctx.job_svc.claim_pending(names=["b"])
    assert claimed is not None and claimed.id == b.id
    ctx.job_svc.mark_completed(b.id)
    ctx.commit()
    assert _pending(ctx, "a") == []  # a is already in the chain


def test_a_follower_that_is_off_or_paused_automation_starts_nothing(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(ctx, "b", "enabled: false\ntriggers:\n  workflow_finished: {workflow: a}\n")
    ctx.job_svc.mark_completed(_run(ctx, "a", docs[:1]).id)
    ctx.commit()
    assert _pending(ctx, "b") == []
    _write(ctx, "b", "triggers:\n  workflow_finished: {workflow: a}\n")
    job = _run(ctx, "a", docs[:1])
    ctx.job_svc.set_paused(True)
    ctx.job_svc.mark_completed(job.id)
    ctx.commit()
    ctx.job_svc.set_paused(False)
    assert _pending(ctx, "b") == []


def test_a_host_starts_its_own_followers(ctx, docs) -> None:
    _write(ctx, "a", "")
    _write(ctx, "b", "triggers:\n  workflow_finished: {workflow: a, when: finished}\n")
    ctx.job_svc.mark_completed(_run(ctx, "a", docs[:1]).id, place="server")
    _fail(ctx, _run(ctx, "a", docs[:1]), place="server")
    ctx.commit()
    assert _pending(ctx, "b") == []


def test_queuing_a_follower_never_fails_recording_the_outcome(
    ctx, docs, monkeypatch
) -> None:
    _write(ctx, "a", "")
    _write(ctx, "b", "triggers:\n  workflow_finished: {workflow: a}\n")
    job = _run(ctx, "a", docs[:1])
    real = ctx.job_svc._repo.enqueue

    def broken(name, record_id, trigger, **kw):
        real(name, record_id, trigger, **kw)  # written, then the queuing fails
        raise RuntimeError("database gone")

    monkeypatch.setattr(ctx.job_svc._repo, "enqueue", broken)
    ctx.job_svc.mark_completed(job.id)
    ctx.commit()  # the session is still usable
    monkeypatch.undo()
    assert ctx.job_svc.get_job(job.id).status == "completed"
    assert _pending(ctx, "b") == []
