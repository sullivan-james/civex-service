"""`host.try_for_host`: what a host's worker calls to try the editor's workflow
on its runner. civex's own trial, answered per record, nothing kept."""

from __future__ import annotations

import dataclasses

from civex.context import build_context
from civex.domain import features as f
from civex.project import Project
from civex.workflows import host
import pytest

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


_WF = """
name: w
setup: {hub: {image: img:1}}
record_schema: doc
steps:
  - id: save
    plugin: civex.set_fields@1
    config: {fields: {title: changed}}
  - id: go
    run: 'true'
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


class Runner:
    def __init__(self) -> None:
        self.asked: list[dict] = []

    def run(self, spec, request, work, timeout):
        self.asked.append(request)
        return {"contract": 1, "set": {}}


def _project(ctx, runner):
    return dataclasses.replace(
        Project.local(ctx.config),
        features=frozenset({f.WORKFLOW_RUNS, f.HOSTED_RUNS}),
        step_runner=runner,
    )


def test_each_record_is_tried_on_the_runner_and_nothing_is_kept(ctx) -> None:
    a, b, o = _setup(ctx)
    runner = Runner()
    told: list[str] = []
    got = host.try_for_host(
        _project(ctx, runner),
        _WF,
        [str(a.id), str(o.id), str(b.id), "nope"],
        on_record=lambda r: told.append(r.record_id),
    )
    assert [r.record_id for r in got] == [str(a.id), str(o.id), str(b.id), "nope"]
    assert told == [r.record_id for r in got]
    assert len(runner.asked) == 2  # the program step ran for the two docs
    first = got[0]
    assert first.ok and first.name is not None and first.problem is None
    assert [c["action"] for c in first.changes] == ["updated"]
    assert first.changes[0]["fields"][0]["after"] == "changed"
    assert first.steps and first.would_start == {}
    # the record of another kind, and the one that does not exist, are problems
    assert got[1].problem and "doc" in got[1].problem
    assert got[3].problem and not got[3].ok
    assert ctx.record_svc.get(str(a.id)).data["title"] == "old"


def test_a_failing_step_is_an_answer_not_an_error(ctx) -> None:
    a, _, _ = _setup(ctx)

    class Broken:
        def run(self, spec, request, work, timeout):
            from civex.domain.exceptions import StepExecutionError

            raise StepExecutionError("no runner")

    got = host.try_for_host(_project(ctx, Broken()), _WF, [str(a.id)])
    assert not got[0].ok and got[0].error is not None
    assert "no runner" in str(got[0].error)


def test_stopping_leaves_out_the_records_not_yet_tried(ctx) -> None:
    a, b, _ = _setup(ctx)
    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 1  # asked once before the first record, then stop

    got = host.try_for_host(
        _project(ctx, Runner()), _WF, [str(a.id), str(b.id)], should_stop=stop
    )
    assert len(got) <= 1
    assert (
        build_context(_project(ctx, Runner())).record_svc.get(str(a.id)).data["title"]
        == "old"
    )


_SHELL = """
name: w
setup: {hub: {image: img:1}}
record_schema: doc
steps:
  - id: go
    run: python go.py
"""


def test_a_failed_job_step_says_what_it_printed(ctx) -> None:
    a, _, _ = _setup(ctx)

    class JobRunner:
        def run(self, spec, request, work, timeout):
            raise AssertionError("a shell step goes as a job")

        def run_job(self, job, request, work, timeout):
            return {
                "steps": [
                    {
                        "id": "go",
                        "status": "failed",
                        "error": "the commands exited with 1",
                        "log": ["ERROR: no such file 'requirements.txt'"],
                    },
                ]
            }

    got = host.try_for_host(_project(ctx, JobRunner()), _SHELL, [str(a.id)])
    assert not got[0].ok
    assert "[go] ERROR: no such file 'requirements.txt'" in (got[0].log or "")


def test_a_step_whose_runner_raised_says_what_it_printed(ctx) -> None:
    a, _, _ = _setup(ctx)

    class Broken:
        def run(self, spec, request, work, timeout):
            from civex.domain.exceptions import StepExecutionError

            e = StepExecutionError("the commands exited with 1")
            e.log = ["Traceback (most recent call last):", "KeyError: 'x'"]  # type: ignore[attr-defined]
            raise e

    got = host.try_for_host(_project(ctx, Broken()), _WF, [str(a.id)])
    log = got[0].log or ""
    assert "[go] Traceback (most recent call last):" in log
    assert log.index("KeyError: 'x'") < log.index("the commands exited with 1")


def test_a_made_up_record_is_made_tried_and_not_kept(ctx) -> None:
    import uuid

    _setup(ctx)
    made = {
        "id": str(uuid.uuid4()),
        "collection": "c",
        "schema_name": "doc",
        "data": {"title": "made up"},
    }
    (row,) = host.try_for_host(_project(ctx, Runner()), _WF, [], made_up=made)
    assert row.made_up and row.ok and row.record_id == made["id"]
    assert [c["action"] for c in row.changes] == ["updated"]
    assert row.changes[0]["fields"][0]["before"] == "made up"
    import pytest
    from civex.domain.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        ctx.record_svc.get(made["id"])


def test_the_host_is_told_each_step_as_it_starts_and_ends(ctx) -> None:
    a, _, _ = _setup(ctx)
    told: list[tuple[str, list[tuple[str, str]]]] = []
    host.try_for_host(
        _project(ctx, Runner()),
        _WF,
        [str(a.id)],
        on_step=lambda rid, steps: told.append(
            (rid, [(s["id"], s["state"]) for s in steps])
        ),
    )
    assert {rid for rid, _ in told} == {str(a.id)}
    states = [steps for _, steps in told]
    assert states[0] == [("save", "waiting"), ("go", "waiting")]
    assert ("save", "running") in states[1]
    assert states[-1] == [("save", "done"), ("go", "done")]
