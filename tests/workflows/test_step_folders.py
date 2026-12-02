"""Reusable step folders: `step.yaml` and a step's `uses: ./folder`
(`workflows.step_folders`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from civex.domain.exceptions import ValidationError, WorkflowValidationError
from civex.services.workflow_service import WorkflowService
from civex.workflows import executor
from civex.workflows.definition import WorkflowDef, parse_workflow
from civex.workflows.step_folders import (
    StepFolderError,
    check_with,
    parse_step_yaml,
    parse_uses,
    resolve_uses,
    step_folders,
)
from civex.workflows.step_runner import LocalStepRunner
from civex.workflows.workflow_context import WorkflowContext

from workflows.may import anything_in

IMAGE = "python:3.12-slim@sha256:" + "b" * 64

STEP = """\
name: Contour statistics
description: Counts things
options:
  threshold: {type: number, label: Threshold, default: 0.5}
  mode: {type: choice, choices: [fast, full], default: fast}
  note: {type: string, label: Note, required: false}
run: |
  echo "params=$CIVEX_PARAMS"
  echo "cwd=$(basename "$PWD")"
"""


def _wf(steps: str) -> WorkflowDef:
    return parse_workflow(f"name: w\nsteps:\n{steps}")


# -- step.yaml


def test_a_step_yaml_is_read() -> None:
    f = parse_step_yaml(STEP)
    assert f.name == "Contour statistics"
    assert list(f.options) == ["threshold", "mode", "note"]
    assert f.options["threshold"].required is False  # it has a default
    assert f.options["note"].required is False
    assert f.options["mode"].choices == ["fast", "full"]


@pytest.mark.parametrize(
    "text,message",
    [
        ("name: x\n", "`run` should be the commands"),
        ("run: ls\nbogus: 1\n", "'bogus' isn't a key of a step"),
        ("run: ls\noptions: {a: {type: color}}\n", "`type` should be one of"),
        ("run: ls\noptions: {a: {type: choice}}\n", "needs `choices`"),
        ("run: ls\noptions: {a: {type: number, default: x}}\n", "should be a number"),
        ("run: ls\noptions: {'a b': {type: string}}\n", "option name 'a b'"),
        ("run: ls\nimage: 'a b'\n", "isn't an image reference"),
        ("run: [", "isn't valid YAML"),
    ],
)
def test_a_bad_step_yaml_says_what_is_wrong(text: str, message: str) -> None:
    with pytest.raises(StepFolderError, match=message):
        parse_step_yaml(text, "c/step.yaml")


def test_with_is_checked_against_the_options() -> None:
    f = parse_step_yaml(STEP)
    assert check_with(f, {}, "s") == {"threshold": 0.5, "mode": "fast"}
    assert check_with(f, {"threshold": 1, "note": "hi"}, "s")["note"] == "hi"
    with pytest.raises(StepFolderError, match="'speed' isn't an option"):
        check_with(f, {"speed": 1}, "s")
    with pytest.raises(StepFolderError, match="should be a number"):
        check_with(f, {"threshold": "high"}, "s")
    with pytest.raises(StepFolderError, match="should be a number"):
        check_with(f, {"threshold": True}, "s")
    with pytest.raises(StepFolderError, match="one of fast, full"):
        check_with(f, {"mode": "slow"}, "s")
    # one record's field is read when the step runs, not typed here
    ok = check_with(f, {"threshold": {"from_field": "t"}}, "s")
    assert ok["threshold"] == {"from_field": "t"}
    req = parse_step_yaml("run: ls\noptions: {n: {type: integer, label: N}}\n")
    with pytest.raises(StepFolderError, match="option 'n' \\(N\\) is required"):
        check_with(req, {}, "s")
    with pytest.raises(StepFolderError, match="whole number"):
        check_with(req, {"n": 1.5}, "s")


def test_the_form_of_a_reference() -> None:
    assert parse_uses("./contour") == ("local", "contour")
    assert parse_uses("./a/b/") == ("local", "a/b")
    assert parse_uses("acme/tools/contour@v1") == ("remote", "acme/tools/contour@v1")
    for bad in ("contour", "./", "./../x", "./a//b", "acme/tools"):
        with pytest.raises(StepFolderError):
            parse_uses(bad)


# -- the step


def test_a_uses_step_parses_and_refuses_run() -> None:
    wf = _wf(
        "  - id: s\n    uses: ./c\n    with: {threshold: 0.7}\n    timeout: 9\n    env: {A: '1'}\n"
    )
    run = wf.steps[0].run
    assert run is not None and run.uses == "./c" and run.with_ == {"threshold": 0.7}
    assert run.env == {"A": "1"} and wf.steps[0].timeout == 9
    with pytest.raises(ValueError, match="both `uses:` and `run:`"):
        _wf("  - id: s\n    uses: ./c\n    run: ls\n")
    with pytest.raises(ValueError, match="both `uses:` and `run:`"):
        _wf("  - id: s\n    uses: ./c\n    run: {command: ls}\n")
    with pytest.raises(ValueError, match="no `params` or `working-directory`"):
        _wf("  - id: s\n    uses: ./c\n    working-directory: x\n")
    with pytest.raises(ValueError, match="`with:` goes with `uses:`"):
        _wf("  - id: s\n    run: ls\n    with: {a: 1}\n")


def test_resolving_makes_a_run_step() -> None:
    wf = _wf(
        "  - id: s\n    uses: ./c\n    with: {threshold: 0.7}\n    continue-on-error: true\n"
    )
    res = resolve_uses(wf, {"c/step.yaml": STEP + f"image: {IMAGE}\nfiles: [f]\n"})
    assert not res.errors
    r = res.wf.steps[0].run
    assert r is not None and r.uses is None
    assert r.command and "CIVEX_PARAMS" in r.command
    assert r.working_directory == "c"
    assert r.params == {"threshold": 0.7, "mode": "fast"}
    assert r.image == IMAGE and r.files == ["f"] and r.continue_on_error


def test_a_cache_goes_with_uses_steps_and_setup_needs_an_image() -> None:
    parse_workflow(
        "name: w\ncache: {paths: [.cache]}\nsteps:\n  - {id: s, uses: ./c}\n"
    )
    wf = _wf("  - id: s\n    uses: ./c\n    setup: [pip install x]\n")
    res = resolve_uses(wf, {"c/step.yaml": "run: ls\n"})
    assert "`setup` goes with `image`" in res.errors[0][1]
    ok = resolve_uses(wf, {"c/step.yaml": f"run: ls\nimage: {IMAGE}\n"})
    assert not ok.errors


def test_the_steps_own_image_wins_over_the_folders() -> None:
    other = "python:3.11-slim@sha256:" + "c" * 64
    wf = _wf(f"  - id: s\n    uses: ./c\n    image: {other}\n")
    res = resolve_uses(wf, {"c/step.yaml": "run: ls\nimage: " + IMAGE + "\n"})
    assert res.wf.steps[0].run.image == other  # type: ignore[union-attr]


def test_a_missing_folder_and_bad_with_are_errors_with_the_step() -> None:
    wf = _wf(
        "  - id: s\n    uses: ./nope\n  - id: t\n    uses: ./c\n    with: {x: 1}\n"
    )
    res = resolve_uses(wf, {"c/step.yaml": STEP})
    assert [i for i, _ in res.errors] == ["s", "t"]
    assert "no step.yaml in the workflow's 'nope' folder" in res.errors[0][1]
    assert "'x' isn't an option" in res.errors[1][1]


def test_another_project_is_refused_unless_a_source_is_given() -> None:
    wf = _wf("  - id: s\n    uses: acme/tools/c@v1\n")
    res = resolve_uses(wf, {})
    assert "aren't supported yet" in res.errors[0][1]
    # even when the files aren't known (the form is checked, and so is this)
    assert resolve_uses(wf, None).errors

    class Source:
        def step_folder(self, reference: str) -> dict[str, str] | None:
            assert reference == "acme/tools/c@v1"
            return {"step.yaml": "run: python go.py\n", "go.py": "print(1)\n"}

    res = resolve_uses(wf, {}, Source())
    assert not res.errors
    run = res.wf.steps[0].run
    assert run is not None and run.working_directory in {
        p.rsplit("/", 1)[0] for p in res.extra_files
    }
    assert any(p.endswith("/go.py") for p in res.extra_files)

    class Nothing:
        def step_folder(self, reference: str) -> None:
            return None

    assert "no step folder" in resolve_uses(wf, {}, Nothing()).errors[0][1]


def test_the_builder_lists_step_folders_with_their_options() -> None:
    found = step_folders(
        {"c/step.yaml": STEP, "d/step.yaml": "name: x\n", "c/x.py": ""}
    )
    assert [f["path"] for f in found] == ["c", "d"]
    assert found[0]["options"][0]["name"] == "threshold"
    assert "error" in found[1]


# -- saving


def _svc(tmp_path: Path, **kw: Any) -> WorkflowService:
    return WorkflowService(tmp_path, lambda _s: 0, **kw)


def test_saving_refuses_a_uses_step_that_cannot_run(tmp_path: Path) -> None:
    folder = tmp_path / "steps" / "w" / "c"
    folder.mkdir(parents=True)
    text = "name: w\nsteps:\n  - id: s\n    uses: ./c\n    with: {threshold: high}\n"
    svc = _svc(tmp_path)
    with pytest.raises(WorkflowValidationError, match="no step.yaml"):
        svc.validate("w", text)
    (folder / "step.yaml").write_text(STEP)
    with pytest.raises(WorkflowValidationError, match="should be a number"):
        svc.validate("w", text)
    svc.validate("w", text.replace("high", "0.9"))
    # without the stem only the form is checked
    svc.check(text)
    with pytest.raises(WorkflowValidationError, match="should be"):
        svc.check("name: w\nsteps:\n  - {id: s, uses: nope}\n")


def test_the_folders_image_satisfies_a_host_that_needs_one(tmp_path: Path) -> None:
    folder = tmp_path / "steps" / "w" / "c"
    folder.mkdir(parents=True)
    text = "name: w\nsteps:\n  - id: s\n    uses: ./c\n"
    svc = _svc(tmp_path, require_step_image=True)
    (folder / "step.yaml").write_text("run: ls\n")
    with pytest.raises(WorkflowValidationError, match="names no image"):
        svc.validate("w", text)
    (folder / "step.yaml").write_text(f"run: ls\nimage: {IMAGE}\n")
    svc.validate("w", text)


# -- running


@pytest.fixture
def run_wf(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    ds = make_collection("study")
    rec = ctx.record_svc.add("study", "doc", {"title": "t"})
    ctx.commit()
    base = ctx.config.civex_dir / "steps" / "w"

    def go(steps: list[dict[str, Any]], files: dict[str, str], scripts=None):
        for rel, text in files.items():
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            (base / rel).write_text(text)
        wf = WorkflowDef.model_validate(
            {"name": "w", "steps": steps, "may_change": anything_in("study")}
        )
        wf_ctx = WorkflowContext(
            record=rec,
            dataset=ds,
            _app_ctx=ctx,
            step_runner=LocalStepRunner(),
            workflow_name="w",
            script_overrides=scripts or {},
        )
        return executor.run(wf, wf_ctx, {})

    return go


def test_a_uses_step_runs_in_its_folder_with_params_and_shares_the_job(run_wf) -> None:
    out = run_wf(
        [
            {"id": "a", "run": {"command": "echo hi > made.txt"}},
            {"id": "b", "uses": "./c", "with": {"threshold": 0.7}, "env": {"E": "1"}},
            {"id": "d", "run": {"command": "cat made.txt"}},
        ],
        {"c/step.yaml": STEP},
    )
    assert [o["status"] for o in out] == ["success"] * 3
    log = out[1]["outputs"]["log"]
    assert log[0] == 'params={"threshold": 0.7, "mode": "fast"}'
    assert log[1] == "cwd=c"
    assert out[2]["outputs"]["log"] == ["hi"]  # the same workspace


def test_a_trial_uses_an_unsaved_step_yaml(run_wf) -> None:
    out = run_wf(
        [{"id": "b", "uses": "./new"}],
        {},
        scripts={"steps/w/new/step.yaml": "run: echo unsaved\n"},
    )
    assert out[0]["outputs"]["log"] == ["unsaved"]


def test_a_step_folder_that_went_stale_fails_the_run_readably(run_wf) -> None:
    with pytest.raises(
        ValidationError, match="'threshold' isn't an option|no step.yaml"
    ):
        run_wf([{"id": "b", "uses": "./gone"}], {})
