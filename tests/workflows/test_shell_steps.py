"""Steps written as shell commands (`run: |`), the workspace they run in, and the
step SDK that imports with the standard library only."""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from civex.domain.exceptions import (
    PluginContractError,
    PluginExecutionError,
    WorkflowValidationError,
)
from civex.plugins.base import WorkflowContext
from civex.services.workflow_service import WorkflowService
from civex.workflows import executor
from civex.workflows.definition import StepRun, WorkflowDef, parse_workflow
from civex.workflows.step_runner import LocalStepRunner, shell_words
from civex.workflows.step_sdk import sdk_files
from civex.workflows.workspace import manifest, placed_path, write_files

IMAGE = "python:3.12-slim@sha256:" + "b" * 64

WF = """name: w
env: {GREETING: hello, N: 3}
steps:
  - id: build
    image: python:3.12-slim
    run: |
      echo "$GREETING"
      python tools/make.py
    shell: bash
    env: {GREETING: hi}
    working-directory: tools
"""


# -- the YAML form


def test_run_text_with_its_siblings_is_a_shell_step() -> None:
    wf = parse_workflow(WF)
    run = wf.steps[0].run
    assert run is not None
    assert run.command.startswith('echo "$GREETING"')
    assert (run.shell, run.image, run.working_directory) == (
        "bash",
        "python:3.12-slim",
        "tools",
    )
    assert run.env == {"GREETING": "hi"}
    assert wf.env == {"GREETING": "hello", "N": "3"}  # numbers are their text
    assert wf.steps[0].plugin == "civex.step"


def test_the_block_form_names_the_commands_too() -> None:
    wf = parse_workflow(
        "name: w\nsteps:\n  - id: a\n    run: {command: 'ls', image: python:3.12}\n"
    )
    assert wf.steps[0].run.command == "ls"


def test_existing_forms_are_untouched() -> None:
    wf = parse_workflow(
        "name: w\nsteps:\n  - id: a\n    run: {script: steps/x.py, env: {A: b}}\n"
    )
    assert wf.steps[0].run.script == "steps/x.py" and wf.steps[0].run.command is None


@pytest.mark.parametrize(
    "extra,message",
    [
        ("    nope: 1\n", "isn't a key of a `run:` step"),
        ("    working-directory: ../x\n", "inside the workspace"),
        ("    working-directory: /etc\n", "inside the workspace"),
        ("    env: {CIVEX_X: 1}\n", "reserved"),
        ("    env: {'a b': 1}\n", "letters, digits"),
        ("    shell: 'bash; rm -rf /'\n", "a program and a few options"),
        ("    setup: ['pip install x']\n", "`setup` goes with `image`"),
    ],
)
def test_a_bad_shell_step_is_refused(extra: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_workflow("name: w\nsteps:\n  - id: a\n    run: ls\n" + extra)


def test_commands_do_not_mix_with_a_script_or_cmd() -> None:
    with pytest.raises(ValueError, match="neither `script` nor `cmd`"):
        StepRun(command="ls", script="steps/x.py")
    with pytest.raises(ValueError, match="go with `run` commands"):
        StepRun(script="steps/x.py", shell="bash")
    with pytest.raises(ValueError, match="`run` has no commands"):
        StepRun(command="  \n")


def test_a_host_requiring_an_image_requires_it_for_commands(tmp_path: Path) -> None:
    text = "name: w\nsteps:\n  - id: a\n    run: ls\n"
    svc = WorkflowService(tmp_path, lambda: {}, lambda _s: 0, require_step_image=True)
    with pytest.raises(
        WorkflowValidationError, match="runs commands but names no image"
    ):
        svc.check(text)
    svc.check(text + f"    image: {IMAGE}\n")


# -- the workspace


def test_the_manifest_takes_the_workflow_prefix_off() -> None:
    files = {
        "steps/w/tools/make.py": "print(1)\n",
        "steps/w/requirements.txt": "x\n",
        "steps/other/skip.py": "no\n",
    }
    doc = manifest("w", files, "steps/w/tools/make.py")
    assert [f["path"] for f in doc["files"]] == ["requirements.txt", "tools/make.py"]
    assert doc["script"] == "tools/make.py"
    assert placed_path("w", "steps/shared.py") == "steps/shared.py"


def test_workspace_files_are_checked(tmp_path: Path) -> None:
    doc = manifest("w", {"steps/w/a/b.txt": "hi"})
    write_files(doc, tmp_path)
    assert (tmp_path / "a" / "b.txt").read_text() == "hi"
    doc["files"][0]["text"] = "changed"
    with pytest.raises(PluginContractError, match="damaged"):
        write_files(doc, tmp_path / "x")
    bad = {"files": [{"path": "../x", "sha256": "", "text": ""}]}
    with pytest.raises(PluginContractError, match="malformed"):
        write_files(bad, tmp_path)


def test_too_many_workspace_files_are_refused() -> None:
    files = {f"steps/w/f{i}.txt": "x" for i in range(31)}
    with pytest.raises(PluginContractError, match="the most is 30"):
        manifest("w", files)


# -- running


def _request(files: dict[str, str], workflow: str = "w") -> dict:
    return {
        "records": [],
        "params": {},
        "inputs": {},
        "context": {"workflow": workflow, "step": "build", "run_id": "r1"},
        "workspace": manifest(workflow, files),
    }


def _run(spec: StepRun, files: dict[str, str], tmp_path: Path) -> dict:
    work = tmp_path / "work"
    (work / "in").mkdir(parents=True, exist_ok=True)
    (work / "out").mkdir(exist_ok=True)
    return LocalStepRunner().run(spec, _request(files), work, 30)


def test_shell_words() -> None:
    assert shell_words(None) == ["bash", "-e"]
    assert shell_words("sh") == ["sh", "-e"]
    assert shell_words("python") == ["python"]
    assert shell_words("bash --noprofile") == ["bash", "--noprofile"]


def test_a_shell_step_runs_a_checked_out_helper_with_its_env(tmp_path: Path) -> None:
    files = {
        "steps/w/tools/make.py": "import os\nprint('made', os.environ['GREETING'])\n",
        "steps/w/note.txt": "from the workspace\n",
    }
    spec = StepRun(
        command=(
            "pwd | sed 's#.*/##'\n"
            "cat ../note.txt\n"
            f"{sys.executable} make.py\n"
            'echo "ws=$(basename "$CIVEX_WORKSPACE") wf=$CIVEX_WORKFLOW run=$CIVEX_RUN_ID"\n'
            "echo oops >&2\n"
        ),
        working_directory="tools",
        env={"GREETING": "hi"},
    )
    out = _run(spec, files, tmp_path)
    assert out["log"][:3] == ["tools", "from the workspace", "made hi"]
    assert "wf=w run=r1" in out["log"][3] and out["log"][3].startswith("ws=workspace")
    assert "oops" in out["log"]  # stderr is in the log


def test_a_shell_step_stops_at_the_first_failure_and_says_why(tmp_path: Path) -> None:
    spec = StepRun(command="echo before\nfalse\necho after\n")
    with pytest.raises(PluginExecutionError, match="exited with 1") as e:
        _run(spec, {}, tmp_path)
    assert "before" in str(e.value) and "after" not in str(e.value)


def test_a_missing_working_directory_is_said(tmp_path: Path) -> None:
    with pytest.raises(PluginExecutionError, match="working-directory 'nope'"):
        _run(StepRun(command="ls", working_directory="nope"), {}, tmp_path)


def test_another_shell_runs_the_text_as_its_program(tmp_path: Path) -> None:
    spec = StepRun(
        command="import sys\nprint('py', sys.argv[0][-4:])\n", shell="python"
    )
    # `python` may be named differently here: use this interpreter by path
    spec = spec.model_copy(update={"shell": Path(sys.executable).as_posix()})
    assert _run(spec, {}, tmp_path)["log"] == ["py step"]


def test_the_step_goes_through_the_executor_with_the_workflow_files(
    ctx, make_schema, make_collection
) -> None:
    make_schema("doc", fields=[("title", "string")])
    ds = make_collection("study")
    rec = ctx.record_svc.add("study", "doc", {"title": "t"})
    ctx.commit()
    folder = ctx.config.civex_dir / "steps" / "w"
    folder.mkdir(parents=True)
    (folder / "greet.sh").write_text('#!/bin/sh\necho "$MSG from the helper"\n')
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "env": {"MSG": "workflow"},
            "steps": [
                {"id": "a", "run": {"command": "./greet.sh"}},
                {"id": "b", "run": {"command": "./greet.sh", "env": {"MSG": "step"}}},
            ],
        }
    )
    wf_ctx = WorkflowContext(
        record=rec,
        dataset=ds,
        _app_ctx=ctx,
        step_runner=LocalStepRunner(),
        workflow_name="w",
    )
    out = executor.run(wf, wf_ctx, {})
    assert [o["status"] for o in out] == ["success", "success"]
    assert out[0]["outputs"]["log"] == ["workflow from the helper"]
    assert out[1]["outputs"]["log"] == ["step from the helper"]


# -- a container run (a fake docker records what it was asked)


def test_with_docker_the_commands_run_in_the_image_in_the_workspace(
    tmp_path: Path,
) -> None:
    import stat

    log = tmp_path / "argv.json"
    fake = tmp_path / "docker"
    fake.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import json, sys
            sys.stdin.read()
            json.dump(sys.argv, open({str(log)!r}, "w"))
            print("ran in a container")
            """
        )
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    work = tmp_path / "work"
    (work / "in").mkdir(parents=True)
    (work / "out").mkdir()
    runner = LocalStepRunner(docker_bin=str(fake))
    spec = StepRun(
        command="echo hi\n", image=IMAGE, env={"A": "b"}, working_directory="tools"
    )
    request = _request({"steps/w/tools/x.txt": "x"})
    out = runner.run(spec, request, work, 30)
    assert out["log"] == ["ran in a container"]
    argv = json.loads(log.read_text())
    i = argv.index(IMAGE)
    # run through a small `sh` that puts the `civex` step command on PATH
    assert argv[i + 1 : i + 3] == ["sh", "-c"] and "/work/sdk/bin" in argv[i + 3]
    assert argv[i + 4 :] == ["sh", "bash", "-e", "/work/run/step"]
    assert "CIVEX_OUT=/work/out" in argv and "CIVEX_INPUT_DIR=/work/in" in argv
    assert "CIVEX_RECORD_COUNT=0" in argv
    assert argv[argv.index("--workdir") + 1] == "/work/workspace/tools"
    assert "A=b" in argv and "PYTHONPATH=/work/sdk:/work/workspace" in argv
    assert any(a.endswith(":/work/sdk:ro") for a in argv)


# -- the SDK imports with the standard library only


_BLOCK = textwrap.dedent(
    """
    import importlib.abc, sys

    class _NoPydantic(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in ("pydantic", "pydantic_core"):
                raise ImportError("no pydantic here: " + name)

    sys.meta_path.insert(0, _NoPydantic())
    """
)


def _bare_python(code: str, path: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", "-c", _BLOCK + code],
        cwd=cwd,
        env={"PYTHONPATH": path},
        capture_output=True,
        text=True,
    )


def test_the_step_sdk_imports_without_pydantic(tmp_path: Path) -> None:
    # the package itself (as installed here), pydantic made unimportable
    sdk_src = str(Path(sys.modules["civex_plugin_sdk"].__file__).parent.parent)
    code = "import civex_plugin_sdk.step as m; print(m.CONTRACT_VERSION)"
    r = subprocess.run(
        [sys.executable, "-c", _BLOCK + code],
        env={"PYTHONPATH": sdk_src},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "1"


def test_staged_sdk_files_run_a_template_script_in_a_bare_python(
    tmp_path: Path,
) -> None:
    from civex.workflows.authoring import TEMPLATES

    root = tmp_path / "sdk"
    for rel, data in sdk_files().items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    script = tmp_path / "step.py"
    script.write_text(
        "from civex_plugin_sdk.step import step\n"
        "import civex_plugin_sdk\n"
        "@step\n"
        "def run(rec):\n"
        "    rec.out = civex_plugin_sdk.__file__.split('/')[-2]\n"
    )
    request = {
        "contract": 1,
        "records": [{"id": "r", "schema": "s", "fields": {}, "files": {}}],
        "params": {},
        "inputs": {},
        "context": {"workflow": "w", "step": "s", "root": str(tmp_path)},
    }
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            _BLOCK + f"exec(open({str(script)!r}).read(), {{'__name__': '__main__'}})",
        ],
        input=json.dumps(request),
        env={"PYTHONPATH": str(root)},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["set"] == {"r": {"out": "civex_plugin_sdk"}}
    assert TEMPLATES  # the templates' scripts are of this same shape


# -- a workflow whose name is not its file's stem

_NAMED = (
    "name: Build Things\nsteps:\n  - id: s\n    run: pip install -r requirements.txt\n"
)


def _workspace_paths(app_ctx) -> list[str]:
    from civex.workflows.step_contract import workspace_of

    wf_ctx = WorkflowContext(
        record=None, dataset=None, _app_ctx=app_ctx, workflow_name="Build Things"
    )
    ws = workspace_of(wf_ctx, StepRun(command="pip install -r requirements.txt"))
    assert ws is not None
    return [f["path"] for f in ws["files"]]


def test_the_workspace_is_the_folder_of_the_file_not_of_the_name(ctx) -> None:
    folder = ctx.config.civex_dir / "steps" / "build"
    folder.mkdir(parents=True)
    (folder / "requirements.txt").write_text("rich\n")
    ctx.workflow_svc.save("build", _NAMED)
    assert _workspace_paths(ctx) == ["requirements.txt"]


def test_on_a_host_the_workspace_is_the_folder_of_the_file_not_of_the_name(
    project_dir: Path,
) -> None:
    import dataclasses

    from civex.config import load_config
    from civex.context import build_context
    from civex.domain import features as f
    from civex.project import Project

    project = dataclasses.replace(
        Project.local(load_config()),
        features=frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS}),
    )
    host = build_context(project)
    try:
        host.workflow_svc.save("build", _NAMED)
        host.workflow_svc.write_script("steps/build/requirements.txt", "rich\n")
        host.commit()
        assert _workspace_paths(host) == ["requirements.txt"]
    finally:
        host.close()
