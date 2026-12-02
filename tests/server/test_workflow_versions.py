"""The version of a workflow that runs on a host is chosen: a save on the host
makes the saved version the one that runs; a device's publish adds a version
that waits to be used (a new workflow arrives off); History lists versions and
every change of what runs."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.domain import features as f
from civex.domain.library import SCRIPT, WORKFLOW, LibraryItemDTO
from civex.domain.exceptions import ValidationError
from civex.project import Project
from civex.server.app import create_app

HOST = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.ACCOUNTS})

_WF = """\
name: tidy
enabled: false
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


@pytest.fixture()
def host(project_dir: Path) -> TestClient:
    app = create_app(features=HOST)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)), features=HOST
    )
    return TestClient(app, raise_server_exceptions=False)


def _publish(ctx, *items: LibraryItemDTO) -> None:
    """What a device's publish does on a host: stored, then adopted."""
    ctx.library_svc.accept(None, list(items))
    for i in items:
        if i.kind == WORKFLOW:
            ctx.library_svc.adopt(i.name, "laptop")
    ctx.commit()


def test_a_host_save_is_the_version_that_runs(host: TestClient) -> None:
    r = host.put("/api/workflows/tidy", json={"content": _WF})
    assert r.status_code == 200, r.text
    host.put("/api/workflows/tidy", json={"content": _WF + "# two\n"})
    detail = host.get("/api/workflows/tidy").json()
    assert detail["version"] == 2 and detail.get("newest_version") is None
    history = host.get("/api/workflows/tidy/history").json()
    assert history["running"] == 2 and history["newest"] == 2
    assert [v["version"] for v in history["versions"]] == [2, 1]
    assert [(c["kind"], c["to_version"]) for c in history["changes"]][:1] == [
        ("version", 2)
    ]


def test_a_device_publish_waits_and_a_new_workflow_arrives_off(
    host: TestClient, ctx
) -> None:
    _publish(ctx, LibraryItemDTO.of(WORKFLOW, "tidy", _WF.replace("false", "true")))
    got = host.get("/api/workflows/tidy")
    assert got.status_code == 200, got.text
    first = got.json()
    assert first["version"] == 1 and first["enabled"] is False  # arrives off

    _publish(ctx, LibraryItemDTO.of(WORKFLOW, "tidy", _WF + "# from the laptop\n"))
    detail = host.get("/api/workflows/tidy").json()
    assert detail["version"] == 1 and detail["newest_version"] == 2
    assert "# from the laptop" not in detail["content"]

    used = host.post("/api/workflows/tidy/use", json={"version": 2})
    assert used.status_code == 200
    detail = host.get("/api/workflows/tidy").json()
    assert detail["version"] == 2 and detail.get("newest_version") is None
    assert detail["enabled"] is False  # using a version does not switch it on
    kinds = [
        c["kind"] for c in host.get("/api/workflows/tidy/history").json()["changes"]
    ]
    assert "version" in kinds


def test_a_version_shows_its_text_and_files(host: TestClient) -> None:
    host.put("/api/workflows/tidy", json={"content": _WF})
    host.put("/api/workflows/scripts/steps/tidy/a.R", json={"content": "1\n"})
    host.put("/api/workflows/scripts/steps/tidy/a.R", json={"content": "2\n"})
    got = host.get("/api/workflows/tidy/versions/2").json()
    assert got["files"][0]["path"] == "a.R" and got["files"][0]["text"] == "1\n"
    newest = host.get("/api/workflows/tidy/versions/3").json()
    assert newest["files"][0]["text"] == "2\n"
    assert host.get("/api/workflows/tidy/versions/9").status_code == 404


def test_on_and_off_are_changes_not_versions(host: TestClient) -> None:
    host.put("/api/workflows/tidy", json={"content": _WF})
    on = host.patch("/api/workflows/tidy", json={"enabled": True, "base_version": 1})
    assert on.status_code == 200, on.text
    history = host.get("/api/workflows/tidy/history").json()
    assert history["newest"] == 1 and history["enabled"] is True
    assert any(c["kind"] == "on" for c in history["changes"])


def test_the_running_version_and_its_files_cannot_be_withdrawn(ctx) -> None:
    lib = ctx.library_svc
    script = LibraryItemDTO.of(SCRIPT, "steps/tidy/a.R", "1\n")
    lib.accept(None, [script, LibraryItemDTO.of(WORKFLOW, "tidy", _WF)])
    lib.adopt("tidy", None)
    with pytest.raises(ValidationError, match="the one that runs"):
        lib.withdraw(None, WORKFLOW, "tidy", 1)
    with pytest.raises(ValidationError):
        lib.withdraw(None, SCRIPT, "steps/tidy/a.R", 1)


def test_pruning_keeps_the_running_version(ctx, monkeypatch) -> None:
    from civex.services import library_service

    monkeypatch.setattr(library_service, "KEEP_EDITED", 2)
    lib = ctx.library_svc
    lib.accept(None, [LibraryItemDTO.of(WORKFLOW, "tidy", _WF)])
    lib.adopt("tidy", None)
    for n in range(4):
        lib.accept(
            None, [LibraryItemDTO.of(WORKFLOW, "tidy", _WF + f"# {n}\n")], latest=True
        )
    assert lib.running("tidy")["version"] == 1
    assert lib.item(WORKFLOW, "tidy", 1).version == 1
