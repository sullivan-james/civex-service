"""A workflow's `run.script` files travel with it through the library, so a host
with no project folder can run the step; a device keeps running from files."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

from civex.domain.exceptions import NotAllowedError, ValidationError
from civex.domain.library import SCRIPT, WORKFLOW, name_problem
from civex.workflows.workflow_context import WorkflowContext
from civex.project import Project
from civex.testing.peers import connect, device
from civex.workflows.definition import StepRun
from civex.workflows.host import list_definitions
from civex.workflows.step_contract import build_request, script_of
from civex.workflows.step_runner import LocalStepRunner, cache_key

_WF = """\
name: clean
steps:
  - id: s
    run:
      script: steps/clean.py
"""

_SCRIPT = "print('hi')\n"


@pytest.fixture()
def laptop(project, authority):
    d = device(project, authority, "laptop")
    connect(d)
    authority.device_keys.allow_publish("laptop", True)
    authority.sync_svc.set_library("all")
    authority.commit()
    return d


def _write_script(ctx, text: str = _SCRIPT) -> None:
    path = ctx.config.civex_dir / "steps" / "clean.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_script_paths_are_checked_like_a_publish() -> None:
    assert name_problem(SCRIPT, "steps/clean.py") is None
    for bad in ("../x.py", "/etc/x", "a//b", ".hidden/x.py", "a/../b", ""):
        assert name_problem(SCRIPT, bad), bad


def test_publishing_a_workflow_publishes_its_script_with_it(authority, laptop):
    _write_script(laptop)
    laptop.workflow_svc.save("clean", _WF)
    result = laptop.library_svc.publish(WORKFLOW, "clean")
    kinds = sorted((i.kind, i.name) for i in result.items)
    assert kinds == [(SCRIPT, "steps/clean.py"), (WORKFLOW, "clean")]
    (script,) = [i for i in result.items if i.kind == SCRIPT]
    assert script.sha256 == hashlib.sha256(_SCRIPT.encode()).hexdigest()
    # a new text is a new version
    _write_script(laptop, "print('two')\n")
    laptop.library_svc.publish(WORKFLOW, "clean")
    assert authority.library_svc.script_text("steps/clean.py") == ("print('two')\n", 2)
    # scripts are not something to browse and install by themselves
    assert [i.kind for i in laptop.library_svc.browse()] == [WORKFLOW]


def test_a_missing_script_stops_the_publish(authority, laptop):
    laptop.workflow_svc.save("clean", _WF)
    with pytest.raises(ValidationError, match="steps/clean.py"):
        laptop.library_svc.publish(WORKFLOW, "clean")


def test_scripts_are_code_so_a_server_that_takes_none_refuses_them(authority, laptop):
    authority.sync_svc.set_library("workflows")
    authority.commit()
    _write_script(laptop)
    laptop.workflow_svc.save("clean", _WF)
    with pytest.raises(NotAllowedError, match="code"):
        laptop.library_svc.publish(WORKFLOW, "clean")


def test_list_definitions_exposes_the_published_script(authority, laptop):
    _write_script(laptop)
    laptop.workflow_svc.save("clean", _WF)
    laptop.library_svc.publish(WORKFLOW, "clean")
    proj = Project.local(authority.config)
    defs, problems = list_definitions(proj)
    assert not problems
    (step,) = defs[0].steps
    assert step["script_file"] == {
        "path": "steps/clean.py",
        "sha256": hashlib.sha256(_SCRIPT.encode()).hexdigest(),
        "text": _SCRIPT,
        "version": 1,
    }
    # a mapping source takes the scripts directly
    bare, _ = list_definitions({"clean": _WF}, scripts={"steps/clean.py": "x = 1\n"})
    assert bare[0].steps[0]["script_file"]["text"] == "x = 1\n"
    assert list_definitions({"clean": _WF})[0][0].steps[0]["script_file"] is None


def test_installing_a_workflow_writes_its_script_unless_one_is_there(
    authority, laptop, project
):
    _write_script(laptop)
    laptop.workflow_svc.save("clean", _WF)
    laptop.library_svc.publish(WORKFLOW, "clean")
    phone = device(project, authority, "phone")
    connect(phone)
    phone.library_svc.install(WORKFLOW, "clean")
    mine = phone.config.civex_dir / "steps" / "clean.py"
    assert mine.read_text() == _SCRIPT
    mine.write_text("# mine\n")
    phone.library_svc.install(WORKFLOW, "clean", replace=True)
    assert mine.read_text() == "# mine\n"  # same workflow: nothing to change


def test_the_request_carries_the_script_and_a_folderless_runner_runs_it(tmp_path, ctx):
    wf_ctx = WorkflowContext(
        record=None,
        dataset=None,
        _app_ctx=ctx,
        script_overrides={
            "steps/clean.py": "import json,sys\nprint(json.dumps({'contract':1,'set':{}}))\n"
        },
    )
    spec = StepRun(script="steps/clean.py")
    sent = script_of(wf_ctx, spec)
    assert sent and sent["sha256"] == hashlib.sha256(sent["text"].encode()).hexdigest()
    request = build_request(
        wf_ctx, [], tmp_path, workflow="w", step="s", params={}, inputs={}, script=sent
    )
    assert request["script"] == sent and request["contract"] == 1
    assert request["context"]["cache_scope"] is None

    runner = LocalStepRunner(None, script_argv=lambda p: [sys.executable, str(p)])
    answer = runner.run(spec, request, tmp_path, 30)
    assert answer["set"] == {}
    # damaged on the way: refused
    request["script"] = {**sent, "text": "print(1)\n"}
    with pytest.raises(Exception, match="damaged"):
        runner.run(spec, request, tmp_path, 30)
    # and with neither a file nor the text, it says so
    del request["script"]
    with pytest.raises(Exception, match="none was published"):
        runner.run(spec, request, tmp_path, 30)


def test_the_request_text_wins_over_a_local_file_and_without_it_the_file_runs(
    tmp_path, ctx
):
    _write_script(
        ctx, "import json\nprint(json.dumps({'contract':1,'set':{'local':{}}}))\n"
    )
    spec = StepRun(script="steps/clean.py")
    runner = LocalStepRunner(
        ctx.config.civex_dir, script_argv=lambda p: [sys.executable, str(p)]
    )
    text = "import json\nprint(json.dumps({'contract':1,'set':{'sent':{}}}))\n"
    request = {
        "contract": 1,
        "records": [],
        "context": {"out": "out"},
        "script": {
            "path": "steps/clean.py",
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "text": text,
        },
    }
    # an unsaved edit (what the request carries) is what runs
    assert runner.run(spec, request, tmp_path, 30)["set"] == {"sent": {}}
    del request["script"]
    assert runner.run(spec, request, tmp_path, 30)["set"] == {"local": {}}


def test_the_request_scope_wins_and_no_scope_on_a_host_keeps_no_cache(
    tmp_path: Path,
) -> None:
    spec = StepRun.model_validate(
        {"image": "img:1", "cache": {"dirs": ["/c"], "key": []}}
    )
    a = cache_key(spec, tmp_path, "project-a")
    assert a == cache_key(spec, tmp_path / "other", "project-a")
    assert a != cache_key(spec, tmp_path, "project-b")
    runner = LocalStepRunner(tmp_path, cache_scope="runner-scope")
    # the project's scope (in the request) wins over the runner's own
    mounts = runner._cache_mounts(spec, {"cache_scope": "project-a"})
    assert mounts[1].split(":")[0].endswith(f"{a}/0")
    assert runner._cache_mounts(spec, {}) != mounts  # the runner's scope
    # a host with no project folder and no scope has nothing to tell projects
    # apart by: no cache
    assert (
        LocalStepRunner(tmp_path)._cache_mounts(spec, {"project_folder": False}) == []
    )
    assert LocalStepRunner(tmp_path)._cache_mounts(spec, {"project_folder": True})


def test_the_project_scope_reaches_the_request(tmp_path, ctx) -> None:
    ctx.project.cache_scope = "proj-42"
    wf_ctx = WorkflowContext(record=None, dataset=None, _app_ctx=ctx)
    request = build_request(
        wf_ctx, [], tmp_path, workflow="w", step="s", params={}, inputs={}
    )
    assert request["context"]["cache_scope"] == "proj-42"


_SHELL_WF = """\
name: build
steps:
  - id: s
    run: python tools/make.py
"""


def test_a_workflows_own_files_travel_with_it_and_are_pinned(
    authority, laptop, monkeypatch
):
    folder = laptop.config.civex_dir / "steps" / "build"
    (folder / "tools").mkdir(parents=True)
    (folder / "tools" / "make.py").write_text("print('v1')\n")
    (folder / "requirements.txt").write_text("rich\n")
    (folder / "blob.bin").write_bytes(b"\xff\xfe")  # not text: left out
    laptop.workflow_svc.save("build", _SHELL_WF)
    result = laptop.library_svc.publish(WORKFLOW, "build")
    assert sorted(i.name for i in result.items) == [
        "build",
        "steps/build/requirements.txt",
        "steps/build/tools/make.py",
    ]
    files = authority.library_svc.workflow_files("build")
    assert files["steps/build/tools/make.py"] == "print('v1')\n"
    # the workspace a host checks out: the folder's files, prefix taken off
    spec = StepRun(command="python tools/make.py")
    from civex.workflows.step_contract import workspace_of

    def paths(app_ctx) -> list[str]:
        wf_ctx = WorkflowContext(
            record=None, dataset=None, _app_ctx=app_ctx, workflow_name="build"
        )
        ws = workspace_of(wf_ctx, spec)
        assert ws is not None
        return [f["path"] for f in ws["files"]]

    assert paths(laptop) == ["requirements.txt", "tools/make.py"]  # the folder here
    monkeypatch.setattr("civex.domain.features.workflows_in_library", lambda _f: True)
    assert paths(authority) == ["requirements.txt", "tools/make.py"]  # the library
    # a later version of a file is a later version; the workflow pins it
    (folder / "tools" / "make.py").write_text("print('v2')\n")
    laptop.library_svc.publish(WORKFLOW, "build")
    assert authority.library_svc.workflow_files("build")[
        "steps/build/tools/make.py"
    ] == ("print('v2')\n")
