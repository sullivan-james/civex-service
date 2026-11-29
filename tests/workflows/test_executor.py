"""workflows/executor.py's timeout resolution (CIVEX-137): a step's own
`timeout:` overrides the workflow-run's default_timeout_seconds, which
itself defaults to 60.0 when the caller doesn't pass one.

Also covers conditional step execution (CIVEX-129): a step whose `if:`
evaluates falsy is never dispatched, and produces a SKIPPED marker for any
downstream step referencing its outputs.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from civex.workflows.workflow_context import PluginTier, StepResult
from civex.plugins.registry import PluginRegistration
from civex.workflows import executor
from civex.workflows.conditions import SKIPPED
from civex.workflows.definition import StepDef, WorkflowDef


class _EmptyConfig(BaseModel):
    pass


class _FakeCtx:
    def __init__(self) -> None:
        self.committed = False
        self.record = type("R", (), {"id": "rec-1"})()

    def commit(self) -> None:
        self.committed = True


def _recording_registration(seen_timeouts: list[float]) -> PluginRegistration:
    def invoke(inputs, config, ctx, timeout) -> StepResult:
        seen_timeouts.append(timeout)
        return StepResult(outputs={"ok": True})

    return PluginRegistration(
        id="civex.test_plugin",
        name="Test",
        category="general",
        tier=PluginTier.SUBPROCESS,
        capabilities=[],
        description="",
        inputs=None,
        outputs=None,
        config_model=_EmptyConfig,
        module_name="test",
        invoke=invoke,
    )


def test_step_uses_default_timeout_seconds_when_not_overridden() -> None:
    seen: list[float] = []
    wf = WorkflowDef(
        name="wf",
        steps=[StepDef(id="s1", plugin="civex.test_plugin")],
    )
    executor.run(
        wf,
        _FakeCtx(),
        {"civex.test_plugin": _recording_registration(seen)},
        default_timeout_seconds=45.0,
    )
    assert seen == [45.0]


def test_step_timeout_overrides_default() -> None:
    seen: list[float] = []
    wf = WorkflowDef(
        name="wf",
        steps=[StepDef(id="s1", plugin="civex.test_plugin", timeout=5)],
    )
    executor.run(
        wf,
        _FakeCtx(),
        {"civex.test_plugin": _recording_registration(seen)},
        default_timeout_seconds=45.0,
    )
    assert seen == [5]


def test_default_timeout_seconds_falls_back_to_sixty() -> None:
    seen: list[float] = []
    wf = WorkflowDef(name="wf", steps=[StepDef(id="s1", plugin="civex.test_plugin")])
    executor.run(wf, _FakeCtx(), {"civex.test_plugin": _recording_registration(seen)})
    assert seen == [60.0]


def test_step_with_falsy_if_is_not_invoked() -> None:
    seen: list[float] = []
    wf = WorkflowDef(
        name="wf",
        steps=[StepDef(id="s1", plugin="civex.test_plugin", **{"if": "1 == 2"})],
    )
    executor.run(wf, _FakeCtx(), {"civex.test_plugin": _recording_registration(seen)})
    assert seen == []


def test_step_with_truthy_if_is_invoked() -> None:
    seen: list[float] = []
    wf = WorkflowDef(
        name="wf",
        steps=[StepDef(id="s1", plugin="civex.test_plugin", **{"if": "1 == 1"})],
    )
    executor.run(wf, _FakeCtx(), {"civex.test_plugin": _recording_registration(seen)})
    assert seen == [60.0]


def test_downstream_step_sees_skipped_marker_for_a_skipped_step() -> None:
    seen: list[float] = []
    captured: dict = {}

    def invoke_capturing(inputs, config, ctx, timeout) -> StepResult:
        captured.update(inputs)
        return StepResult(outputs={})

    registrations = {
        "civex.test_plugin": _recording_registration(seen),
        "civex.test_capture": PluginRegistration(
            id="civex.test_capture",
            name="Capture",
            category="general",
            tier=PluginTier.SUBPROCESS,
            capabilities=[],
            description="",
            inputs=None,
            outputs=None,
            config_model=_EmptyConfig,
            module_name="test",
            invoke=invoke_capturing,
        ),
    }
    wf = WorkflowDef(
        name="wf",
        steps=[
            StepDef(id="s1", plugin="civex.test_plugin", **{"if": "1 == 2"}),
            StepDef(
                id="s2",
                plugin="civex.test_capture",
                inputs={"value": "s1.ok"},
            ),
        ],
    )
    executor.run(wf, _FakeCtx(), registrations)
    assert seen == []
    assert captured == {"value": SKIPPED}


def test_step_if_referencing_unrun_step_raises() -> None:
    wf = WorkflowDef(
        name="wf",
        steps=[StepDef(id="s1", plugin="civex.test_plugin", **{"if": "nope.value"})],
    )
    with pytest.raises(ValueError, match="unknown step 'nope'"):
        executor.run(wf, _FakeCtx(), {"civex.test_plugin": _recording_registration([])})


# -- stopping a run (the kill switch) ---------------------------------------------


def test_a_run_told_to_stop_ends_before_its_next_step() -> None:
    from civex.domain.exceptions import JobCancelled

    seen: list[float] = []
    wf = WorkflowDef(
        name="wf",
        steps=[
            StepDef(id="s1", plugin="civex.test_plugin"),
            StepDef(id="s2", plugin="civex.test_plugin", inputs={"x": "s1.ok"}),
            StepDef(id="s3", plugin="civex.test_plugin", inputs={"x": "s2.ok"}),
        ],
    )
    asked: list[int] = []

    def stop_after_the_first_step() -> bool:
        asked.append(len(seen))
        return len(seen) >= 1

    with pytest.raises(JobCancelled, match="before step 's2'") as stopped:
        executor.run(
            wf,
            _FakeCtx(),
            {"civex.test_plugin": _recording_registration(seen)},
            should_stop=stop_after_the_first_step,
        )

    assert len(seen) == 1  # only the first step ran
    # What had been done is kept for the run's record, as for a failure.
    steps = stopped.value.step_executions  # type: ignore[attr-defined]
    assert [s["step_id"] for s in steps] == ["s1"]
    assert asked == [0, 1]  # asked before every step that was reached


def test_a_run_that_is_not_told_to_stop_runs_to_the_end() -> None:
    seen: list[float] = []
    wf = WorkflowDef(
        name="wf",
        steps=[
            StepDef(id="s1", plugin="civex.test_plugin"),
            StepDef(id="s2", plugin="civex.test_plugin", inputs={"x": "s1.ok"}),
        ],
    )
    executor.run(
        wf,
        _FakeCtx(),
        {"civex.test_plugin": _recording_registration(seen)},
        should_stop=lambda: False,
    )
    assert len(seen) == 2


def test_a_steps_refused_writes_are_added_to_its_outputs() -> None:
    """A step that skips a row a uniqueness policy refused still says which
    record the row collided with (see WorkflowContext.take_duplicates)."""

    class Ctx(_FakeCtx):
        def __init__(self) -> None:
            super().__init__()
            self.pending = [{"message": "m", "existing_record_id": "abc"}]

        def take_duplicates(self):
            taken, self.pending = self.pending, []
            return taken

    wf = WorkflowDef(name="wf", steps=[StepDef(id="s1", plugin="civex.test_plugin")])
    ctx = Ctx()
    executions = executor.run(
        wf, ctx, {"civex.test_plugin": _recording_registration([])}
    )
    assert executions[0]["outputs"]["duplicates"][0]["existing_record_id"] == "abc"


# -- how far a run has got (civex.workflows.progress) ------------------------


def test_a_run_says_which_step_it_is_on_and_forgets_it_when_done() -> None:
    from civex.workflows.progress import RUNS

    ctx = _FakeCtx()
    ctx.job_id = "job-1"  # type: ignore[attr-defined]
    seen: list = []

    def invoke(inputs, config, c, timeout) -> StepResult:
        RUNS.report("job-1", 2, 5, "halfway")
        seen.extend(RUNS.of(["job-1"]))
        return StepResult(outputs={})

    registration = _recording_registration([])
    registration.invoke = invoke
    wf = WorkflowDef(name="wf", steps=[StepDef(id="s1", plugin="civex.test_plugin")])
    executor.run(wf, ctx, {"civex.test_plugin": registration})

    assert [(p.workflow, p.step, p.done, p.total, p.message) for p in seen] == [
        ("wf", "s1", 2, 5, "halfway")
    ]
    assert RUNS.of(["job-1"]) == []


def test_a_failed_run_is_forgotten_too() -> None:
    from civex.workflows.progress import RUNS

    ctx = _FakeCtx()
    ctx.job_id = "job-2"  # type: ignore[attr-defined]

    def invoke(inputs, config, c, timeout) -> StepResult:
        raise RuntimeError("boom")

    registration = _recording_registration([])
    registration.invoke = invoke
    wf = WorkflowDef(name="wf", steps=[StepDef(id="s1", plugin="civex.test_plugin")])
    with pytest.raises(RuntimeError):
        executor.run(wf, ctx, {"civex.test_plugin": registration})
    assert RUNS.of(["job-2"]) == []


def test_run_time_budget_caps_each_step_and_stops_the_run() -> None:
    from civex.domain.exceptions import PluginTimeoutError

    seen: list[float] = []
    wf = WorkflowDef(
        name="wf",
        needs={"resources": {"timeout": 5}},
        steps=[StepDef(id="s1", plugin="civex.test_plugin", timeout=100)],
    )
    plugins = {"civex.test_plugin": _recording_registration(seen)}
    executor.run(wf, _FakeCtx(), plugins)  # type: ignore[arg-type]
    assert 0 < seen[0] <= 5

    # Nothing left of the budget before the step: it never starts.
    wf.needs.resources.timeout = 1
    ctx = _FakeCtx()
    import time

    real = time.perf_counter
    ticks = iter([0.0] + [10.0] * 20)
    executor.time.perf_counter = lambda: next(ticks)  # type: ignore[attr-defined]
    try:
        with pytest.raises(PluginTimeoutError):
            executor.run(wf, ctx, plugins)  # type: ignore[arg-type]
    finally:
        executor.time.perf_counter = real  # type: ignore[attr-defined]
