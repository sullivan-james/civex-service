"""Jobs: `run:` steps that share one sandbox (`workflows.jobs`), the workflow's
`image` and `cache`, and `continue-on-error`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from civex.domain.exceptions import PluginExecutionError, WorkflowValidationError
from civex.workflows.workflow_context import WorkflowContext
from civex.services.workflow_service import WorkflowService
from civex.workflows import executor
from civex.workflows.definition import (
    WorkflowDef,
    effective_run,
    parse_workflow,
)
from civex.workflows.host import list_definitions
from civex.workflows.jobs import cache_key, segments
from civex.workflows.step_runner import LocalStepRunner

IMAGE = "python:3.12-slim@sha256:" + "b" * 64
OTHER = "python:3.11-slim@sha256:" + "c" * 64


def _wf(extra: str = "", steps: str = "") -> WorkflowDef:
    return parse_workflow(f"name: w\n{extra}steps:\n{steps}")


def _order(wf: WorkflowDef) -> list[list[str]]:
    deps = executor._build_dependency_graph(wf.steps)
    return [
        [s.id for s in seg]
        for seg in segments(wf, executor.topological_sort(wf.steps), deps)
    ]


# -- the definition


def test_the_workflow_names_an_image_and_a_cache() -> None:
    wf = _wf(
        f"image: {IMAGE}\ncache: {{paths: [.cache/pip, node_modules], key: [requirements.txt]}}\n",
        "  - {id: a, run: ls}\n",
    )
    assert wf.image == IMAGE
    assert wf.cache is not None
    assert wf.cache.paths == [".cache/pip", "node_modules"]
    assert wf.cache.key == ["requirements.txt"]


@pytest.mark.parametrize(
    "extra,message",
    [
        ("image: 'a b'\n", "isn't an image reference"),
        ("cache: {paths: [/root/.cache]}\n", "inside the workspace"),
        ("cache: {paths: ['../x']}\n", "inside the workspace"),
        ("cache: {paths: []}\n", "names 1 to"),
        ("cache: {paths: [x], key: ['../k']}\n", "workflow's own folder"),
    ],
)
def test_a_bad_image_or_cache_is_refused(extra: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _wf(extra, "  - {id: a, run: ls}\n")


def test_a_cache_needs_commands() -> None:
    with pytest.raises(ValueError, match="`cache` goes with"):
        _wf(
            "cache: {paths: [x]}\n",
            "  - {id: a, run: {script: x.py, image: py}}\n",
        )


def test_continue_on_error_is_for_commands() -> None:
    wf = _wf("", "  - {id: a, run: ls, continue-on-error: true}\n")
    assert wf.steps[0].run is not None and wf.steps[0].run.continue_on_error
    with pytest.raises(ValueError, match="continue-on-error"):
        _wf("", "  - {id: a, run: {script: x.py, continue-on-error: true}}\n")


def test_the_workflow_image_is_the_steps_unless_it_names_its_own() -> None:
    wf = _wf(
        f"image: {IMAGE}\nenv: {{A: '1'}}\n",
        f"  - {{id: a, run: ls}}\n  - {{id: b, run: ls, image: {OTHER}, env: {{A: '2'}}}}\n",
    )
    a, b = (effective_run(wf, s.run) for s in wf.steps)  # type: ignore[arg-type]
    assert (a.image, a.env) == (IMAGE, {"A": "1"})
    assert (b.image, b.env) == (OTHER, {"A": "2"})


def test_the_host_summary_shows_the_resolved_image_and_the_cache() -> None:
    text = f"name: w\nimage: {IMAGE}\ncache: {{paths: [x]}}\nsteps:\n  - {{id: a, run: ls}}\n"
    defs, problems = list_definitions({"w": text})
    assert not problems
    d = defs[0]
    assert d.steps[0]["image"] == IMAGE and d.image == IMAGE
    assert d.cache == {"paths": ["x"], "key": []}


def test_a_workflow_image_satisfies_a_host_requiring_one(tmp_path: Path) -> None:
    svc = WorkflowService(tmp_path, lambda: {}, lambda _s: 0, require_step_image=True)
    text = "name: w\nsteps:\n  - {id: a, run: ls}\n"
    with pytest.raises(WorkflowValidationError, match="names no image"):
        svc.check(text)
    svc.check(f"name: w\nimage: {IMAGE}\nsteps:\n  - {{id: a, run: ls}}\n")


# -- which steps share a sandbox


def test_consecutive_commands_share_one_sandbox() -> None:
    wf = _wf("", "  - {id: a, run: ls}\n  - {id: b, run: ls}\n  - {id: c, run: ls}\n")
    assert _order(wf) == [["a", "b", "c"]]


def test_a_plugin_step_a_script_and_a_different_image_split_the_job() -> None:
    wf = _wf(
        f"image: {IMAGE}\n",
        "  - {id: a, run: ls}\n"
        "  - {id: b, run: ls}\n"
        "  - {id: p, plugin: civex.set_fields}\n"
        "  - {id: c, run: ls}\n"
        f"  - {{id: d, run: ls, image: {OTHER}}}\n"
        "  - {id: s, run: {script: x.py}}\n"
        "  - {id: e, run: ls}\n",
    )
    assert _order(wf) == [["a", "b"], ["c"], ["d"], ["e"]]


def test_a_step_reading_an_earlier_one_starts_a_new_segment() -> None:
    wf = _wf(
        "",
        "  - {id: a, run: ls}\n"
        "  - {id: b, run: ls, if: a.records_set == 0}\n"
        "  - {id: c, run: ls}\n",
    )
    # (the executor runs `c` before `b`, which waits for `a`'s outcome)
    assert _order(wf) == [["a", "c"], ["b"]]


def test_group_by_steps_are_not_shared() -> None:
    wf = _wf(
        "",
        "  - {id: a, run: ls}\n"
        "  - {id: g, run: {command: ls, context: {k: s.f}, group_by: context.k}}\n",
    )
    assert _order(wf) == [["a"]]


# -- the cache key


def _ws(**files: str) -> dict[str, Any]:
    return {"files": [{"path": p, "sha256": h} for p, h in files.items()]}


def test_the_cache_key_follows_its_files_and_image() -> None:
    wf = _wf("cache: {paths: [x], key: [req.txt]}\n", "  - {id: a, run: ls}\n")
    c = wf.cache
    assert c is not None
    one = cache_key(c, IMAGE, _ws(**{"req.txt": "1"}))
    assert one == cache_key(c, IMAGE, _ws(**{"req.txt": "1", "other": "9"}))
    assert one != cache_key(c, IMAGE, _ws(**{"req.txt": "2"}))
    assert one != cache_key(c, OTHER, _ws(**{"req.txt": "1"}))
    assert cache_key(c, IMAGE, None) == cache_key(
        c, IMAGE, _ws()
    )  # a missing file is empty


# -- running a job


@pytest.fixture
def run_wf(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    ds = make_collection("study")
    rec = ctx.record_svc.add("study", "doc", {"title": "t"})
    ctx.commit()

    def go(definition: dict[str, Any], runner: Any = None) -> list[dict[str, Any]]:
        (ctx.config.civex_dir / "steps" / "w").mkdir(parents=True, exist_ok=True)
        wf = WorkflowDef.model_validate({"name": "w", **definition})
        wf_ctx = WorkflowContext(
            record=rec,
            dataset=ds,
            _app_ctx=ctx,
            step_runner=runner or LocalStepRunner(),
            workflow_name="w",
        )
        return executor.run(wf, wf_ctx, {})

    return go


def test_a_later_step_sees_the_files_and_env_of_the_job(run_wf) -> None:
    out = run_wf(
        {
            "env": {"WHO": "job"},
            "steps": [
                {
                    "id": "a",
                    "run": {
                        "command": 'echo "$WHO" > made.txt\nmkdir -p d && echo deep > d/x'
                    },
                },
                {
                    "id": "b",
                    "run": {
                        "command": 'cat made.txt; cat d/x; echo "env=$WHO $EXTRA"',
                        "env": {"EXTRA": "step"},
                    },
                },
            ],
        }
    )
    assert [o["status"] for o in out] == ["success", "success"]
    assert out[1]["outputs"]["log"] == ["job", "deep", "env=job step"]


def test_the_first_failing_step_stops_the_job(run_wf) -> None:
    with pytest.raises(PluginExecutionError, match="step 'b'") as raised:
        run_wf(
            {
                "steps": [
                    {"id": "a", "run": {"command": "echo ok"}},
                    {"id": "b", "run": {"command": "exit 3"}},
                    {"id": "c", "run": {"command": "echo never > c.txt"}},
                ]
            }
        )
    done = raised.value.step_executions
    assert [(e["step_id"], e["status"]) for e in done] == [
        ("a", "success"),
        ("b", "failed"),
    ]
    assert raised.value.envelope.step == "b"


def test_continue_on_error_goes_on(run_wf) -> None:
    out = run_wf(
        {
            "steps": [
                {
                    "id": "a",
                    "run": {
                        "command": "touch a.txt; exit 1",
                        "continue-on-error": True,
                    },
                },
                {"id": "b", "run": {"command": "ls a.txt"}},
            ]
        }
    )
    assert [(o["step_id"], o["status"]) for o in out] == [
        ("a", "failed"),
        ("b", "success"),
    ]
    assert out[0]["outputs"]["ok"] is False and out[1]["outputs"]["log"] == ["a.txt"]


class _PerStep:
    """A runner that has no `run_job`: the steps run one by one, as before."""

    def __init__(self) -> None:
        self.inner = LocalStepRunner()
        self.calls = 0

    def run(self, spec, request, work, timeout):
        self.calls += 1
        return self.inner.run(spec, request, work, timeout)


def test_a_runner_without_jobs_runs_steps_one_by_one_and_honours_continue_on_error(
    run_wf,
) -> None:
    runner = _PerStep()
    out = run_wf(
        {
            "steps": [
                {"id": "a", "run": {"command": "exit 2", "continue-on-error": True}},
                {"id": "b", "run": {"command": "echo hi"}},
            ]
        },
        runner,
    )
    assert runner.calls == 2
    assert [(o["step_id"], o["status"]) for o in out] == [
        ("a", "failed"),
        ("b", "success"),
    ]


def test_a_step_whose_condition_is_false_is_skipped(run_wf) -> None:
    out = run_wf(
        {
            "steps": [
                {"id": "a", "run": {"command": "echo a"}},
                {"id": "b", "run": {"command": "echo b"}, "if": "a.records_set == 5"},
            ]
        }
    )
    assert [(o["step_id"], o["status"]) for o in out] == [
        ("a", "success"),
        ("b", "skipped"),
    ]
