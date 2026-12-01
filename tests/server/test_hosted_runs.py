"""A host that makes workflow runs itself (`Project.hosted_runs`): civex's run
routes and runs list hand over to it, and are unchanged without it."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.domain import features as f
from civex.domain.exceptions import ValidationError
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.hosted_runs import HostRun, HostRunDetail, RunRequest

HOSTED = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})
WF = "name: w\nrecord_schema: doc\nsteps:\n  - id: s\n    run:\n      script: steps/a.py\n"


class FakeHost:
    def __init__(self) -> None:
        self.asked: list[RunRequest] = []
        self.refuse: str | None = None

    def _run(self, n: int = 1) -> HostRun:
        return HostRun(
            id="r1",
            workflow="w",
            status="pending",
            record_count=n,
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            url="https://host.example/runs/r1",
        )

    def submit(self, request: RunRequest) -> HostRun:
        if self.refuse:
            raise ValidationError(self.refuse)
        self.asked.append(request)
        return self._run(len(request.record_ids))

    def list_runs(self, workflow: str | None, limit: int) -> list[HostRun]:
        return [self._run()]

    def get_run(self, run_id: str) -> HostRunDetail | None:
        return (
            HostRunDetail(self._run(), ["line one", "line two"])
            if run_id == "r1"
            else None
        )


def _client(project_dir: Path, hook, features=HOSTED) -> TestClient:
    app = create_app(features=features)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)),
        features=features,
        hosted_runs=hook,
        actor="ann",
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def setup(project_dir: Path):
    hook = FakeHost()
    c = _client(project_dir, hook)
    c.post("/api/schemas", json={"name": "doc", "description": None})
    c.post("/api/collections", json={"name": "study", "description": None})
    ids = [
        c.post(
            "/api/collections/study/records", json={"schema_name": "doc", "data": {}}
        ).json()["id"]
        for _ in range(2)
    ]
    assert c.put("/api/workflows/w", json={"content": WF}).status_code == 200
    return c, hook, ids


def test_run_hands_over_and_answers_202_with_the_ref(setup) -> None:
    c, hook, ids = setup
    r = c.post("/api/workflows/w/run", json={"record_id": ids[0], "inputs": {"a": 1}})
    assert r.status_code == 202, r.text
    assert r.json() == {
        "id": "r1",
        "workflow": "w",
        "status": "pending",
        "url": "https://host.example/runs/r1",
        "record_count": 1,
    }
    assert hook.asked == [RunRequest("w", (ids[0],), {"a": 1}, "ann")]


def test_run_many_hands_over_one_run_and_skips_missing(setup) -> None:
    c, hook, ids = setup
    r = c.post("/api/workflows/w/run-many", json={"record_ids": [*ids, "nope"]})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["hosted"]["url"] == "https://host.example/runs/r1"
    assert body["started"] == [] and len(body["skipped"]) == 1
    assert hook.asked[0].record_ids == tuple(ids)


def test_the_host_can_refuse(setup) -> None:
    c, hook, ids = setup
    hook.refuse = "Only server workflows run here."
    r = c.post("/api/workflows/w/run", json={"record_id": ids[0]})
    assert r.status_code == 422
    assert "Only server workflows" in r.text


def test_runs_list_and_detail_come_from_the_host(setup) -> None:
    c, _, _ = setup
    runs = c.get("/api/runs").json()
    assert runs[0]["id"] == "r1" and runs[0]["url"] == "https://host.example/runs/r1"
    assert runs[0]["batch_size"] == 1
    assert c.get("/api/runs/r1").json()["log"] == "line one\nline two"
    assert c.get("/api/runs/zz").status_code == 404


def test_progress_fields_pass_through_and_default_to_none(setup) -> None:
    c, host, _ = setup
    assert c.get("/api/runs").json()[0]["total"] is None
    base = host._run()
    live = dataclasses.replace(
        base, status="running", step="s", done=2, total=5, steps_done=1, steps_total=3
    )
    host.list_runs = lambda workflow, limit: [live]
    got = c.get("/api/runs").json()[0]
    assert (got["step"], got["done"], got["total"]) == ("s", 2, 5)
    assert (got["steps_done"], got["steps_total"]) == (1, 3)


def test_without_the_hook_runs_are_unchanged(project_dir: Path) -> None:
    c = _client(project_dir, FakeHost(), HOSTED - {f.HOSTED_RUNS})
    r = c.post("/api/workflows/w/run", json={"record_id": "x"})
    assert r.status_code == 501
    assert (
        c.post("/api/workflows/w/run-many", json={"record_ids": ["x"]}).status_code
        == 501
    )


def test_tests_routes_stay_local_only(setup) -> None:
    c, _, _ = setup
    assert c.post("/api/workflows/w/tests/run").status_code == 501
