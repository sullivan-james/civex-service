"""A workflow's `run.script` files travel with it through the library, so a host
with no project folder can run the step; a device keeps running from files."""

from __future__ import annotations

from pathlib import Path

import pytest

from civex.domain.library import SCRIPT, WORKFLOW, name_problem
from civex.workflows.workflow_context import WorkflowContext
from civex.testing.peers import connect, device
from civex.workflows.definition import StepRun
from civex.workflows.step_contract import build_request
from civex.workflows.step_runner import LocalStepRunner, cache_key

_WF = """\
name: clean
steps:
  - id: s
    run: python3 steps/clean/clean.py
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


def test_the_request_scope_wins_and_no_scope_on_a_host_keeps_no_cache(
    tmp_path: Path,
) -> None:
    spec = StepRun.model_validate(
        {"command": "true", "image": "img:1", "cache": {"dirs": ["/c"], "key": []}}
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
    (folder / "blob.bin").write_bytes(b"\xff\xfe")  # not text: carried by hash
    laptop.workflow_svc.save("build", _SHELL_WF)
    result = laptop.library_svc.publish(WORKFLOW, "build")
    assert sorted(i.name for i in result.items) == [
        "build",
        "steps/build/blob.bin",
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

    assert paths(laptop) == ["blob.bin", "requirements.txt", "tools/make.py"]  # the folder here
    monkeypatch.setattr("civex.domain.features.workflows_in_library", lambda _f: True)
    assert paths(authority) == ["blob.bin", "requirements.txt", "tools/make.py"]  # the library
    # a later version of a file is a later version; the workflow pins it
    (folder / "tools" / "make.py").write_text("print('v2')\n")
    laptop.library_svc.publish(WORKFLOW, "build")
    assert authority.library_svc.workflow_files("build")[
        "steps/build/tools/make.py"
    ] == ("print('v2')\n")


def test_a_file_that_is_not_text_is_published_by_hash_and_installed_back(
    authority, laptop
):
    """The bytes go up by hash before the item (which holds path, hash and size), and an
    install writes them back a chunk at a time with the hash checked."""
    import hashlib

    folder = laptop.config.civex_dir / "steps" / "build"
    folder.mkdir(parents=True)
    jar = b"PK\x03\x04\x00" + bytes(range(256)) * 300
    (folder / "tool.jar").write_bytes(jar)
    laptop.workflow_svc.save("build", _SHELL_WF)
    result = laptop.library_svc.publish(WORKFLOW, "build")
    item = next(i for i in result.items if i.name == "steps/build/tool.jar")
    assert item.binary and item.size == len(jar) and item.sha256 == hashlib.sha256(jar).hexdigest()
    assert authority.file_svc.exists(item.sha256)  # in the authority's store, by hash
    assert authority.library_svc.workflow_binaries("build")["steps/build/tool.jar"]["size"] == len(jar)
    (folder / "tool.jar").unlink()
    laptop.workflow_svc.delete("build", force=True)  # absent here: an install writes it all
    laptop.library_svc.install(WORKFLOW, "build", replace=True)
    assert (folder / "tool.jar").read_bytes() == jar
