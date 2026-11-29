"""Review fixes for workflows kept in a host's library: script paths, device
publishes, editor saves always the newest, stale saves, request scripts, pins,
progress ownership, reads, deletes and pruning."""

from __future__ import annotations

import dataclasses
import hashlib
import os
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.context import build_context
from civex.domain import features as f
from civex.domain import permissions as p
from civex.domain.exceptions import NotAllowedError
from civex.domain.library import SCRIPT, WORKFLOW, name_problem
from civex.domain.permissions import Permissions
from civex.workflows.workflow_context import WorkflowContext
from civex.project import Project
from civex.server.app import create_app
from civex.services import progress as progress_module
from civex.workflows.host import list_definitions
from civex.workflows.step_files import is_safe_output

HOST = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.ACCOUNTS})


def _wf(extra: str = "", script: str = "steps/a.py") -> str:
    return (
        "name: w\nruns_on: server\nrecord_schema: doc\nsteps:\n  - id: s\n"
        f"    run:\n      script: {script}\n{extra}"
    )


def _client(project_dir: Path, permissions=None) -> TestClient:
    app = create_app(features=HOST)
    extra = {"permissions": permissions} if permissions is not None else {}
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)), features=HOST, **extra
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def host(project_dir: Path) -> TestClient:
    return _client(project_dir)


def _host_ctx(project_dir: Path):
    project = dataclasses.replace(
        Project.local(load_config_at(project_dir)), features=HOST
    )
    return project, build_context(project)


# -- 1: one rule for a script's path ---------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "plugins/x.py",
        "workflows/a.yaml",
        "config.toml",
        "steps/a.bin",
        "steps/Makefile",
        "steps/../plugins/x.py",
        "steps/.hidden.py",
        "a.py",
        "steps",
    ],
)
def test_a_script_path_is_a_script_in_steps_only(bad: str) -> None:
    assert name_problem(SCRIPT, bad)


def test_a_good_script_path_is_accepted_and_the_editor_refuses_the_others(
    host: TestClient, client: TestClient
) -> None:
    assert name_problem(SCRIPT, "steps/sub/fit.R") is None
    # a workflow's own files may be config and data beside its code
    assert name_problem(SCRIPT, "steps/w/requirements.txt") is None
    assert name_problem(SCRIPT, "steps/w/config.toml") is None
    assert (
        host.put(
            "/api/workflows/scripts/plugins/x.py", json={"content": ""}
        ).status_code
        == 422
    )
    # the same rule on a machine, where the file would be written
    assert (
        client.put(
            "/api/workflows/scripts/plugins/x.py", json={"content": ""}
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/workflows/scripts/steps/ok.py", json={"content": "x\n"}
        ).status_code
        == 200
    )


def test_install_never_writes_outside_steps(project_dir: Path, ctx) -> None:
    wf = _wf(script="plugins/evil.py")
    ctx.library_svc._install_scripts(wf, True, {})
    assert not (ctx.config.civex_dir / "plugins" / "evil.py").exists()


# -- 2: a device publishing to a host --------------------------------------


def _peer(permissions, features=HOST):
    from civex.server.routers.sync_peer import Peer

    project = (
        Project.local(types.SimpleNamespace(project_root=Path("."))) if False else None
    )
    ctx = types.SimpleNamespace(
        project=types.SimpleNamespace(features=features, permissions=permissions)
    )
    return Peer(ctx=ctx, who=None, protocol=1)  # type: ignore[arg-type]


def test_a_device_needs_edit_workflows_to_publish_or_withdraw_code_on_a_host() -> None:
    from civex.domain.library import LibraryItemDTO
    from civex.server.routers.sync_peer import (
        _hosted_library_items,
        _require_edit_workflows,
    )

    items = [LibraryItemDTO.of(WORKFLOW, "w", "name: w\nenabled: true\nsteps: []\n")]
    with pytest.raises(NotAllowedError):
        _hosted_library_items(_peer(Permissions.of(p.READ, p.CHANGE_STRUCTURE)), items)
    with pytest.raises(NotAllowedError):
        _require_edit_workflows(_peer(Permissions.of(p.READ)))
    allowed = _peer(Permissions.of(p.READ, p.EDIT_WORKFLOWS))
    [stored] = _hosted_library_items(allowed, items)
    assert "enabled: false" in (stored.content or "")
    assert stored.sha256 == hashlib.sha256((stored.content or "").encode()).hexdigest()
    # a machine is as it was
    machine = _peer(Permissions.of(p.READ), frozenset({f.LOCAL_WORKFLOWS}))
    assert _hosted_library_items(machine, items) is items


# -- 3: the newest save is the one served ----------------------------------


def test_off_on_off_and_a_b_a_leave_the_last_save_live(host: TestClient) -> None:
    a, b = _wf(), _wf("# b\n")
    host.put("/api/workflows/w", json={"content": a})
    host.put("/api/workflows/w", json={"content": b})
    host.put("/api/workflows/w", json={"content": a})
    got = host.get("/api/workflows/w").json()
    assert got["content"] == a and got["version"] == 3
    for on in (False, True, False):
        host.patch("/api/workflows/w", json={"enabled": on})
    assert host.get("/api/workflows/w").json()["enabled"] is False
    assert host.get("/api/workflows").json()[0]["enabled"] is False
    # and a script saved A, B, A reads back as A
    for text in ("a = 1\n", "b = 2\n", "a = 1\n"):
        host.put("/api/workflows/scripts/steps/a.py", json={"content": text})
    assert host.get("/api/workflows/scripts/steps/a.py").json()["content"] == "a = 1\n"


# -- 4: concurrent saves ---------------------------------------------------


def test_a_save_from_an_old_version_is_refused_with_409(host: TestClient) -> None:
    first = host.put("/api/workflows/w", json={"content": _wf()}).json()
    host.put(
        "/api/workflows/w",
        json={"content": _wf("# other\n"), "base_version": first["version"]},
    )
    stale = host.put(
        "/api/workflows/w",
        json={"content": _wf("# mine\n"), "base_version": first["version"]},
    )
    assert stale.status_code == 409
    assert host.get("/api/workflows/w").json()["content"].endswith("# other\n")
    assert (
        host.patch(
            "/api/workflows/w", json={"enabled": False, "base_version": 1}
        ).status_code
        == 409
    )
    s1 = host.put(
        "/api/workflows/scripts/steps/a.py", json={"content": "1\n", "base_version": 0}
    )
    assert s1.status_code == 200 and s1.json()["version"] == 1
    assert (
        host.put(
            "/api/workflows/scripts/steps/a.py",
            json={"content": "2\n", "base_version": 0},
        ).status_code
        == 409
    )


def test_two_saves_taking_the_same_version_answer_409(
    host: TestClient, monkeypatch
) -> None:
    from sqlalchemy.exc import IntegrityError

    from civex.services.library_workflow_service import LibraryWorkflowService

    def boom(self, stem, content, base_version=None):
        raise IntegrityError("insert", {}, Exception("duplicate"))

    monkeypatch.setattr(LibraryWorkflowService, "_store", boom)
    assert host.put("/api/workflows/w", json={"content": _wf()}).status_code == 409


# -- 6: an output folder replaced by a link --------------------------------


def test_an_out_folder_that_is_a_link_is_refused(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "f.txt").write_text("secret")
    work = tmp_path / "work"
    work.mkdir()
    real = work / "real"
    real.mkdir()
    (real / "f.txt").write_text("ok")
    assert is_safe_output(real, "f.txt")
    link = work / "out"
    os.symlink(elsewhere, link)
    assert not is_safe_output(link, "f.txt")
    (real / "inner").symlink_to(elsewhere)
    assert not is_safe_output(real, "inner/f.txt")


# -- 8: the script is read once and not kept in the preview ----------------


def test_the_script_is_read_once_and_kept_out_of_the_requests(
    tmp_path: Path, ctx, monkeypatch
) -> None:
    import sys

    from civex.workflows import step_contract
    from civex.workflows.definition import StepRun
    from civex.workflows.step_runner import LocalStepRunner

    d = ctx.config.civex_dir / "steps"
    d.mkdir(parents=True)
    (d / "s.py").write_text("import json\nprint(json.dumps({'contract':1}))\n")
    calls = []
    real = step_contract.script_of
    monkeypatch.setattr(
        step_contract, "script_of", lambda c, s: calls.append(1) or real(c, s)
    )
    wf_ctx = WorkflowContext(record=None, dataset=None, _app_ctx=ctx)
    runner = LocalStepRunner(
        ctx.config.civex_dir, script_argv=lambda q: [sys.executable, str(q)]
    )
    ctx.schema_svc.create("doc")
    ctx.dataset_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {})
    _, requests = step_contract.preview_step(
        wf_ctx, runner, StepRun(script="steps/s.py"), [rec]
    )
    assert calls == [1]
    assert requests and all("script" not in r for r in requests)


# -- 9: progress is the caller's own ---------------------------------------


def test_progress_is_keyed_on_who_asked_capped_and_says_nothing_of_errors(
    monkeypatch,
) -> None:
    reg = progress_module.ProgressRegistry()
    reg.start("abcdefgh1", "me")
    assert reg.get("abcdefgh1", "me") is not None
    assert reg.get("abcdefgh1", "you") is None
    assert reg.cancel("abcdefgh1", "you") is False
    assert reg.cancel("abcdefgh1", "me") is True
    monkeypatch.setattr(progress_module, "_MAX_STATES", 3)
    for i in range(6):
        reg.start(f"id-number-{i}", "me")
    assert len(reg._states) <= 3
    monkeypatch.setattr(progress_module, "_MAX_STATES", 1)
    reg.get("id-number-5", "me")  # eviction does not wait for another start
    assert len(reg._states) <= 1


def test_a_failed_request_serves_no_error_text(client: TestClient) -> None:
    r = client.post(
        "/api/records/restore-selected",
        json={"ids": ["x"], "with_parents": "not a bool"},
        headers={"X-Civex-Progress": "failing-progress-1"},
    )
    assert r.status_code == 422
    state = client.get("/api/file-access/progress/failing-progress-1")
    assert state.status_code in (200, 404)
    if state.status_code == 200:
        assert "bool" not in (state.json()["error"] or "")


# -- 10: reads need the whole project --------------------------------------


def test_a_limited_reader_reads_no_workflow_or_script(project_dir: Path) -> None:
    _client(project_dir).put("/api/workflows/w", json={"content": _wf()})
    limited = _client(
        project_dir,
        Permissions.of(
            p.READ, read_collections=["00000000-0000-0000-0000-000000000001"]
        ),
    )
    assert limited.get("/api/workflows").status_code == 403
    assert limited.get("/api/workflows/w").status_code == 403
    assert limited.get("/api/workflows/scripts/steps/a.py").status_code == 403


# -- 11: delete and pruning ------------------------------------------------


def test_delete_takes_its_scripts_unless_another_workflow_runs_them(
    host: TestClient,
) -> None:
    host.put("/api/workflows/scripts/steps/a.py", json={"content": "a\n"})
    host.put("/api/workflows/scripts/steps/shared.py", json={"content": "s\n"})
    host.put("/api/workflows/one", json={"content": _wf(script="steps/a.py")})
    two = _wf(script="steps/shared.py").replace("name: w", "name: two")
    host.put("/api/workflows/two", json={"content": two})
    one_with_shared = (
        _wf(script="steps/a.py")
        + "  - id: t\n    run:\n      script: steps/shared.py\n"
    )
    host.put("/api/workflows/one", json={"content": one_with_shared})
    assert host.delete("/api/workflows/one").status_code == 204
    assert host.get("/api/workflows/scripts/steps/a.py").json()["content"] is None
    assert host.get("/api/workflows/scripts/steps/shared.py").json()["content"] == "s\n"


def test_editing_never_fills_the_library(
    host: TestClient, project_dir: Path, monkeypatch
) -> None:
    from civex.services import library_service

    monkeypatch.setattr(library_service, "KEEP_EDITED", 5)
    for i in range(12):
        assert (
            host.put("/api/workflows/w", json={"content": _wf(f"# {i}\n")}).status_code
            == 200
        )
    _, ctx = _host_ctx(project_dir)
    try:
        item = ctx.library_svc.item(WORKFLOW, "w")
        assert item.version == 12 and len(item.history) <= 5
    finally:
        ctx.close()


# -- 12: a form's scripts are checked --------------------------------------


@pytest.mark.parametrize(
    "scripts", ["not json", '{"../x.py": "y"}', '{"steps/a.py": 3}']
)
def test_a_form_trial_with_bad_scripts_is_422_not_500(
    host: TestClient, scripts: str
) -> None:
    for url in ("/api/workflows/try", "/api/workflows/try-many"):
        r = host.post(
            url,
            data={"content": _wf(), "record_id": "x", "scripts": scripts},
            files={"f": ("f.txt", b"x")},
        )
        assert r.status_code == 422, (url, r.text)


# -- 13: the pinned script is what runs ------------------------------------


def test_what_runs_is_the_script_saved_with_the_workflow(
    host: TestClient, project_dir: Path
) -> None:
    host.put("/api/workflows/scripts/steps/a.py", json={"content": "v1\n"})
    host.put("/api/workflows/w", json={"content": _wf()})
    host.put("/api/workflows/scripts/steps/a.py", json={"content": "v2\n"})
    project, ctx = _host_ctx(project_dir)
    try:
        defs, problems = list_definitions(project)
        assert not problems
        assert defs[0].steps[0]["script_file"]["text"] == "v1\n"
        assert defs[0].steps[0]["script_file"]["version"] == 1
        # a file in the scratch folder is never what a host runs
        folder = ctx.config.civex_dir / "steps"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "a.py").write_text("from the folder\n")
        wf_ctx = WorkflowContext(
            record=None, dataset=None, _app_ctx=ctx, workflow_name="w"
        )
        assert wf_ctx.step_script("steps/a.py") == "v1\n"
        # saving the workflow again pins what is newest
        host.put("/api/workflows/w", json={"content": _wf("# again\n")})
        assert list_definitions(project)[0][0].steps[0]["script_file"]["text"] == "v2\n"
    finally:
        ctx.close()


# -- the trial runs off the event loop, and the request carries the size ---


def test_a_trial_runs_in_a_worker_thread_not_on_the_event_loop(
    host: TestClient, monkeypatch
) -> None:
    import threading

    from civex.server.routers import workflows as router

    seen: list[bool] = []
    real = router.try_workflow

    def noting(*a, **k):
        seen.append(threading.current_thread() is threading.main_thread())
        return real(*a, **k)

    monkeypatch.setattr(router, "try_workflow", noting)
    host.post("/api/schemas", json={"name": "doc", "description": None})
    host.post("/api/collections", json={"name": "study", "description": None})
    rid = host.post(
        "/api/collections/study/records", json={"schema_name": "doc", "data": {}}
    ).json()["id"]
    wf = "name: w\nrecord_schema: doc\nsteps:\n  - id: a\n    plugin: civex.value_from_filename@1\n    config: {field: subject}\n"
    host.post("/api/workflows/try", json={"content": wf, "record_id": rid})
    host.post("/api/workflows/try-many", json={"content": wf, "record_ids": [rid]})
    assert seen and not any(seen)


def test_the_request_carries_the_declared_resources(tmp_path: Path, ctx) -> None:
    from civex.workflows.step_contract import build_request

    wf_ctx = WorkflowContext(record=None, dataset=None, _app_ctx=ctx)
    res = {"cpu": 2.0, "memory": "2g", "timeout": 600}
    request = build_request(
        wf_ctx,
        [],
        tmp_path,
        workflow="w",
        step="s",
        params={},
        inputs={},
        resources=res,
    )
    assert request["context"]["resources"] == res
    bare = build_request(
        wf_ctx, [], tmp_path, workflow="w", step="s", params={}, inputs={}
    )
    assert bare["context"]["resources"] == {}


def test_a_run_and_a_trial_send_what_the_workflow_declared(tmp_path: Path, ctx) -> None:
    from civex.workflows import executor
    from civex.workflows.definition import parse_workflow

    sent: list[dict] = []

    class Spy:
        def run(self, spec, request, work, timeout):
            sent.append(request["context"]["resources"])
            return {"contract": 1}

    ctx.schema_svc.create("doc")
    ctx.dataset_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {})
    wf = parse_workflow(
        "name: w\nneeds: {resources: {cpu: 2, memory: 2g, timeout: 90}}\n"
        "steps:\n  - id: s\n    run: {image: img:1}\n"
    )
    wf_ctx = WorkflowContext(
        record=rec, dataset=ctx.dataset_svc.get("c"), _app_ctx=ctx, step_runner=Spy()
    )
    executor.run(wf, wf_ctx, {}, default_timeout_seconds=60)
    assert sent == [{"cpu": 2.0, "memory": "2g", "timeout": 90}]
