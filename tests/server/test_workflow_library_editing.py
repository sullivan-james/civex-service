"""A host with no project folder (`WORKFLOW_LIBRARY`, no `LOCAL_WORKFLOWS`)
keeps workflows and their scripts in the library: every save is a new version,
nothing is written under `_civex`, and what runs on the machine stays off."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.domain import features as f
from civex.domain import permissions as p
from civex.domain.permissions import Permissions
from civex.project import Project
from civex.server.app import create_app

_WF = """\
name: copy-subject
record_schema: doc
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config:
      field: subject
  - id: save
    plugin: civex.set_fields@1
    config:
      field: title
    inputs:
      value: read.value
"""
_PROGRAM = """\
name: prog
record_schema: doc
runs_on: server
steps:
  - id: s
    run:
      command: "true"
"""
HOST = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.ACCOUNTS})


def _app_client(project_dir: Path, features, permissions=None) -> TestClient:
    app = create_app(features=features)
    extra = {"permissions": permissions} if permissions is not None else {}
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)), features=features, **extra
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def host(project_dir: Path) -> TestClient:
    return _app_client(project_dir, HOST)


def _record(client: TestClient) -> str:
    client.post("/api/schemas", json={"name": "doc", "description": None})
    for name in ("subject", "title"):
        client.post(
            "/api/schemas/doc/fields",
            json={"name": name, "type": "string", "required": False},
        )
    client.post("/api/collections", json={"name": "study", "description": None})
    return client.post(
        "/api/collections/study/records",
        json={"schema_name": "doc", "data": {"subject": "Whale", "title": "old"}},
    ).json()["id"]


def _civex_files(project_dir: Path) -> list[str]:
    """What a workflow save would have left in the folder: its workflows and
    script files (the folder's own settings and logs are not those)."""
    root = project_dir / "_civex"
    return sorted(
        str(q.relative_to(root))
        for folder in ("workflows", "steps")
        for q in (root / folder).rglob("*.*")
    )


def test_nothing_under_workflows_is_mounted_without_either_feature(
    project_dir: Path,
) -> None:
    none = _app_client(project_dir, frozenset({f.ACCOUNTS}))
    for method, path in (
        ("get", "/api/workflows"),
        ("put", "/api/workflows/scripts/steps/a.py"),
        ("put", "/api/workflows/x"),
        ("post", "/api/workflows/try"),
    ):
        assert getattr(none, method)(path).status_code in (404, 405), path


def test_a_host_saves_workflows_as_library_versions_and_writes_no_file(
    host: TestClient, project_dir: Path
) -> None:
    assert host.put("/api/workflows/cs", json={"content": _WF}).status_code == 200
    assert (
        host.put("/api/workflows/cs", json={"content": _WF + "# v2\n"}).status_code
        == 200
    )
    got = host.get("/api/workflows/cs").json()
    assert got["content"].endswith("# v2\n") and got["stem"] == "cs"
    assert [w["stem"] for w in host.get("/api/workflows").json()] == ["cs"]
    # each save was a version of the library item
    from civex.context import build_context

    ctx = build_context(Project.local(load_config_at(project_dir)))
    try:
        item = ctx.library_svc.item("workflow", "cs")
        assert item.version == 2
    finally:
        ctx.close()
    assert _civex_files(project_dir) == []


def test_enable_disable_and_delete_are_library_operations(
    host: TestClient, project_dir: Path
) -> None:
    host.put("/api/workflows/cs", json={"content": _WF})
    off = host.patch("/api/workflows/cs", json={"enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False
    on = host.patch("/api/workflows/cs", json={"enabled": True})
    assert on.json()["enabled"] is True
    assert host.delete("/api/workflows/cs").status_code == 204
    assert host.get("/api/workflows/cs").status_code == 404
    assert _civex_files(project_dir) == []


def test_scripts_are_library_versions_too(host: TestClient, project_dir: Path) -> None:
    assert host.get("/api/workflows/scripts/steps/clean.py").json()["content"] is None
    host.put("/api/workflows/scripts/steps/clean.py", json={"content": "x = 1\n"})
    host.put("/api/workflows/scripts/steps/clean.py", json={"content": "x = 2\n"})
    assert (
        host.get("/api/workflows/scripts/steps/clean.py").json()["content"] == "x = 2\n"
    )
    assert _civex_files(project_dir) == []
    assert not (project_dir / "_civex" / "steps").exists()


def test_what_runs_on_a_machine_is_off_on_a_host(host: TestClient) -> None:
    assert host.post("/api/workflows/cs/run", json={}).status_code == 501
    assert host.get("/api/workflows/cs/tests").status_code == 501
    assert (
        host.put("/api/workflows/cs/tests", json={"content": "[]"}).status_code == 501
    )


def test_try_runs_builtin_steps_in_process_and_program_steps_need_a_runner(
    host: TestClient,
) -> None:
    rid = _record(host)
    ok = host.post("/api/workflows/try", json={"content": _WF, "record_id": rid})
    assert ok.status_code == 200, ok.text
    assert ok.json()["ok"] and ok.json()["changes"][0]["fields"][0]["after"] == "Whale"
    # A program step, with no step runner set, fails plainly (never runs here).
    host.put("/api/workflows/scripts/steps/clean.py", json={"content": "pass\n"})
    prog = host.post(
        "/api/workflows/try",
        json={
            "content": _PROGRAM,
            "record_id": rid,
            "scripts": {"steps/clean.py": "print(1)\n"},
        },
    )
    assert prog.status_code == 200, prog.text
    assert prog.json()["ok"] is False
    assert "step runner" in prog.json()["error"]["message"]


def test_saving_and_trying_need_edit_workflows_and_reading_does_not(
    project_dir: Path,
) -> None:
    owner = _app_client(project_dir, HOST)
    owner.put("/api/workflows/cs", json={"content": _WF})
    reader = _app_client(project_dir, HOST, Permissions.of(p.READ))
    assert reader.get("/api/workflows").status_code == 200
    assert reader.get("/api/workflows/cs").status_code == 200
    assert reader.put("/api/workflows/cs", json={"content": _WF}).status_code == 403
    assert reader.patch("/api/workflows/cs", json={"enabled": False}).status_code == 403
    assert reader.delete("/api/workflows/cs").status_code == 403
    assert (
        reader.put("/api/workflows/scripts/a.py", json={"content": ""}).status_code
        == 403
    )
    assert (
        reader.post(
            "/api/workflows/try", json={"content": _WF, "record_id": "x"}
        ).status_code
        == 403
    )
    # Changing the structure is not enough: running code is its own permission.
    schema_only = _app_client(
        project_dir, HOST, Permissions.of(p.READ, p.CHANGE_STRUCTURE)
    )
    assert (
        schema_only.put("/api/workflows/cs", json={"content": _WF}).status_code == 403
    )
    assert (
        schema_only.post(
            "/api/workflows/try", json={"content": _WF, "record_id": "x"}
        ).status_code
        == 403
    )
    editor = _app_client(project_dir, HOST, Permissions.of(p.READ, p.EDIT_WORKFLOWS))
    assert editor.put("/api/workflows/cs", json={"content": _WF}).status_code == 200
    assert (
        editor.put(
            "/api/workflows/scripts/steps/a.py", json={"content": ""}
        ).status_code
        == 200
    )
    # ...and a project in a folder (everything) has it.
    assert p.EDIT_WORKFLOWS in p.Permissions.everything().allowed


def test_a_machine_still_edits_files(client: TestClient, project_dir: Path) -> None:
    client.put("/api/workflows/cs", json={"content": _WF})
    assert (project_dir / "_civex" / "workflows" / "cs.yaml").is_file()


def test_a_host_checks_uses_against_the_saved_step_folder(host: TestClient) -> None:
    wf = (
        "name: u\nrecord_schema: doc\nruns_on: server\nsteps:\n"
        "  - id: s\n    uses: ./c\n    with: {n: 4}\n    image: "
        "python:3.12-slim@sha256:" + "b" * 64 + "\n"
    )
    missing = host.put("/api/workflows/u", json={"content": wf})
    assert missing.status_code == 422 and "no step.yaml" in str(missing.json())
    assert (
        host.put(
            "/api/workflows/scripts/steps/u/c/step.yaml",
            json={"content": "options:\n  n: {type: integer, default: 1}\nrun: ls\n"},
        ).status_code
        == 200
    )
    assert host.put("/api/workflows/u", json={"content": wf}).status_code == 200
    found = host.get("/api/workflows/u/step-folders").json()
    assert [f["path"] for f in found] == ["c"]
    bad = host.put("/api/workflows/u", json={"content": wf.replace("4", "x")})
    assert bad.status_code == 422 and "whole number" in str(bad.json())
