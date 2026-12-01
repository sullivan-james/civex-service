"""A run's page: what each step did and on how many records, what the run
changed, one step's inputs and outputs, and undo, the same here and on a host
(where one run is many civex runs)."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from civex.config import load_config, load_config_at
from civex.context import build_local_context
from civex.domain import features as f
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.hosted_runs import HostRun, HostRunDetail, HostStep

HOSTED = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})
WF = (
    "name: w\nrecord_schema: doc\nsteps:\n  - id: s\n    run:\n      command: echo ok\n"
)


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


def _job(rid: str, status: str = "success", error: str | None = None) -> str:
    """A finished civex run of `w` on one record that retitled it."""
    ctx = build_local_context(load_config())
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
        "unmatched": names,
        "ambiguous": [],
        "skipped_rows": [],
        "not_saved": [{"reason": reason, "count": 8, "examples": names[:3]}],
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
                    "plugin": "civex.files@1",
                    "status": "success",
                    "inputs": {"provided": files},
                    "outputs": {"files": files},
                    "duration_seconds": 0.1,
                    "depends_on": [],
                },
                {
                    "step_id": "save-wavs",
                    "plugin": "civex.save_records@1",
                    "status": "success",
                    "inputs": {"files": files},
                    "outputs": {
                        "created": 8,
                        "updated": 0,
                        "unchanged": 0,
                        "skipped": 0,
                        "unmatched": [],
                        "not_for_step": 0,
                    },
                    "duration_seconds": 0.2,
                    "depends_on": ["files"],
                },
                {
                    "step_id": "save-contours",
                    "plugin": "civex.save_records@1",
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
        {"reason": reason, "count": 8, "examples": names[:3]}
    ]
    assert run["warnings"][0]["message"] == (
        f"8 files not saved: {reason} · e.g. a_sel_01.wav (and 7 more)"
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
