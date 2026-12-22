"""A host that makes workflow runs itself (`Project.hosted_runs`): civex's run
routes and runs list hand over to it, and are unchanged without it."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.domain import features as f
from civex.domain.exceptions import ValidationError
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.hosted_runs import (
    HostFailedRecord,
    HostRun,
    HostRunDetail,
    HostStep,
    HostWarning,
    RerunOptions,
    RunRequest,
)

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


HOSTED = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})
WF = "name: w\nrecord_schema: doc\nsteps:\n  - id: s\n    run: echo ok\n"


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
    r = c.post("/api/workflows/w/run", json={"record_id": ids[0]})
    assert r.status_code == 202, r.text
    assert r.json() == {
        "id": "r1",
        "workflow": "w",
        "status": "pending",
        "url": "https://host.example/runs/r1",
        "record_count": 1,
    }
    assert hook.asked == [RunRequest("w", (ids[0],), {}, "ann")]


def test_the_values_it_asks_for_reach_the_host_checked(setup) -> None:
    c, hook, ids = setup
    asks = WF.replace("steps:", "inputs:\n  n: {type: value, default: 3}\nsteps:")
    assert c.put("/api/workflows/w", json={"content": asks}).status_code == 200
    r = c.post("/api/workflows/w/run", json={"record_id": ids[0], "values": {"n": 7}})
    assert r.status_code == 202, r.text
    r = c.post(
        "/api/workflows/w/run-many", json={"record_ids": ids, "values": {"n": 8}}
    )
    assert r.status_code == 202, r.text
    assert [a.inputs for a in hook.asked] == [
        {"__input__": {"n": 7}},
        {"__input__": {"n": 8}},
    ]
    # Not one it asks for, or not a plain value: refused, nothing handed over.
    for body in (
        {"record_id": ids[0], "values": {"m": 1}},
        {"record_id": ids[0], "inputs": {"a": 1}, "values": {"n": {"x": 1}}},
    ):
        assert c.post("/api/workflows/w/run", json=body).status_code == 422
    assert len(hook.asked) == 2


def test_run_many_hands_over_one_run_and_skips_missing(setup) -> None:
    c, hook, ids = setup
    r = c.post("/api/workflows/w/run-many", json={"record_ids": [*ids, "nope"]})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["hosted"]["url"] == "https://host.example/runs/r1"
    assert body["started"] == [] and len(body["skipped"]) == 1
    assert hook.asked[0].record_ids == tuple(ids)


def test_run_many_on_a_filter_hands_the_host_the_ids_in_runs_of_the_limit(
    setup, monkeypatch
) -> None:
    from civex.workflows import selection

    c, hook, ids = setup
    r = c.post("/api/workflows/w/run-many", json={"schema_name": "doc"})
    assert r.status_code == 202, r.text
    assert r.json()["records"] == 2 and r.json()["runs"] == 1
    assert sorted(hook.asked[0].record_ids) == sorted(ids)

    hook.asked.clear()
    monkeypatch.setattr(selection, "MAX_RUN_RECORDS", 1)
    r = c.post("/api/workflows/w/run-many", json={"schema_name": "doc"})
    assert r.json()["runs"] == 2 and r.json()["hosted"]["id"] == "r1"
    assert [len(a.record_ids) for a in hook.asked] == [1, 1]


def test_a_run_named_by_its_file_reaches_the_host_by_its_name(setup) -> None:
    c, hook, ids = setup
    content = WF.replace("name: w", "name: Shown name")
    assert c.put("/api/workflows/by-file", json={"content": content}).status_code == 200
    assert (
        c.post("/api/workflows/by-file/run", json={"record_id": ids[0]}).status_code
        == 202
    )
    r = c.post("/api/workflows/by-file/run-many", json={"record_ids": ids})
    assert r.status_code == 202, r.text
    assert [a.workflow for a in hook.asked] == ["Shown name", "Shown name"]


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


# -- what a host adds to its runs: counts, steps, failed records, stop and run again --


class FullHost(FakeHost):
    """A host that also stops runs and runs them again."""

    def __init__(self) -> None:
        super().__init__()
        self.cancelled: list[str] = []
        self.reruns: list[tuple[str, RerunOptions]] = []

    def get_run(self, run_id: str) -> HostRunDetail | None:
        if run_id != "r1":
            return None
        run = dataclasses.replace(self._run(), counts={"records": 3, "changed": 1})
        return HostRunDetail(
            run,
            ["line"],
            can_cancel=True,
            can_rerun=True,
            rerun_options=("only_failed", "fresh"),
            steps=[
                HostStep(
                    "fit",
                    "completed",
                    2.5,
                    log=["epoch 1", "epoch 2"],
                    setup_log=["Collecting numpy"],
                    notes=["cache restored"],
                    environment={"where": "image", "digest": "py@sha256:ab"},
                ),
                HostStep("plot", "pending"),
            ],
            failed_records=[HostFailedRecord("rec1", "bad wav")],
        )

    def cancel(self, run_id: str) -> HostRun:
        self.cancelled.append(run_id)
        return dataclasses.replace(self._run(), status="cancelled")

    def rerun(self, run_id: str, options: RerunOptions) -> HostRun:
        if options.fresh and options.only_failed:
            raise ValidationError("Not both at once.")
        self.reruns.append((run_id, options))
        return dataclasses.replace(self._run(), id="r2")


def test_a_run_carries_counts_steps_failed_records_and_what_may_be_done(
    project_dir: Path,
) -> None:
    c = _client(project_dir, FullHost())
    got = c.get("/api/runs/r1").json()
    assert got["counts"] == {"records": 3, "changed": 1}
    assert got["records_touched"] == 1
    assert [s["step_id"] for s in got["steps"]] == ["fit", "plot"]
    assert got["steps"][0]["status"] == "completed" and got["steps_run"] == 1
    assert got["steps"][0]["log"] == ["epoch 1", "epoch 2"]
    # What the runner did and the setup printed, for the setup.
    assert got["steps"][0]["notes"] == ["cache restored"]
    assert got["steps"][0]["setup_log"] == ["Collecting numpy"]
    assert got["steps"][0]["environment"] == {
        "where": "image",
        "digest": "py@sha256:ab",
    }
    assert got["steps"][1]["environment"] == {}
    assert got["steps"][1]["log"] == [] and got["steps"][1]["notes"] == []
    assert got["failed_records"] == [{"record_id": "rec1", "error": "bad wav"}]
    assert got["can_cancel"] and got["can_rerun"]
    assert got["rerun_options"] == ["only_failed", "fresh"]


def test_a_plain_host_run_has_none_of_it(setup) -> None:
    c, _, _ = setup
    got = c.get("/api/runs/r1").json()
    assert got["counts"] == {} and got["steps"] is None
    assert got["failed_records"] is None and got["rerun_options"] == []
    assert got["can_cancel"] is False and got["can_rerun"] is False


def test_cancel_and_rerun_go_to_the_host(project_dir: Path) -> None:
    host = FullHost()
    c = _client(project_dir, host)
    assert c.post("/api/runs/r1/cancel").json()["status"] == "cancelled"
    assert host.cancelled == ["r1"]
    r = c.post("/api/runs/r1/rerun", json={"only_failed": True})
    assert r.status_code == 202 and r.json()["id"] == "r2"
    assert host.reruns[0][1] == RerunOptions(only_failed=True, fresh=False, actor="ann")
    c.post("/api/runs/r1/rerun", json={"fresh": True})
    assert host.reruns[1][1].fresh is True
    c.post("/api/runs/r1/rerun")  # no body: a plain rerun
    assert host.reruns[2][1] == RerunOptions(actor="ann")
    refused = c.post("/api/runs/r1/rerun", json={"fresh": True, "only_failed": True})
    assert refused.status_code == 422 and "Not both" in refused.text


def test_a_host_without_cancel_or_rerun_answers_501(setup) -> None:
    c, _, _ = setup
    assert c.post("/api/runs/r1/cancel").status_code == 501
    assert c.post("/api/runs/r1/rerun", json={}).status_code == 501


# -- a record's runs, read on a host (no local workflows) --


def _finished_job_touching_a_record(log: str):
    from civex.config import load_config
    from civex.context import build_local_context

    ctx = build_local_context(load_config())
    try:
        rec = ctx.record_svc.add("study", "doc", {})
        job = ctx.job_svc.enqueue_manual("w", rec)
        ctx.commit()
        ctx.job_svc.mark_completed(
            job.id,
            log=log,
            step_executions=[
                {
                    "step_id": "s",
                    "plugin": "p",
                    "status": "completed",
                    "inputs": {"secret": "data"},
                    "outputs": {},
                }
            ],
            affected_records=[
                {
                    "record_id": str(rec.id),
                    "schema_name": "doc",
                    "natural_name": None,
                    "action": "updated",
                }
            ],
        )
        ctx.commit()
        return str(job.id), str(rec.id)
    finally:
        ctx.close()


def test_jobs_can_be_read_on_a_host_without_their_log_or_step_detail(setup) -> None:
    c, _, _ = setup
    job_id, rec_id = _finished_job_touching_a_record("record contents here")
    listed = c.get("/api/jobs", params={"affected_record_id": rec_id}).json()
    assert [j["id"] for j in listed] == [job_id]
    assert listed[0]["affected_records"][0]["record_id"] == rec_id
    one = c.get(f"/api/jobs/{job_id}").json()
    assert one["log"] is None and one["step_executions"] is None
    assert one["trigger_detail"] is None
    assert "record contents here" not in c.get("/api/jobs").text
    assert c.get("/api/jobs/count").json()["total"] == 1
    assert c.get("/api/jobs/filter-fields").status_code == 200
    assert c.get("/api/jobs/failure-groups").status_code == 200


def test_changing_jobs_stays_local_only_on_a_host(setup) -> None:
    c, _, _ = setup
    job_id, _ = _finished_job_touching_a_record("x")
    for method, path in (
        ("post", f"/api/jobs/{job_id}/cancel"),
        ("post", f"/api/jobs/{job_id}/rerun"),
        ("post", "/api/jobs/drain"),
        ("post", "/api/jobs/delete"),
        ("delete", f"/api/jobs/{job_id}"),
        ("get", f"/api/jobs/{job_id}/artifacts"),
    ):
        assert getattr(c, method)(path).status_code in (404, 405, 501), path
    assert c.post("/api/automation/stop").status_code in (404, 405, 501)


def test_a_local_project_still_sees_its_whole_job(project_dir: Path) -> None:
    c = _client(project_dir, None, f.LOCAL_FEATURES)
    c.post("/api/schemas", json={"name": "doc", "description": None})
    c.post("/api/collections", json={"name": "study", "description": None})
    job_id, _ = _finished_job_touching_a_record("local log")
    one = c.get(f"/api/jobs/{job_id}").json()
    assert one["log"] == "local log" and one["step_executions"]


def test_a_host_with_read_limited_collections_cannot_read_jobs(setup) -> None:
    # (`reads_whole_project`: the routes name records of every collection)
    from civex.domain.permissions import Permissions

    c, _, _ = setup
    app = c.app
    resolver = app.state.project_resolver
    app.state.project_resolver = lambda request: dataclasses.replace(
        resolver(request),
        permissions=Permissions.of("read", read_collections=[uuid.uuid4()]),
    )
    assert c.get("/api/jobs").status_code == 403


class WarnHost(FakeHost):
    def __init__(self, n: int = 2) -> None:
        super().__init__()
        self.n = n

    def _run(self, n: int = 1) -> HostRun:
        return dataclasses.replace(
            super()._run(n), status="completed", warning_count=self.n
        )

    def get_run(self, run_id: str) -> HostRunDetail | None:
        return HostRunDetail(
            self._run(),
            warnings=[HostWarning(f"w{i}", "rec1", "check") for i in range(150)],
        )


def test_a_host_run_with_warnings_is_completed_with_warnings(project_dir: Path) -> None:
    c = _client(project_dir, WarnHost())
    row = c.get("/api/runs").json()[0]
    assert row["warning_count"] == 2 and row["outcome"] == "completed_with_warnings"
    got = c.get("/api/runs/r1").json()
    assert len(got["warnings"]) == 100 and got["warning_count"] == 2
    assert got["warnings"][0] == {
        "level": "warn",
        "step": "check",
        "message": "w0",
        "record": "rec1",
    }


def test_a_host_run_without_warnings_is_unchanged(setup) -> None:
    c, _, _ = setup
    got = c.get("/api/runs/r1").json()
    assert got["warning_count"] == 0 and got["warnings"] is None
    assert got["outcome"] == got["status"]


class StoppingHost(FakeHost):
    def __init__(self) -> None:
        super().__init__()
        self.held = {"w": "Stopped after 5 failures"}

    def stopped(self) -> dict[str, str]:
        return dict(self.held)

    def start_again(self, workflow: str) -> None:
        self.held.pop(workflow, None)


def test_a_workflow_the_host_stopped_says_so_and_can_start_again(
    project_dir: Path,
) -> None:
    hook = StoppingHost()
    c = _client(project_dir, hook)
    assert c.put("/api/workflows/w", json={"content": WF}).status_code == 200
    assert c.get("/api/workflows").json()[0]["stopped"] == "Stopped after 5 failures"
    assert c.post("/api/workflows/w/start-again").status_code == 204
    assert c.get("/api/workflows").json()[0]["stopped"] is None
    assert c.post("/api/workflows/nope/start-again").status_code == 404


def test_a_host_that_never_stops_one_says_nothing(setup) -> None:
    c, _, _ = setup
    assert c.get("/api/workflows").json()[0]["stopped"] is None
    assert c.post("/api/workflows/w/start-again").status_code == 501


def test_trying_in_this_process_is_refused_where_the_host_runs_workflows(
    setup,
) -> None:
    c, _, ids = setup
    body = {"content": WF, "record_ids": ids[:1]}
    assert c.post("/api/workflows/try-many", json=body).status_code == 501
    assert (
        c.post(
            "/api/workflows/try", json={"content": WF, "record_id": ids[0]}
        ).status_code
        == 501
    )


def test_where_a_live_run_stands_and_whose_it_is_pass_through(setup) -> None:
    """`stage`, `mine`, `failed` and the chunk counts are the host's to give; a
    stage civex does not know is left out."""
    c, host, _ = setup
    got = c.get("/api/runs").json()[0]
    assert got["stage"] is None and got["mine"] is None and got["failed"] is None
    base = host._run()
    host.list_runs = lambda workflow, limit: [  # type: ignore[method-assign]
        dataclasses.replace(
            base,
            stage="preparing",
            mine=True,
            failed=2,
            chunks_done=1,
            chunks_total=5,
        ),
        dataclasses.replace(base, id="r2", stage="warming up", mine=False),
    ]
    one, two = c.get("/api/runs").json()
    assert (one["stage"], one["mine"], one["failed"]) == ("preparing", True, 2)
    assert (one["chunks_done"], one["chunks_total"]) == (1, 5)
    assert two["stage"] is None and two["mine"] is False


def test_a_runs_files_reach_the_host_stored_first(setup) -> None:
    """A host's run takes its files as a trial does: already stored, named in
    `inputs`; files sent with the run itself are refused with how to do it."""
    c, hook, ids = setup
    asks = WF.replace("steps:", "inputs:\n  scans: {type: files}\nsteps:")
    assert c.put("/api/workflows/w", json={"content": asks}).status_code == 200
    ref = c.put("/api/files/stream?filename=scan.txt", content=b"scan bytes").json()
    r = c.post(
        "/api/workflows/w/run", json={"record_id": ids[0], "inputs": {"scans": [ref]}}
    )
    assert r.status_code == 202, r.text
    assert hook.asked[-1].inputs == {"__input__": {"scans": [ref]}}

    gone = {**ref, "sha256": "0" * 64}
    for inputs in ({"scans": [gone]}, {"other": [ref]}, {"scans": "x"}):
        r = c.post("/api/workflows/w/run", json={"record_id": ids[0], "inputs": inputs})
        assert r.status_code == 422, r.text
    r = c.post(
        "/api/workflows/w/run",
        data={"record_id": ids[0]},
        files={"scans": ("a.txt", b"a")},
    )
    assert r.status_code == 422 and "PUT /files/batch" in r.text
    assert len(hook.asked) == 1
