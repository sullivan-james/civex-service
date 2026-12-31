"""A run's page: what each step did and on how many records, what the run
changed, one step's inputs and outputs, and undo, the same here and on a host
(where one run is many civex runs)."""

from __future__ import annotations

import dataclasses
import io
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from civex.config import load_config, load_config_at
from civex.context import build_context, build_local_context
from civex.domain import features as f
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.hosted_runs import HostRun, HostRunDetail, HostStep
import pytest


HOSTED = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})
WF = "format: 2\nname: w\nenvironment: {image: 'img:1'}\nsteps:\n  - id: s\n    run: echo ok\n"


def _world(c: TestClient) -> list[str]:
    c.post("/api/schemas", json={"name": "doc", "description": None})
    c.post(
        "/api/schemas/doc/fields",
        json={"name": "title", "type": "string", "required": False},
    )
    c.post("/api/collections", json={"name": "study", "description": None})
    return [
        c.post(
            "/api/collections/study/records",
            json={"schema_name": "doc", "data": {"title": f"t{i}"}},
        ).json()["id"]
        for i in range(2)
    ]


def _job(
    rid: str,
    status: str = "success",
    error: str | None = None,
    keeps: bool = False,
    writes: bool = True,
) -> str:
    """A finished civex run of `w` on one record that retitled it (`keeps`: for
    a host that keeps the steps' flow itself)."""
    project = Project.local(load_config())
    ctx = build_context(dataclasses.replace(project, keeps_step_flow=keeps))
    try:
        rec = ctx.record_svc.get(rid)
        job = ctx.job_svc.enqueue_manual("w", rec)
        ctx.commit()
        ctx.job_svc.mark_completed(
            job.id,
            log="",
            step_executions=[
                {
                    "step_id": "s",
                    "plugin": "run",
                    "status": status,
                    "inputs": {"long": "x" * 5000},
                    "outputs": {"title": "new"},
                    "duration_seconds": 1.5,
                    "error": error,
                }
            ],
            affected_records=[
                {
                    "record_id": rid,
                    "schema_name": "doc",
                    "natural_name": None,
                    "action": "updated",
                }
            ],
        )
        if writes:
            with ctx.history_svc.batch("workflow", "w", str(job.id)):
                ctx.record_svc.update(rid, {"title": f"new {rid[:4]}"})
        ctx.commit()
        return str(job.id)
    finally:
        ctx.close()


def test_a_local_run_shows_its_steps_changes_and_one_steps_values(
    client: TestClient,
) -> None:
    rid = _world(client)[0]
    job = _job(rid)

    run = client.get(f"/api/runs/{job}").json()
    assert run["can_undo"] is True and run["may_see_details"] is True
    assert [s["step_id"] for s in run["steps"]] == ["s"]

    changes = client.get(f"/api/runs/{job}/changes")
    assert changes.status_code == 200, changes.text
    body = changes.json()
    assert body["total"] == 1
    assert body["kinds"] == [
        {"kind": "doc", "added": 0, "changed": 1, "deleted": 0, "restored": 0}
    ]
    assert body["fields"][0]["field"] == "title" and body["fields"][0]["count"] == 1
    (rec,) = body["records"]
    assert rec["record_id"] == rid and rec["action"] == "changed"
    assert rec["fields"][0]["before"] == "t0"

    step = client.get(f"/api/runs/{job}/steps/s")
    assert step.status_code == 200, step.text
    assert step.json()["clipped"] is True
    assert step.json()["outputs"] == {"title": "new"}
    assert client.get(f"/api/runs/{job}/steps/nope").status_code == 404


def test_each_step_says_what_it_got_gave_and_left_out(client: TestClient) -> None:
    """The run of an upload of 8 wavs to three file steps: the wav step saves
    them, the contour step's pattern matches none (each listed by reason),
    the ctr step passes them over."""
    from civex.workflows import not_saved

    rid = _world(client)[0]
    names = [f"a_sel_{n:02d}.wav" for n in range(1, 9)]
    files = [{"sha256": f"{n:064d}", "filename": x} for n, x in enumerate(names)]
    pattern = r"^sel_(\d+)_contour\.csv$"
    reason = f"no name matched `{pattern}`"
    contours = {
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "skipped": 8,
        "unit": "file",
        "not_saved": [{"reason": reason, "count": 8, "examples": names}],
        "not_for_step": 0,
    }
    contours["warnings"] = [{"level": "warn", "message": not_saved.summary(contours)}]
    ctx = build_local_context(load_config())
    try:
        job = ctx.job_svc.enqueue_manual("w", ctx.record_svc.get(rid))
        ctx.commit()
        ctx.job_svc.mark_completed(
            job.id,
            log="",
            step_executions=[
                {
                    "step_id": "files",
                    "plugin": "civex/records",
                    "status": "success",
                    "inputs": {"provided": files},
                    "outputs": {"files": files},
                    "duration_seconds": 0.1,
                    "depends_on": [],
                },
                {
                    "step_id": "save-wavs",
                    "plugin": "civex/save",
                    "status": "success",
                    "inputs": {"files": files},
                    "outputs": {
                        "created": 8,
                        "updated": 0,
                        "unchanged": 0,
                        "skipped": 0,
                        "unit": "file",
                        "not_for_step": 0,
                    },
                    "duration_seconds": 0.2,
                    "depends_on": ["files"],
                },
                {
                    "step_id": "save-contours",
                    "plugin": "civex/save",
                    "status": "success",
                    "inputs": {"files": files},
                    "outputs": contours,
                    "duration_seconds": 0.2,
                    "depends_on": ["files"],
                },
            ],
            affected_records=[],
        )
        ctx.commit()
    finally:
        ctx.close()

    run = client.get(f"/api/runs/{job.id}").json()

    assert run["outcome"] == "completed_with_warnings"
    files_step, wavs, contour_step = run["steps"]
    assert files_step["got"] == [{"name": "provided", "count": 8}]
    assert wavs["depends_on"] == ["files"]
    assert wavs["got"] == [{"name": "files", "count": 8}]
    assert wavs["saved"]["created"] == 8 and wavs["saved"]["unit"] == "file"
    assert wavs["problems"] == []
    assert contour_step["saved"]["not_saved"] == 8
    assert contour_step["problems"] == [
        {"reason": reason, "count": 8, "examples": names}
    ]
    assert run["warnings"][0]["message"] == (
        f"8 files not saved: {reason}:" + "".join(f"\n  {n}" for n in names)
    )


class JobsHost:
    """A host whose run `r1` was made as the civex runs in `jobs`."""

    def __init__(self, jobs: list[str], details: bool = True, undo: bool = True):
        self.jobs = jobs
        self.details = details
        self.undo = undo

    def _run(self) -> HostRun:
        return HostRun(
            id="r1",
            workflow="w",
            status="completed",
            record_count=len(self.jobs),
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            started_by="ann",
            minutes=2.5,
            runner_class="small",
        )

    def submit(self, request):  # pragma: no cover - not asked here
        raise NotImplementedError

    def list_runs(self, workflow, limit):
        return [self._run()]

    def get_run(self, run_id: str) -> HostRunDetail | None:
        if run_id != "r1":
            return None
        return HostRunDetail(
            self._run(),
            [],
            steps=[HostStep(id="s", status="completed", duration_seconds=9.0)],
            may_see_details=self.details,
            can_undo=self.undo,
        )

    def jobs_of(self, run_id: str) -> list[str] | None:
        return self.jobs if run_id == "r1" else None


def _hosted(project_dir: Path, host) -> TestClient:
    app = create_app(features=HOSTED)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)),
        features=HOSTED,
        hosted_runs=host,
        actor="ann",
    )
    return TestClient(app, raise_server_exceptions=False)


def test_a_host_run_counts_its_records_per_step_and_is_undone_as_one_event(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    host = JobsHost([_job(ids[0]), _job(ids[1], "failed", "boom")])
    c = _hosted(project_dir, host)
    assert c.put("/api/workflows/w", json={"content": WF}).status_code == 200

    run = c.get("/api/runs/r1").json()
    assert run["minutes"] == 2.5 and run["started_by"] == "ann"
    assert run["runner_class"] == "small" and run["can_undo"] is True
    (step,) = run["steps"]
    assert step["records"] == {"success": 1, "failed": 1}
    assert step["error"] == "boom" and step["duration_seconds"] == 9.0

    assert c.get("/api/runs/r1/changes").json()["total"] == 2
    # On many records, a failed one's values first.
    assert c.get("/api/runs/r1/steps/s").json()["error"] == "boom"
    one = c.get("/api/runs/r1/steps/s", params={"record": ids[0]}).json()
    assert one["record_id"] == ids[0]

    plan = c.get("/api/runs/r1/undo").json()
    assert plan["applied"] == 2
    done = c.post("/api/runs/r1/undo")
    assert done.status_code == 200, done.text
    titles = {c.get(f"/api/records/{i}").json()["data"]["title"] for i in ids}
    assert titles == {"t0", "t1"}
    from civex.db.models import AuditBatch

    ctx = build_local_context(load_config())
    try:
        kinds = [b.kind for b in ctx._session.query(AuditBatch).all()]
    finally:
        ctx.close()
    assert kinds.count("undo") == 1


def test_a_host_that_keeps_details_or_undo_from_the_caller_is_obeyed(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    c = _hosted(project_dir, JobsHost([_job(ids[0])], details=False, undo=False))
    run = c.get("/api/runs/r1").json()
    assert run["may_see_details"] is False and run["can_undo"] is False
    assert run["steps"][0]["records"] == {}
    assert c.get("/api/runs/r1/changes").status_code == 403
    assert c.get("/api/runs/r1/steps/s").status_code == 403
    assert c.post("/api/runs/r1/undo").status_code == 403
    assert c.get("/api/runs/nope/changes").status_code == 404


def test_a_host_run_lists_its_records_with_names_status_and_changes(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    host = JobsHost([_job(ids[0]), _job(ids[1], "failed", "boom")])
    c = _hosted(project_dir, host)
    page = c.get("/api/runs/r1/records").json()
    assert page["total"] == 2 and page["statuses"] == {"completed": 2}
    row = page["rows"][0]
    assert row["record_id"] == ids[0] and row["name"]
    assert row["name"] != ids[0]  # a name, never the id
    (ch,) = row["changes"]
    assert ch["action"] == "changed" and ch["field_names"] == ["Title"]
    assert ch["fields"][0]["after"].startswith("new ")
    one = c.get("/api/runs/r1/records", params={"limit": 1, "offset": 1}).json()
    assert [r["record_id"] for r in one["rows"]] == [ids[1]] and one["total"] == 2
    assert (
        c.get("/api/runs/r1/records", params={"status": "failed"}).json()["total"] == 0
    )
    assert c.get("/api/runs/r1/records", params={"limit": 101}).status_code == 422


def test_what_changed_lists_only_the_records_a_run_changed_or_that_failed(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    c = _hosted(project_dir, JobsHost([_job(ids[0]), _job(ids[1], writes=False)]))
    every = c.get("/api/runs/r1/records").json()
    assert every["total"] == 2 and every["changed"] == 1
    page = c.get("/api/runs/r1/records", params={"changed": True}).json()
    assert [r["record_id"] for r in page["rows"]] == [ids[0]]
    assert page["total"] == 1 and page["changed"] == 1


def test_a_batch_runs_unchanged_records_are_left_out_of_what_changed(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    c = _hosted(project_dir, BatchHost([_batch_job(ids, skip=ids[1])]))
    page = c.get("/api/runs/r1/records", params={"changed": True}).json()
    assert [r["record_id"] for r in page["rows"]] == [ids[0]]


def test_a_host_run_says_what_each_step_gave_across_its_records(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    c = _hosted(project_dir, JobsHost([_job(ids[0]), _job(ids[1])]))
    (step,) = c.get("/api/runs/r1").json()["steps"]
    assert step["gave"] == [{"name": "title", "records": 2, "items": 2}]
    assert step["stories_partial"] is False


def test_a_hidden_runs_records_are_refused(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    c = _hosted(project_dir, JobsHost([_job(ids[0])], details=False))
    assert c.get("/api/runs/r1/records").status_code == 403


class KeepingHost(JobsHost):
    """A host that keeps each step's flow for a while, then lets it go."""

    def __init__(self, jobs: list[str], kept: dict | None) -> None:
        super().__init__(jobs)
        self.kept = kept
        self.asked: list[tuple] = []

    def get_run(self, run_id: str) -> HostRunDetail | None:
        from civex.workflows.hosted_runs import HostEnvironment, HostSetupCommand

        d = super().get_run(run_id)
        if d is None:
            return None
        built = HostEnvironment(
            image="python:3.12",
            digest="sha256:abc",
            image_pulled=False,
            setup=[
                HostSetupCommand(
                    "apt-get update",
                    reused=True,
                    built_at=datetime(2026, 12, 1, 10, tzinfo=UTC),
                ),
                HostSetupCommand("pip install x", 4.0, 0),
            ],
            packages=[f"p{i}==1" for i in range(300)],
        )
        return dataclasses.replace(
            d,
            flow_hours=6,
            flow_kept=self.kept is not None,
            steps=[dataclasses.replace(d.steps[0], built=built)],
            may_see_details=self.details,
        )

    def step_flow(self, run_id, step_id, record_id):
        self.asked.append((run_id, step_id, record_id))
        return self.kept


def test_a_hosts_kept_flow_answers_the_step_route_and_says_when_it_is_gone(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    host = KeepingHost(
        [_job(ids[0])],
        {
            "job_id": "j",
            "record_id": ids[0],
            "plugin": "run",
            "status": "completed",
            "inputs": {"a": "1"},
            "outputs": {"b": "…"},
            "clipped": "names",
        },
    )
    c = _hosted(project_dir, host)
    run = c.get("/api/runs/r1").json()
    assert run["flow_hours"] == 6 and run["flow_kept"] is True
    built = run["steps"][0]["built"]
    reused, ran = built["setup"]
    assert reused["reused"] and reused["seconds"] is None
    assert reused["built_at"].startswith("2026-12-01T10:00:00")
    assert built["image"] == "python:3.12" and ran["seconds"] == 4.0
    assert ran["built_at"] is None
    assert len(built["packages"]) == 200 and built["packages_more"] == 100
    one = c.get("/api/runs/r1/steps/s", params={"record": ids[0]}).json()
    assert one["inputs"] == {"a": "1"} and one["names_only"] is True
    assert host.asked == [("r1", "s", ids[0])]
    host.kept = None
    gone = c.get("/api/runs/r1/steps/s")
    assert gone.status_code == 410 and "6 hours" in gone.json()["detail"]
    assert c.get("/api/runs/r1").json()["flow_kept"] is False


def test_the_kept_flow_is_refused_like_the_rest_when_details_are_hidden(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    host = KeepingHost([_job(ids[0])], {"inputs": {}})
    host.details = False
    c = _hosted(project_dir, host)
    assert c.get("/api/runs/r1/steps/s").status_code == 403
    assert host.asked == []


def _batch_job(
    rids: list[str], failed: str | None = None, skip: str | None = None
) -> str:
    """One finished civex run of `w` on all of `rids` (a batch) that retitled
    each and left a note on the first."""
    ctx = build_local_context(load_config())
    try:
        job = ctx.job_svc._repo.enqueue(
            "w",
            uuid.UUID(rids[0]),
            "manual",
            trigger_detail={"record_ids": rids},
        )
        ctx.commit()
        ctx.job_svc.mark_completed(
            job.id,
            log="  [s] scored 3 records\n  [s] ✓ 0.690s\n  [apply] Saved from s: "
            "changed 3 records (title)\n  [apply] ✓ 0.100s",
            step_executions=[
                {
                    "step_id": "s",
                    "plugin": "run",
                    "status": "success",
                    "inputs": {},
                    "outputs": {
                        "title": "new",
                        "warnings": [
                            {"message": "louder than most", "record": rids[0]}
                        ],
                    },
                    "duration_seconds": 12.0,
                    "error": None,
                }
            ],
        )
        with ctx.history_svc.batch("workflow", "w", str(job.id)):
            for rid in rids:
                if rid != skip:
                    ctx.record_svc.update(rid, {"title": f"new {rid[:4]}"})
        ctx.commit()
        return str(job.id)
    finally:
        ctx.close()


class BatchHost(JobsHost):
    """A run made as one civex run of many records, `failed` among them."""

    def __init__(self, jobs: list[str], failed: str | None = None):
        super().__init__(jobs)
        self.failed = failed

    def get_run(self, run_id: str) -> HostRunDetail | None:
        from civex.workflows.hosted_runs import HostFailedRecord

        found = super().get_run(run_id)
        if found is None:
            return None
        return dataclasses.replace(
            found,
            steps=[
                HostStep(id="s", status="completed", duration_seconds=12.0),
                HostStep(id="apply", status="completed", duration_seconds=0.1),
            ],
            failed_records=(
                [HostFailedRecord(record_id=self.failed, error="too quiet")]
                if self.failed
                else []
            ),
            log=[
                "[]   [apply] Saved from s: changed 3 records (title)",
                "[]   [apply] ✓ 0.100s",
                "[s] fetched",
                "[]   [s] ✓ 0.690s",
            ],
        )


def test_a_batch_run_shows_a_row_per_record_with_its_own_changes(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    ids.append(
        client.post(
            "/api/collections/study/records",
            json={"schema_name": "doc", "data": {"title": "t2"}},
        ).json()["id"]
    )
    c = _hosted(project_dir, BatchHost([_batch_job(ids)], failed=ids[2]))
    page = c.get("/api/runs/r1/records").json()
    assert page["total"] == 3
    assert page["statuses"] == {"completed": 2, "failed": 1}
    rows = {r["record_id"]: r for r in page["rows"]}
    assert set(rows) == set(ids)
    for rid, row in rows.items():
        assert row["seconds"] is None and row["batch"] == 3
        (ch,) = row["changes"]  # its own change, never the others'
        assert ch["record_id"] == rid and ch["fields"][0]["after"] == f"new {rid[:4]}"
        assert row["more_changes"] == 0
        assert "✓" not in (row["summary"] or "")
    assert rows[ids[0]]["summary"] == "louder than most"
    assert rows[ids[1]]["summary"] is None
    assert rows[ids[2]]["status"] == "failed" and rows[ids[2]]["error"] == "too quiet"
    assert (
        c.get("/api/runs/r1/records", params={"status": "failed"}).json()["total"] == 1
    )

    run = c.get("/api/runs/r1").json()
    s, apply = run["steps"]
    assert s["records"] == {"success": 3}  # records, not civex runs
    # Save to record's own lines: what it saved.
    assert apply["log"] == ["Saved from s: changed 3 records (title)"]
    # The whole log keeps every step's lines, in step order.
    assert run["log"].splitlines() == [
        "[s] fetched",
        "[s] ✓ 0.690s",
        "[apply] Saved from s: changed 3 records (title)",
        "[apply] ✓ 0.100s",
    ]


def test_a_host_run_whose_steps_kept_only_counts_still_counts_them(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    host = JobsHost([_job(i, keeps=True) for i in ids])
    c = _hosted(project_dir, host)
    (step,) = c.get("/api/runs/r1").json()["steps"]
    assert step["gave"] == [{"name": "title", "records": 2, "items": 2}]
    assert step["got"] == [{"name": "long", "count": None}]
    # The values were never kept here: gone, never the counts as outputs.
    assert c.get("/api/runs/r1/steps/s").status_code == 410


def test_a_step_is_not_shown_to_a_caller_limited_to_some_collections(
    project_dir: Path, client: TestClient
) -> None:
    from civex.domain import permissions as p
    from civex.domain.permissions import Permissions

    ids = _world(client)
    cols = {c["name"]: c["id"] for c in client.get("/api/collections").json()}
    host = KeepingHost([_job(ids[0])], {})
    app = create_app(features=HOSTED)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)),
        features=HOSTED,
        hosted_runs=host,
        actor="ann",
        permissions=Permissions.of(
            p.READ, p.WRITE_RECORDS, read_collections=[cols["study"]]
        ),
    )
    c = TestClient(app, raise_server_exceptions=False)
    # Runs read the whole project, so a caller limited to some collections is
    # refused the page outright.
    assert c.get("/api/runs/r1/steps/s").status_code == 403


class LiveHost(JobsHost):
    """A host whose run is going: its own step done, Apply not reached."""

    def _run(self) -> HostRun:
        return dataclasses.replace(
            super()._run(),
            status="running",
            stage="running",
            stage_since=datetime(2026, 1, 1, tzinfo=UTC),
            total=4,
        )

    def get_run(self, run_id: str) -> HostRunDetail | None:
        if run_id != "r1":
            return None
        from civex.workflows.hosted_runs import HostChainLink

        return HostRunDetail(
            self._run(),
            [],
            steps=[
                HostStep(
                    id="s", status="pending", duration_seconds=0.0, name="Retitle"
                ),
                HostStep(id="later", status="pending", duration_seconds=0.0),
            ],
            may_see_details=True,
            after=HostChainLink("fetch", "r0", "completed"),
            then=[HostChainLink("report")],
        )


def test_a_going_host_run_lists_every_step_in_order_with_its_chain(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    c = _hosted(project_dir, LiveHost([_job(ids[0])]))
    run = c.get("/api/runs/r1").json()
    # Done on 1 record of 4: running for the run; the next still waiting.
    assert [(s["step_id"], s["status"]) for s in run["steps"]] == [
        ("s", "running"),
        ("later", "pending"),
    ]
    assert run["steps"][0]["name"] == "Retitle"
    assert run["stage"] == "running" and run["stage_since"].startswith("2026-01-01")
    assert run["after"] == {"workflow": "fetch", "run_id": "r0", "status": "completed"}
    assert run["then"] == [{"workflow": "report", "run_id": None, "status": "pending"}]


def test_an_ended_host_run_shows_steps_it_never_reached_as_skipped(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)

    class Ended(LiveHost):
        def _run(self) -> HostRun:
            return dataclasses.replace(super()._run(), status="failed", stage=None)

    run = Ended([_job(ids[0], "failed", "boom")])
    body = _hosted(project_dir, run).get("/api/runs/r1").json()
    assert [(s["step_id"], s["status"]) for s in body["steps"]] == [
        ("s", "failed"),
        ("later", "skipped"),
    ]


def test_a_local_run_lists_its_workflows_steps_before_they_run(
    client: TestClient,
) -> None:
    rid = _world(client)[0]
    two = WF + "  - id: t\n    name: Tidy\n    run: echo ok\n"
    assert client.put("/api/workflows/w", json={"content": two}).status_code == 200
    ctx = build_context(Project.local(load_config()))
    try:
        job = ctx.job_svc.enqueue_manual("w", ctx.record_svc.get(rid))
        ctx.commit()
        job_id = str(job.id)
    finally:
        ctx.close()
    run = client.get(f"/api/runs/{job_id}").json()
    assert [(s["step_id"], s["status"]) for s in run["steps"]] == [
        ("s", "pending"),
        ("t", "pending"),
    ]
    assert run["steps"][1]["name"] == "Tidy" and run["stage"] == "queued"
    assert run["has_setup"] is True


def test_a_going_host_run_says_how_far_its_save_has_got(
    project_dir: Path, client: TestClient
) -> None:
    from civex.workflows.hosted_runs import SavingProgress

    ids = _world(client)
    save = {"rows": [], "more_rows": 0, "saved": 3, "not_allowed": 0, "unchanged": 0}

    class Saving(LiveHost):
        def _run(self) -> HostRun:
            return dataclasses.replace(
                super()._run(), saving_progress=SavingProgress(1200, 5000, save)
            )

    body = _hosted(project_dir, Saving([_job(ids[0])])).get("/api/runs/r1").json()
    assert body["saving_progress"]["done"] == 1200
    assert body["saving_progress"]["total"] == 5000
    assert body["saving_progress"]["save"]["saved"] == 3


def test_a_local_run_that_is_saving_says_how_far_and_its_steps_are_done(
    client: TestClient,
) -> None:
    from civex.workflows.progress import RUNS

    rid = _world(client)[0]
    two = WF + "  - id: t\n    run: echo ok\n"
    assert client.put("/api/workflows/w", json={"content": two}).status_code == 200
    ctx = build_context(Project.local(load_config()))
    try:
        job = ctx.job_svc.enqueue_manual("w", ctx.record_svc.get(rid))
        ctx.commit()
        assert ctx.job_svc.claim_pending("device", None, [job.id]) is not None
        ctx.commit()
        job_id = str(job.id)
    finally:
        ctx.close()
    RUNS.step_started(job_id, "w", "t", "run")
    RUNS.saving(job_id, {"done": 2, "total": 7, "save": None})
    try:
        run = client.get(f"/api/runs/{job_id}").json()
    finally:
        RUNS.finished(job_id)
    assert [(s["step_id"], s["status"]) for s in run["steps"]] == [
        ("s", "completed"),
        ("t", "completed"),
    ]
    assert run["saving_progress"] == {"done": 2, "total": 7, "save": None}


def _keep(job: str, files: dict[str, bytes]) -> None:
    """`job` keeps `files` as its output `plots`."""
    ctx = build_local_context(load_config())
    try:
        kept = [ctx.file_svc.store_bytes(b, n).to_dict() for n, b in files.items()]
        ctx.job_svc.set_kept(
            uuid.UUID(job),
            [{"step": "s", "port": "plots", "kind": "files", "files": kept}],
        )
        ctx.commit()
    finally:
        ctx.close()


def test_what_a_run_keeps_is_listed_and_downloaded(client: TestClient) -> None:
    job = _job(_world(client)[0])
    url = f"/api/runs/{job}"
    assert client.get(url).json()["kept"] == []
    assert client.get(f"{url}/kept/plots").status_code == 404

    _keep(job, {"a.txt": b"one"})
    assert client.get(url).json()["kept"] == [
        {"step": "s", "port": "plots", "kind": "files", "files": 1, "size": 3}
    ]
    got = client.get(f"{url}/kept/plots")
    assert got.content == b"one" and "a.txt" in got.headers["content-disposition"]

    _keep(job, {"a.txt": b"one", "by/b.txt": b"two"})
    got = client.get(f"{url}/kept/plots")
    with zipfile.ZipFile(io.BytesIO(got.content)) as zf:
        assert {n: zf.read(n) for n in zf.namelist()} == {
            "a.txt": b"one",
            "by/b.txt": b"two",
        }


def test_what_a_hosts_run_keeps_has_a_folder_per_record(
    project_dir: Path, client: TestClient
) -> None:
    ids = _world(client)
    jobs = [_job(i) for i in ids]
    for n, job in enumerate(jobs):
        _keep(job, {"a.txt": str(n).encode()})
    c = _hosted(project_dir, JobsHost(jobs))
    (kept,) = c.get("/api/runs/r1").json()["kept"]
    assert (kept["port"], kept["files"], kept["size"]) == ("plots", 2, 2)
    got = c.get("/api/runs/r1/kept/plots")
    with zipfile.ZipFile(io.BytesIO(got.content)) as zf:
        folders = {n.split("/")[0] for n in zf.namelist()}
        assert len(folders) == 2 and not folders & set(ids)  # names, not ids
        assert sorted(zf.read(n) for n in zf.namelist()) == [b"0", b"1"]

    hidden = _hosted(project_dir, JobsHost(jobs, details=False))
    assert hidden.get("/api/runs/r1").json()["kept"] == []
    assert hidden.get("/api/runs/r1/kept/plots").status_code == 403
