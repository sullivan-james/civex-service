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
WF = "format: 2\nname: w\ntriggers: {record_created: {schema: doc}}\nsteps:\n  - id: s\n    run: python a.py\n"


class TrialHost:
    """A host that makes runs and tries workflows."""

    def __init__(self) -> None:
        self.asked: list[TrialRequest] = []
        self.cancelled: list[str] = []
        self.refuse: str | None = None
        self.status = "running"
        # What `get_trial` answers for the record, instead of the default.
        self.answer: HostTrialRecord | None = None

    def _run(self, status: str | None = None) -> HostRun:
        return HostRun(
            id="t1",
            workflow="w",
            status=status or self.status,
            trigger="trial",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            stage=getattr(self, "stage", None),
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
        if self.answer is not None:
            return HostTrial(self._run(), [self.answer])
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
        return HostTrial(self._run(), records, live=getattr(self, "live", None))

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
    edited = WF.replace("name: w", "format: 2\nname: w\ndescription: edited")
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


def _change(rid: str, n_fields: int, **extra) -> dict:
    return {
        "record_id": rid,
        "schema_name": "doc",
        "name": rid,
        "action": "updated",
        "fields": [
            {
                "field": f"f{i}",
                "label": f"F{i}",
                "dtype": "string",
                "before": "a",
                "after": "b" * 5000,
            }
            for i in range(n_fields)
        ],
        **extra,
    }


def test_what_a_host_sends_is_held_to_the_limits_of_a_local_trial(setup) -> None:
    c, hook, ids, _ = setup
    c.post("/api/workflows/trials", json={"content": WF, "record_ids": [ids[0]]})
    big = "data:image/png;base64," + "A" * 400_000
    hook.answer = HostTrialRecord(
        record_id=ids[0],
        name="Rec",
        # the tried record is last: it still leads
        changes=[_change(f"other{i}", 1) for i in range(60)]
        + [
            _change(
                ids[0],
                150,
                previews={
                    "a": {"kind": "text", "text": "x" * 9000},
                    "b": {"kind": "image", "data_url": big},
                    "c": {
                        "kind": "image",
                        "data_url": "data:image/svg+xml;base64,AAAA",
                    },
                    "d": {"kind": "image", "data_url": "data:image/png;base64,AAAA"},
                },
            )
        ],
        more_changes=3,
        steps=[
            {
                "step_id": "s",
                "status": "success",
                "outputs": {
                    "log": [f"line {i}" for i in range(5000)],
                    "warnings": [{"level": "warn", "message": "m"}] * 500,
                    "environment": {"where": "the host"},
                },
            }
        ],
        log="y" * 300_000,
    )
    (t,) = c.get("/api/workflows/trials/t1").json()["trials"]
    res = t["result"]
    assert len(res["changes"]) == 50 and res["changes"][0]["record_id"] == ids[0]
    assert res["more_changes"] == 3 + 11
    first = res["changes"][0]
    assert len(first["fields"]) == 100 and first["more_fields"] == 50
    assert first["fields"][0]["clipped"] and len(first["fields"][0]["after"]) == 2000
    # only a small text file and a small raster image are previewed
    assert set(first["previews"]) == {"a", "d"}
    assert len(first["previews"]["a"]["text"]) == 4096
    out = res["steps"][0]["outputs"]
    assert out["log"][-1] == "line 4999" and len(out["log"]) == 1000
    assert len(out["warnings"]) == 200 and out["environment"] == {"where": "the host"}
    assert len(res["log"]) == 200_000


def test_a_made_up_record_goes_to_the_host_with_the_trial(setup) -> None:
    import uuid

    c, hook, ids, _ = setup
    made = {
        "id": str(uuid.uuid4()),
        "collection": "study",
        "schema_name": "doc",
        "data": {},
    }
    r = c.post("/api/workflows/trials", json={"content": WF, "made_up": made})
    assert r.status_code == 202, r.text
    (asked,) = hook.asked
    assert asked.record_ids == (made["id"],)
    assert asked.made_up == {**made, "parent_record_id": None}
    taken = {**made, "id": ids[0]}
    r = c.post("/api/workflows/trials", json={"content": WF, "made_up": taken})
    assert r.status_code == 422


WF_FILES = (
    "format: 2\nname: w\ntriggers: {record_created: {schema: doc}}\ninputs:\n  scans: {type: files}\n"
    "steps:\n  - id: s\n    run: python a.py\n"
)


def test_files_go_to_the_host_stored_first(setup) -> None:
    """A host takes files with a trial as files already stored: the start
    files by reference, and a made-up record's file values the same way."""
    import uuid

    c, hook, ids, _ = setup
    ref = c.put("/api/files/stream?filename=scan.txt", content=b"scan bytes").json()
    r = c.post(
        "/api/workflows/trials",
        json={"content": WF_FILES, "record_ids": [ids[0]], "inputs": {"scans": [ref]}},
    )
    assert r.status_code == 202, r.text
    assert hook.asked[0].inputs == {"__input__": {"scans": [ref]}}

    # Values asked for at start go with the files, under the same name space.
    asks = WF_FILES.replace("{type: files}\n", "{type: files}\n  n: {type: value}\n")
    r = c.post(
        "/api/workflows/trials",
        json={
            "content": asks,
            "record_ids": [ids[0]],
            "inputs": {"scans": [ref]},
            "values": {"n": 2},
        },
    )
    assert r.status_code == 202, r.text
    assert hook.asked[-1].inputs == {"__input__": {"scans": [ref], "n": 2}}
    hook.asked.pop()

    made = {
        "id": str(uuid.uuid4()),
        "collection": "study",
        "schema_name": "doc",
        "data": {"scan": ref},
    }
    r = c.post("/api/workflows/trials", json={"content": WF, "made_up": made})
    assert r.status_code == 202, r.text
    assert hook.asked[1].made_up["data"] == {"scan": ref}


def test_a_file_that_isnt_here_or_isnt_asked_for_is_refused(setup) -> None:
    import uuid

    c, hook, ids, _ = setup
    gone = {"sha256": "0" * 64, "filename": "x", "size": 1, "volume": "default"}
    for body in (
        {"content": WF_FILES, "record_ids": [ids[0]], "inputs": {"scans": [gone]}},
        {"content": WF, "record_ids": [ids[0]], "inputs": {"scans": []}},
        {
            "content": WF,
            "made_up": {
                "id": str(uuid.uuid4()),
                "collection": "study",
                "schema_name": "doc",
                "data": {"scan": gone},
            },
        },
    ):
        r = c.post("/api/workflows/trials", json=body)
        assert r.status_code == 422, r.text
    assert hook.asked == []


def test_a_made_up_record_is_the_testers_so_their_own_rights_are_asked(
    setup, project_dir: Path
) -> None:
    """The record is made up by the person testing, not by the workflow: they
    must be able to add one there (and files, when it carries any)."""
    import uuid

    from civex.domain.permissions import EDIT_WORKFLOWS, WRITE_RECORDS

    c, hook, _, _ = setup
    ref = c.put("/api/files/stream?filename=scan.txt", content=b"scan bytes").json()

    def made(**data):
        return {
            "id": str(uuid.uuid4()),
            "collection": "study",
            "schema_name": "doc",
            "data": data,
        }

    reader = _client(project_dir, hook, Permissions.of(READ, EDIT_WORKFLOWS))
    r = reader.post("/api/workflows/trials", json={"content": WF, "made_up": made()})
    assert r.status_code == 403
    assert r.json()["detail"] == (
        "You can't add Docs here, so you can't make one up to test on."
    )
    writer = _client(
        project_dir, hook, Permissions.of(READ, EDIT_WORKFLOWS, WRITE_RECORDS)
    )
    r = writer.post(
        "/api/workflows/trials", json={"content": WF, "made_up": made(scan=ref)}
    )
    assert r.status_code == 403
    r = writer.post("/api/workflows/trials", json={"content": WF, "made_up": made()})
    assert r.status_code == 202, r.text


def test_while_it_runs_the_host_says_how_far_each_step_has_got(setup) -> None:
    c, hook, ids, _ = setup
    c.post("/api/workflows/trials", json={"content": WF, "record_ids": [ids[0]]})
    hook.live = {
        "record_id": ids[0],
        "steps": [
            {"id": "read", "state": "done", "seconds": 0.2, "log": []},
            {
                "id": "code",
                "state": "running",
                "started": 1.0,
                "log": [f"line {n}" for n in range(100)],
            },
            {"id": "save", "state": "nonsense"},
        ],
    }
    got = c.get("/api/workflows/trials/t1").json()["live"]
    assert got["record_id"] == ids[0]
    assert [(s["id"], s["state"]) for s in got["steps"]] == [
        ("read", "done"),
        ("code", "running"),
        ("save", "waiting"),
    ]
    assert len(got["steps"][1]["log"]) == 40 and got["steps"][1]["seconds"] > 0
    hook.status = "completed"
    assert c.get("/api/workflows/trials/t1").json()["live"] is None


def test_before_it_starts_the_host_says_where_it_waits(setup) -> None:
    c, hook, ids, _ = setup
    hook.stage = "queued"
    started = c.post(
        "/api/workflows/trials", json={"content": WF, "record_ids": [ids[0]]}
    ).json()
    assert started["stage"] == "queued"
    hook.stage = "waiting_for_runner"
    got = c.get("/api/workflows/trials/t1").json()
    assert got["stage"] == "waiting_for_runner" and got["live"] is None
    hook.stage = "somewhere else"
    assert c.get("/api/workflows/trials/t1").json()["stage"] is None
