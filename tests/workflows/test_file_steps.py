"""A step whose code is a file of the workflow's folder (`file: clean.py`): run
by what its extension says, in that language's image unless the step or the
workflow names one."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from civex.domain.exceptions import ValidationError
from civex.services.workflow_service import WorkflowService
from civex.workflows.definition import (
    StepRun,
    effective_run,
    parse_workflow,
    write_step_image,
)
from civex.workflows.languages import LANGUAGES, PYTHON_IMAGE, R_IMAGE
from civex.workflows.step_runner import LocalStepRunner
from civex.workflows.workspace import manifest

WF = "name: w\nsteps:\n  - id: clean\n    file: clean.py\n"


def test_the_file_says_what_runs_it_and_where() -> None:
    wf = parse_workflow(WF)
    run = wf.steps[0].run
    assert run is not None
    assert (run.file, run.command, run.image) == ("clean.py", "python clean.py", None)
    assert effective_run(wf, run).image == PYTHON_IMAGE


@pytest.mark.parametrize(
    ("name", "command"),
    [
        ("fit.R", "Rscript fit.R"),
        ("fit.r", "Rscript fit.r"),
        ("tools/go.js", "node tools/go.js"),
        ("model.jl", "julia model.jl"),
        ("all.sh", "sh all.sh"),
    ],
)
def test_each_extension_has_its_runner(name: str, command: str) -> None:
    run = parse_workflow(WF.replace("clean.py", name)).steps[0].run
    assert run is not None and run.command == command


def test_the_step_image_then_the_workflow_image_win_over_the_files() -> None:
    own = parse_workflow(WF + "    image: mine:1\n")
    assert effective_run(own, own.steps[0].run).image == "mine:1"  # type: ignore[arg-type]
    wf = parse_workflow("image: wf:1\n" + WF)
    assert effective_run(wf, wf.steps[0].run).image == "wf:1"  # type: ignore[arg-type]
    sh = parse_workflow(WF.replace("clean.py", "all.sh"))
    assert effective_run(sh, sh.steps[0].run).image is None  # type: ignore[arg-type]


def test_setup_goes_with_a_file_that_has_an_image() -> None:
    run = parse_workflow(WF + "    setup: pip install numpy\n").steps[0].run
    assert run is not None and run.setup == ["pip install numpy"]
    with pytest.raises(ValueError, match="`setup` goes with `image`"):
        parse_workflow(WF.replace("clean.py", "all.sh") + "    setup: apt-get x\n")


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("Main.java", "run Java from a .sh file"),
        ("notes.txt", "can't tell how to run"),
        ("../up.py", "a file in the workflow's folder"),
        ("/abs.py", "a file in the workflow's folder"),
        ("a b.py", "a file in the workflow's folder"),
        ("x.py;rm", "a file in the workflow's folder"),
        ("$(id).py", "a file in the workflow's folder"),
    ],
)
def test_a_file_civex_cannot_run_is_refused(name: str, message: str) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        parse_workflow(WF.replace("clean.py", repr(name) if " " in name else name))


@pytest.mark.parametrize(
    "extra",
    ["    run: echo hi\n", "    uses: ./tidy\n", "    working-directory: tools\n"],
)
def test_file_goes_alone(extra: str) -> None:
    with pytest.raises(ValueError):
        parse_workflow(WF + extra)


def test_a_spec_handed_on_loads_again() -> None:
    run = parse_workflow(WF).steps[0].run
    assert run is not None
    again = StepRun.model_validate(run.model_dump())
    assert (again.file, again.command) == ("clean.py", "python clean.py")


def test_a_file_step_runs_its_file(tmp_path: Path) -> None:
    run = parse_workflow(WF.replace("clean.py", "say.sh")).steps[0].run
    assert run is not None
    work = tmp_path / "work"
    (work / "in").mkdir(parents=True)
    (work / "out").mkdir()
    request = {
        "records": [],
        "params": {},
        "inputs": {},
        "context": {"workflow": "w", "step": "clean", "run_id": "r1"},
        "workspace": manifest("w", {"steps/w/say.sh": "echo from the file\n"}),
    }
    out = LocalStepRunner().run(run, request, work, 30)
    assert "from the file" in out["log"]


# -- a host saves the default image it ran with


def _host(tmp_path: Path) -> WorkflowService:
    (tmp_path / "workflows").mkdir()
    return WorkflowService(
        tmp_path,
        active_job_counter=lambda name: 0,
        require_step_image=True,
        image_resolver=lambda image: image + "@sha256:" + "c" * 64,
    )


def test_a_host_writes_the_files_default_image_into_the_saved_version(
    tmp_path: Path,
) -> None:
    svc = _host(tmp_path)
    content = (
        "name: w\nsteps:\n  - id: clean  # tidy\n    file: clean.py\n"
        "  - id: fit\n    file: fit.R\n    image: own:1\n"
    )
    svc.save("w", content)
    saved = (tmp_path / "workflows" / "w.yaml").read_text()
    assert (
        f"  - id: clean  # tidy\n    image: {PYTHON_IMAGE}\n    file: clean.py\n"
        in saved
    )
    assert R_IMAGE not in saved  # its own image, pinned by the resolver
    assert "own:1@sha256:" in saved


def test_a_host_checks_a_file_step_without_an_image_as_pinned(tmp_path: Path) -> None:
    svc = _host(tmp_path)
    svc.check(WF)
    with pytest.raises(ValidationError, match="names no image"):
        svc.check(WF.replace("clean.py", "all.sh"))


def test_a_host_leaves_a_workflow_image_alone(tmp_path: Path) -> None:
    svc = _host(tmp_path)
    content = "name: w\nimage: wf:1@sha256:" + "d" * 64 + "\n" + WF[len("name: w\n") :]
    svc.save("w", content)
    assert PYTHON_IMAGE not in (tmp_path / "workflows" / "w.yaml").read_text()


def test_a_step_in_flow_style_is_told_to_name_its_image() -> None:
    with pytest.raises(ValueError, match="add `image: x:1`"):
        write_step_image("name: w\nsteps: [{id: a, file: a.py}]\n", "a", "x:1")


def test_the_builder_lists_the_same_images() -> None:
    ts = (
        Path(__file__).resolve().parents[2]
        / "frontend/src/utils/workflowEnvironments.ts"
    ).read_text()
    listed = set(re.findall(r"image:\s*'([^']+)'", ts))
    for lang in LANGUAGES.values():
        if lang.image:
            assert lang.image in listed, lang.image
