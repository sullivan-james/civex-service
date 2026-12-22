"""`host.try_for_host`: what a host's worker calls to try the editor's workflow
on its runner. civex's own trial, answered per record, nothing kept."""

from __future__ import annotations

import dataclasses

from civex.context import build_context
from civex.domain import features as f
from civex.domain.exceptions import NotFoundError, StepExecutionError
from civex.project import Project
from civex.workflows import host
from civex.workflows.contract import TaskResult
from workflows.tasks import FakeRunner
import pytest


_WF = """
format: 2
name: w
environment: {image: "img:1"}
triggers: {record_created: {schema: doc}}
steps:
  - {id: first, run: "true"}
  - {id: go, run: "true"}
"""


def _setup(ctx):
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.schema_svc.create("other")
    ctx.collection_svc.create("c")
    a = ctx.record_svc.add("c", "doc", {"title": "old"})
    b = ctx.record_svc.add("c", "doc", {"title": "old"})
    o = ctx.record_svc.add("c", "other", {})
    ctx.commit()
    return a, b, o


def _project(ctx, runner):
    return dataclasses.replace(
        Project.local(ctx.config),
        features=frozenset({f.WORKFLOW_RUNS, f.HOSTED_RUNS}),
        step_runner=runner,
    )


def test_each_record_is_tried_on_the_runner_and_nothing_is_kept(ctx) -> None:
    a, b, o = _setup(ctx)
    runner = FakeRunner()
    told: list[str] = []
    got = host.try_for_host(
        _project(ctx, runner),
        _WF,
        [str(a.id), str(o.id), str(b.id), "nope"],
        on_record=lambda r: told.append(r.record_id),
    )
    assert [r.record_id for r in got] == [str(a.id), str(o.id), str(b.id), "nope"]
    assert told == [r.record_id for r in got]
    assert runner.ran == ["first", "go"] * 3
    first = got[0]
    assert first.ok and first.name is not None and first.problem is None
    assert first.steps and first.would_start == {} and first.changes == []
    # a trial isn't tied to a kind; a record that does not exist is a problem
    assert got[1].ok and got[1].problem is None
    assert got[3].problem and not got[3].ok
    assert ctx.record_svc.get(str(a.id)).data["title"] == "old"


def test_stopping_leaves_out_the_records_not_yet_tried(ctx) -> None:
    a, b, _ = _setup(ctx)
    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 1  # asked once before the first record, then stop

    got = host.try_for_host(
        _project(ctx, FakeRunner()), _WF, [str(a.id), str(b.id)], should_stop=stop
    )
    assert len(got) <= 1
    assert (
        build_context(_project(ctx, FakeRunner()))
        .record_svc.get(str(a.id))
        .data["title"]
        == "old"
    )


def test_a_failing_step_is_an_answer_and_says_what_it_printed(ctx) -> None:
    a, _, _ = _setup(ctx)

    def play(doc, work):
        if doc["step"] == "go":
            return TaskResult(
                id="go",
                status="failed",
                error="the command exited with 1",
                log=["Traceback (most recent call last):", "KeyError: 'x'"],
            )

    (got,) = host.try_for_host(_project(ctx, FakeRunner(play)), _WF, [str(a.id)])
    assert not got.ok and "exited with 1" in str(got.error)
    log = got.log or ""
    assert "[go] Traceback (most recent call last):" in log
    assert log.index("KeyError: 'x'") < log.index("the command exited with 1")


def test_a_runner_that_cannot_run_is_an_answer_too(ctx) -> None:
    a, _, _ = _setup(ctx)

    def play(doc, work):
        raise StepExecutionError("no runner")

    (got,) = host.try_for_host(_project(ctx, FakeRunner(play)), _WF, [str(a.id)])
    assert not got.ok and "no runner" in str(got.error)


def test_a_made_up_record_is_made_tried_and_not_kept(ctx) -> None:
    import uuid

    _setup(ctx)
    made = {
        "id": str(uuid.uuid4()),
        "collection": "c",
        "schema_name": "doc",
        "data": {"title": "made up"},
    }
    (row,) = host.try_for_host(_project(ctx, FakeRunner()), _WF, [], made_up=made)
    assert row.made_up and row.ok and row.record_id == made["id"]
    with pytest.raises(NotFoundError):
        ctx.record_svc.get(made["id"])


def test_the_host_is_told_each_step_as_it_starts_and_ends(ctx) -> None:
    a, _, _ = _setup(ctx)
    told: list[tuple[str, list[tuple[str, str]]]] = []
    host.try_for_host(
        _project(ctx, FakeRunner()),
        _WF,
        [str(a.id)],
        on_step=lambda rid, steps: told.append(
            (rid, [(s["id"], s["state"]) for s in steps])
        ),
    )
    assert {rid for rid, _ in told} == {str(a.id)}
    states = [steps for _, steps in told]
    assert states[0] == [("first", "waiting"), ("go", "waiting")]
    assert ("first", "running") in states[1]
    assert states[-1] == [("first", "done"), ("go", "done")]
