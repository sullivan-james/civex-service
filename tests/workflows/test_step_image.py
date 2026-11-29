"""A script step may name an `image`: the environment the script runs in."""

from __future__ import annotations

import json
import stat
import sys
import textwrap
from pathlib import Path

import pytest

from civex.domain.exceptions import WorkflowValidationError
from civex.services.workflow_service import WorkflowService
from civex.workflows.authoring import TEMPLATES
from civex.workflows.definition import StepRun, parse_workflow
from civex.workflows.step_runner import LocalStepRunner

IMAGE = "python:3.12-slim@sha256:" + "a" * 64
SCRIPT_WF = """name: w
steps:
  - id: tidy
    run: {script: steps/tidy.py%s}
"""


def test_script_with_an_image_is_accepted() -> None:
    spec = StepRun(script="steps/x.py", image=IMAGE)
    assert spec.script == "steps/x.py" and spec.image == IMAGE
    assert StepRun(script="steps/x.py", image=IMAGE, setup=["pip install x"]).setup


def test_a_run_step_needs_a_script_or_an_image() -> None:
    with pytest.raises(ValueError, match="a `script`, an `image`, or both"):
        StepRun()
    with pytest.raises(ValueError, match="no `script`"):
        StepRun(script="steps/x.py", image=IMAGE, cmd=["x"])
    with pytest.raises(ValueError, match="isn't an image reference"):
        StepRun(script="steps/x.py", image="bad image")


def test_a_host_can_require_an_image_on_script_steps(tmp_path: Path) -> None:
    def svc(required: bool) -> WorkflowService:
        return WorkflowService(
            tmp_path, lambda: {}, lambda _s: 0, require_step_image=required
        )

    svc(False).check(SCRIPT_WF % "")  # a device: no image needed
    svc(True).check(SCRIPT_WF % f", image: {IMAGE}")
    with pytest.raises(WorkflowValidationError, match="names no image") as e:
        svc(True).check(SCRIPT_WF % "")
    assert e.value.errors[0]["step"] == "tidy"
    assert "digest" in e.value.errors[0]["message"]


def test_every_template_script_step_names_an_image() -> None:
    seen = 0
    for t in TEMPLATES:
        for step in parse_workflow(
            t.workflow.replace("SCHEMA", "s").replace("FIELD", "f")
        ).steps:
            if step.run and step.run.script:
                seen += 1
                assert step.run.image and "@sha256:" in step.run.image
    assert seen >= 5


def _fake_docker(tmp_path: Path) -> tuple[Path, Path]:
    log = tmp_path / "argv.json"
    fake = tmp_path / "docker"
    fake.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import json, sys
            sys.stdin.read()
            json.dump(sys.argv, open({str(log)!r}, "w"))
            print(json.dumps({{"set": {{}}, "create": [], "files": [], "log": []}}))
            """
        )
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return fake, log


def _request() -> dict:
    return {"records": [], "params": {}, "inputs": {}, "context": {"network": "none"}}


def test_a_device_with_docker_runs_the_script_in_its_image(tmp_path: Path) -> None:
    civex_dir = tmp_path / "_civex"
    (civex_dir / "steps").mkdir(parents=True)
    (civex_dir / "steps" / "tidy.py").write_text("print('hi')\n")
    fake, log = _fake_docker(tmp_path)
    work = tmp_path / "work"
    (work / "in").mkdir(parents=True)
    (work / "out").mkdir()
    runner = LocalStepRunner(civex_dir, docker_bin=str(fake))
    spec = StepRun(script="steps/tidy.py", image=IMAGE)
    runner.run(spec, _request(), work, 30)
    argv = json.loads(log.read_text())
    i = argv.index(IMAGE)
    assert argv[i + 1 :] == ["python", "/work/script/tidy.py"]
    assert any(a.endswith(":/work/script:ro") for a in argv)


def test_without_docker_the_script_runs_as_before(tmp_path: Path, monkeypatch) -> None:
    civex_dir = tmp_path / "_civex"
    (civex_dir / "steps").mkdir(parents=True)
    script = civex_dir / "steps" / "tidy.py"
    script.write_text(
        "import sys, json\nsys.stdin.read()\n"
        "print(json.dumps({'set': {}, 'create': [], 'files': [], 'log': ['uv-path']}))\n"
    )
    from civex.plugins import container_runtime as cr

    def no_docker() -> str:
        raise RuntimeError("no docker")

    monkeypatch.setattr(cr, "find_docker_binary", no_docker)
    runner = LocalStepRunner(civex_dir, script_argv=lambda p: [sys.executable, str(p)])
    work = tmp_path / "work"
    (work / "in").mkdir(parents=True)
    (work / "out").mkdir()
    out = runner.run(StepRun(script="steps/tidy.py", image=IMAGE), _request(), work, 30)
    assert out["log"] == ["uv-path"]
