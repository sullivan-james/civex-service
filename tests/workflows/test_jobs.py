"""Jobs: `run:` steps that share one sandbox (`workflows.jobs`), set up by the
workflow's `setup.hub`; the first failing step stops the job."""

from __future__ import annotations

from typing import Any

import pytest

from civex.domain.exceptions import StepExecutionError
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows import executor
from civex.workflows.definition import WorkflowDef, parse_workflow
from civex.workflows.host import list_definitions
from civex.workflows.jobs import segments
from civex.workflows.step_runner import LocalStepRunner

from workflows.may import anything_in, one_line_runs

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


IMAGE = "python:3.12-slim@sha256:" + "b" * 64


def _wf(extra: str = "", steps: str = "") -> WorkflowDef:
    return parse_workflow(f"name: w\n{extra}steps:\n{steps}")


def _order(wf: WorkflowDef) -> list[list[str]]:
    deps = executor._build_dependency_graph(wf.steps)
    return [
        [s.id for s in seg]
        for seg in segments(wf, executor.topological_sort(wf.steps), deps)
    ]


def test_the_host_summary_carries_the_hub_setup_and_places() -> None:
    text = (
        f"name: w\nsetup:\n  hub:\n    image: {IMAGE}\n    commands: [pip install x]\n"
        "steps:\n  - {id: a, run: ls}\n"
    )
    d = list_definitions({"w": text})[0][0]
    assert d.image == IMAGE
    assert d.setup == {"hub": {"image": IMAGE, "commands": ["pip install x"]}}
    assert d.places == ["hub", "computers"]


# -- which steps share a sandbox


def test_consecutive_commands_share_one_sandbox() -> None:
    wf = _wf("", "  - {id: a, run: ls}\n  - {id: b, run: ls}\n  - {id: c, run: ls}\n")
    assert _order(wf) == [["a", "b", "c"]]


def test_a_built_in_step_splits_the_job() -> None:
    wf = _wf(
        "",
        "  - {id: a, run: ls}\n"
        "  - {id: b, run: ls}\n"
        "  - {id: p, plugin: civex.set_fields}\n"
        "  - {id: c, run: ls}\n",
    )
    assert _order(wf) == [["a", "b"], ["c"]]


def test_a_step_reading_an_earlier_one_starts_a_new_segment() -> None:
    wf = _wf(
        "",
        "  - {id: a, run: ls}\n"
        "  - {id: b, run: ls, if: a.records_set == 0}\n"
        "  - {id: c, run: ls}\n",
    )
    # (the executor runs `c` before `b`, which waits for `a`'s outcome)
    assert _order(wf) == [["a", "c"], ["b"]]


# -- running a job


@pytest.fixture
def run_wf(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    ds = make_collection("study")
    rec = ctx.record_svc.add("study", "doc", {"title": "t"})
    ctx.commit()

    def go(definition: dict[str, Any], runner: Any = None) -> list[dict[str, Any]]:
        (ctx.config.civex_dir / "steps" / "w").mkdir(parents=True, exist_ok=True)
        wf = WorkflowDef.model_validate(
            {
                "name": "w",
                "permissions": {"data": anything_in("study")},
                **definition,
                **(
                    {"steps": one_line_runs(definition["steps"])}
                    if "steps" in definition
                    else {}
                ),
            }
        )
        wf_ctx = WorkflowContext(
            record=rec,
            dataset=ds,
            _app_ctx=ctx,
            step_runner=runner or LocalStepRunner(),
            workflow_name="w",
        )
        return executor.run(wf, wf_ctx, {})

    return go


def test_a_later_step_sees_the_files_of_the_job(run_wf) -> None:
    out = run_wf(
        {
            "steps": [
                {
                    "id": "a",
                    "run": "mkdir -p d && echo deep > d/x && echo job > made.txt",
                },
                {"id": "b", "run": "cat made.txt; cat d/x"},
            ],
        }
    )
    assert [o["status"] for o in out] == ["success"] * 2
    assert out[1]["outputs"]["log"] == ["job", "deep"]


def test_the_first_failing_step_stops_the_job(run_wf) -> None:
    with pytest.raises(StepExecutionError, match="step 'b'") as raised:
        run_wf(
            {
                "steps": [
                    {"id": "a", "run": "echo ok"},
                    {"id": "b", "run": "exit 3"},
                    {"id": "c", "run": "echo never > c.txt"},
                ]
            }
        )
    done = raised.value.step_executions
    assert [(e["step_id"], e["status"]) for e in done] == [
        ("a", "success"),
        ("b", "failed"),
    ]
    assert raised.value.envelope.step == "b"


class _PerStep:
    """A runner that has no `run_job`: the steps run one by one."""

    def __init__(self) -> None:
        self.inner = LocalStepRunner()
        self.calls = 0

    def run(self, spec, request, work, timeout):
        self.calls += 1
        return self.inner.run(spec, request, work, timeout)


def test_a_runner_without_jobs_runs_steps_one_by_one(run_wf) -> None:
    runner = _PerStep()
    out = run_wf(
        {"steps": [{"id": "a", "run": "echo a"}, {"id": "b", "run": "echo hi"}]},
        runner,
    )
    assert runner.calls == 2
    assert [(o["step_id"], o["status"]) for o in out] == [
        ("a", "success"),
        ("b", "success"),
    ]


def test_a_step_whose_condition_is_false_is_skipped(run_wf) -> None:
    out = run_wf(
        {
            "steps": [
                {"id": "a", "run": "echo a"},
                {"id": "b", "run": "echo b", "if": "a.records_set == 5"},
            ]
        }
    )
    assert [(o["step_id"], o["status"]) for o in out] == [
        ("a", "success"),
        ("b", "skipped"),
    ]
