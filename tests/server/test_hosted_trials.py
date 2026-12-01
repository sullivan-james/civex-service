"""Try where the host runs the workflow: civex asks the host for a trial and
the page polls it; locally Try is unchanged."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.domain import features as f
from civex.domain.exceptions import ValidationError
from civex.domain.permissions import READ, Permissions
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.hosted_runs import (
    HostRun,
    HostTrial,
    HostTrialRecord,
    TrialRequest,
)

HOSTED = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})
WF = "name: w\nrecord_schema: doc\nsteps:\n  - id: s\n    run: {command: python a.py, image: img:1}\n"


class TrialHost:
    """A host that makes runs and tries workflows."""

    def __init__(self) -> None:
        self.asked: list[TrialRequest] = []
        self.cancelled: list[str] = []
        self.refuse: str | None = None
        self.status = "running"

    def _run(self, status: str | None = None) -> HostRun:
        return HostRun(
            id="t1",
            workflow="w",
            status=status or self.status,
            trigger="trial",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    def submit(self, request):  # noqa: ANN001, ANN201
        raise AssertionError("a trial is not a run")

    def list_runs(self, workflow, limit):  # noqa: ANN001, ANN201
        return []

    def get_run(self, run_id):  # noqa: ANN001, ANN201
        return None

    def start_trial(self, request: TrialRequest) -> HostRun:
        if self.refuse:
            raise ValidationError(self.refuse)
        self.asked.append(request)
        return self._run("pending")

    def get_trial(self, trial_id: str) -> HostTrial | None:
        if trial_id != "t1":
            return None
        records = (
            [
                HostTrialRecord(
                    record_id=self.asked[0].record_ids[0],
                    name="Rec",
                    steps=[{"id": "s", "status": "completed"}],
                    changes=[
                        {
                            "record_id": self.asked[0].record_ids[0],
                            "schema_name": "doc",
                            "name": "Rec",
                            "action": "updated",
                            "fields": [
                                {
                                    "field": "title",
                                    "label": "Title",
                                    "dtype": "string",
                                    "before": "a",
                                    "after": "b",
                                }
                            ],
                        }
                    ],
                    would_start={"other": 1},
                    log="hello",
                )
            ]
            if self.asked
            else []
        )
        return HostTrial(self._run(), records)

    def cancel_trial(self, trial_id: str) -> None:
        self.cancelled.append(trial_id)


class RunsOnly:
    """A host that makes runs but does not try workflows."""

    def submit(self, request):  # noqa: ANN001, ANN201
        raise AssertionError

    def list_runs(self, workflow, limit):  # noqa: ANN001, ANN201
        return []

    def get_run(self, run_id):  # noqa: ANN001, ANN201
        return None


def _client(project_dir: Path, hook, permissions: Permissions | None = None):
    app = create_app(features=HOSTED)
    base = Project.local(load_config_at(project_dir))
    app.state.project_resolver = lambda request: dataclasses.replace(
        base,
        features=HOSTED,
        hosted_runs=hook,
        actor="ann",
        **({"permissions": permissions} if permissions is not None else {}),
    )
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def setup(project_dir: Path):
    hook = TrialHost()
    c = _client(project_dir, hook)
    c.post("/api/schemas", json={"name": "doc", "description": None})
    c.post("/api/schemas", json={"name": "other", "description": None})
    c.post("/api/collections", json={"name": "study", "description": None})
    ids = [
        c.post(
            "/api/collections/study/records", json={"schema_name": "doc", "data": {}}
        ).json()["id"]
        for _ in range(2)
    ]
    wrong = c.post(
        "/api/collections/study/records", json={"schema_name": "other", "data": {}}
    ).json()["id"]
    assert c.put("/api/workflows/w", json={"content": WF}).status_code == 200
    return c, hook, ids, wrong


def test_try_hands_the_unsaved_workflow_to_the_host_and_answers_at_once(setup) -> None:
    c, hook, ids, wrong = setup
    edited = WF.replace("name: w", "name: w\ndescription: edited")
    r = c.post(
        "/api/workflows/trials",
        json={
            "content": edited,
            "record_ids": [ids[0], wrong, "nope"],
            "scripts": {"steps/a.py": "print(1)"},
        },
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["id"] == "t1" and body["status"] == "pending"
    # records it can't be tried on are answered here, the rest go to the host
    problems = {t["record_id"]: t["problem"] for t in body["trials"]}
    assert set(problems) == {wrong, "nope"} and all(problems.values())
    (asked,) = hook.asked
    assert asked.content == edited and asked.workflow == "w"
    assert asked.record_ids == (ids[0],)
    assert asked.scripts == {"steps/a.py": "print(1)"} and asked.actor == "ann"


def test_polling_shows_status_and_what_it_would_change(setup) -> None:
    c, hook, ids, _ = setup
    assert (
        c.post(
            "/api/workflows/trials", json={"content": WF, "record_ids": [ids[0]]}
        ).status_code
        == 202
    )
    got = c.get("/api/workflows/trials/t1").json()
    assert got["status"] == "running"
    (t,) = got["trials"]
    assert t["result"]["ok"] and t["result"]["would_start"] == {"other": 1}
    assert t["result"]["changes"][0]["fields"][0]["after"] == "b"
    assert t["result"]["steps"][0]["id"] == "s" and t["result"]["log"] == "hello"
    hook.status = "completed"
    assert c.get("/api/workflows/trials/t1").json()["status"] == "completed"
    assert c.get("/api/workflows/trials/zz").status_code == 404


def test_no_record_to_try_on_starts_nothing(setup) -> None:
    c, hook, _, wrong = setup
    r = c.post("/api/workflows/trials", json={"content": WF, "record_ids": [wrong]})
    assert r.status_code == 202
    assert r.json()["id"] == "" and r.json()["status"] == "completed"
    assert hook.asked == []


def test_no_records_named_takes_the_latest_of_the_kind(setup) -> None:
    c, hook, ids, _ = setup
    r = c.post("/api/workflows/trials", json={"content": WF, "sample": 2})
    assert r.status_code == 202 and r.json()["sampled"] is True
    assert set(hook.asked[0].record_ids) == set(ids)


def test_the_host_can_refuse_and_a_bad_workflow_is_422(setup) -> None:
    c, hook, ids, _ = setup
    hook.refuse = "Too many trials."
    r = c.post("/api/workflows/trials", json={"content": WF, "record_ids": [ids[0]]})
    assert r.status_code == 422 and "Too many trials" in r.text
    r = c.post("/api/workflows/trials", json={"content": "name: [", "record_ids": ids})
    assert r.status_code == 422


def test_cancel_goes_to_the_host(setup) -> None:
    c, hook, _, _ = setup
    assert c.delete("/api/workflows/trials/t1").status_code == 204
    assert hook.cancelled == ["t1"]


def test_trying_needs_edit_workflows(project_dir: Path) -> None:
    c = _client(project_dir, TrialHost(), Permissions.of(READ))
    body = {"content": WF, "record_ids": ["x"]}
    assert c.post("/api/workflows/trials", json=body).status_code == 403
    assert c.get("/api/workflows/trials/t1").status_code == 403
    assert c.delete("/api/workflows/trials/t1").status_code == 403


def test_a_host_that_does_not_try_answers_501(project_dir: Path) -> None:
    c = _client(project_dir, RunsOnly())
    r = c.post("/api/workflows/trials", json={"content": WF, "record_ids": ["x"]})
    assert r.status_code == 501
    assert c.get("/api/workflows/trials/t1").status_code == 501


def test_without_hosted_runs_there_are_no_trial_routes(project_dir: Path) -> None:
    app = create_app(features=HOSTED - {f.HOSTED_RUNS})
    base = Project.local(load_config_at(project_dir))
    app.state.project_resolver = lambda request: dataclasses.replace(
        base, features=HOSTED - {f.HOSTED_RUNS}
    )
    d = TestClient(app, raise_server_exceptions=False)
    assert d.post("/api/workflows/trials", json={"content": WF}).status_code == 501
