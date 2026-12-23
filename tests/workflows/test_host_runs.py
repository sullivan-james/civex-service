"""A host's way to run workflows: `run_pending(project, ...)`, with an actor
and permissions, no LOCAL_WORKFLOWS and no folder of workflows; and the run
records and their read API."""

from __future__ import annotations

from pathlib import Path


import pytest
import yaml
from fastapi.testclient import TestClient

from workflows.may import on_this_machine
from civex.config import FileConfigStore, load_config_at
from civex.context import build_context, build_local_context
from civex.domain import features, permissions as p
from civex.domain.permissions import Permissions
from civex.project import Project, scaffold_project
from civex.workflows.definition import WorkflowDef
from civex.workflows.host import list_definitions, save_capabilities
from civex.workflows.run import run_pending
from civex.workflows.step_runner import LocalStepRunner


_WF = {
    "format": 2,
    "name": "tag",
    "environment": {"image": "img:1"},
    "triggers": {"record_created": {"schema": "sample"}},
    "steps": [
        {"id": "s", "run": "echo ran"},
        {"id": "keep", "uses": "civex/save", "config": {"fields": {"label": "seen"}}},
    ],
}


@pytest.fixture()
def host(tmp_path: Path):
    root = tmp_path / "p"
    scaffold_project(root)
    owner = build_local_context(load_config_at(root))
    owner.schema_svc.create("sample")
    owner.schema_svc.add_field("sample", "label", "string")
    owner.collection_svc.create("c")
    recs = [owner.record_svc.add("c", "sample", {"label": str(i)}) for i in range(3)]
    owner.commit()

    def project(perms: Permissions, actor: str = "bot") -> Project:
        return Project(
            config=load_config_at(root),
            config_store=FileConfigStore(root),
            actor=actor,
            permissions=perms,
            features=frozenset({features.WORKFLOW_RUNS}),  # no LOCAL_WORKFLOWS
            step_runner=on_this_machine(LocalStepRunner()),
        )

    yield owner, recs, project, root
    owner.close()


def test_a_host_runs_a_batch_with_its_actor_and_gets_run_records(host) -> None:
    owner, recs, project, _ = host
    wf = WorkflowDef.model_validate(_WF)
    ctx = build_context(project(Permissions.of(p.READ, p.WRITE_RECORDS)))
    job = ctx.job_svc.enqueue_run(wf, recs, place="server")
    ctx.commit()
    ctx.close()
    assert job.batch_size == 3

    done = run_pending(
        project(Permissions.of(p.READ, p.WRITE_RECORDS)),
        workflows={"tag": wf},
        place="server",
    )
    (run,) = done
    assert run.status == "completed", run.error
    assert run.records_touched == 3
    assert run.duration_seconds is not None and run.duration_seconds >= 0
    check = build_local_context(load_config_at(owner.config.project_root))
    assert [check.record_svc.get(str(r.id)).data["label"] for r in recs] == ["seen"] * 3
    check.close()


def test_what_a_save_takes_is_enough_to_replace_a_file(host) -> None:
    owner, _, project, _ = host
    owner.schema_svc.add_field("sample", "scan", "file")
    held = owner.file_svc.store_bytes(b"old", "a.txt").to_dict()
    rec = owner.record_svc.add("c", "sample", {"label": "7", "scan": held})
    owner.commit()
    text = """
format: 2
name: tag
environment: {image: "img:1"}
steps:
  - {id: s, run: "mkdir -p out/d; printf new > out/d/n_7.txt", gives: {d: {kind: files}}}
  - id: keep
    uses: civex/save
    gets: {files: d}
    config: {schema: sample, match_on: [label], file_field: scan, filename_pattern: "_([0-9]+)"}
"""
    (d,), problems = list_definitions({"tag": text})
    assert problems == {}
    may = project(Permissions.of(p.READ, *save_capabilities(d)))
    ctx = build_context(may)
    ctx.job_svc.enqueue_run(d.workflow, [rec], place="server")
    ctx.commit()
    ctx.close()
    (run,) = run_pending(may, workflows={"tag": d.workflow}, place="server")
    assert run.status == "completed", run.error
    owner.rollback()
    assert owner.record_svc.get(str(rec.id)).data["scan"]["filename"] == "n_7.txt"


def test_a_host_without_write_permission_gets_a_failed_run_and_no_change(host) -> None:
    owner, recs, project, root = host
    wf = WorkflowDef.model_validate(_WF)
    ctx = build_context(project(Permissions.of(p.READ)))
    ctx.job_svc.enqueue_run(wf, recs[:1], place="server")
    ctx.commit()
    ctx.close()
    (run,) = run_pending(
        project(Permissions.of(p.READ)), workflows={"tag": wf}, place="server"
    )
    assert run.status == "failed"
    check = build_local_context(load_config_at(root))
    assert check.record_svc.get(str(recs[0].id)).data["label"] == "0"
    check.close()


def test_runs_are_readable_through_the_api(
    project_dir, ctx, make_schema, make_collection
) -> None:
    make_schema("sample", fields=[("label", "string")])
    make_collection("c")
    rec = ctx.record_svc.add("c", "sample", {"label": "x"})
    job = ctx.job_svc.enqueue_manual("w", rec)
    ctx.commit()
    ctx.job_svc.claim_pending()
    ctx.job_svc.mark_completed(
        job.id,
        log="hello",
        step_executions=[
            {
                "step_id": "a",
                "plugin": "p",
                "status": "success",
                "inputs": {},
                "outputs": {},
                "duration_seconds": 0.5,
            }
        ],
        affected_records=[{"record_id": "r"}],
    )
    ctx.commit()
    from civex.server.app import create_app

    client = TestClient(create_app())
    rows = client.get("/api/runs").json()
    assert rows[0]["records_touched"] == 1 and rows[0]["steps"] is None
    one = client.get(f"/api/runs/{job.id}").json()
    assert one["log"] == "hello" and one["steps"][0]["duration_seconds"] == 0.5
    assert one["duration_seconds"] is not None and one["workflow"] == "w"
    assert client.get("/api/runs/not-an-id").status_code == 400


def test_a_host_runs_exactly_the_job_it_queued(host) -> None:
    from civex.workflows.host import run_job

    owner, recs, project, _ = host
    wf = WorkflowDef.model_validate(_WF)
    perms = Permissions.of(p.READ, p.WRITE_RECORDS)
    ctx = build_context(project(perms))
    other = ctx.job_svc.enqueue_run(wf, recs[:1], place="server")
    mine = ctx.job_svc.enqueue_run(wf, recs[1:], place="server")
    ctx.commit()
    ctx.close()

    done = run_job(project(perms), mine.id, workflows={"tag": wf})
    assert done is not None and done.id == mine.id and done.status == "completed"
    check = build_context(project(perms))
    try:
        # the other run of the same workflow was not claimed
        assert check.job_svc.get_job(other.id).status == "pending"
        assert check.job_svc.get_job(mine.id).status == "completed"
    finally:
        check.close()
    # a job already taken is None, and a drain by ids takes only those
    assert run_job(project(perms), mine.id, workflows={"tag": wf}) is None
    ids = run_pending(
        project(perms), workflows={"tag": wf}, place="server", job_ids=[str(other.id)]
    )
    assert [j.id for j in ids] == [other.id]


def test_feed_head_is_the_newest_feed_entry_number(host) -> None:
    from civex.workflows.host import feed_head

    owner, recs, project, _ = host
    perms = Permissions.of(p.READ, p.WRITE_RECORDS)
    before = feed_head(project(perms))
    assert before > 0
    owner.record_svc.add("c", "sample", {"label": "new"})
    owner.commit()
    assert feed_head(project(perms)) > before


def test_a_hosted_run_that_changes_records_is_found_from_each_record(host) -> None:
    """What a record's "Runs that changed this record" lists: the run's affected
    records, filled by the host's run like a local one."""
    owner, recs, project, _ = host
    wf = WorkflowDef.model_validate(_WF)
    perms = Permissions.of(p.READ, p.WRITE_RECORDS)
    ctx = build_context(project(perms))
    ctx.job_svc.enqueue_run(wf, recs[:2], place="server")
    ctx.commit()
    ctx.close()
    (run,) = run_pending(project(perms), workflows={"tag": wf}, place="server")
    assert run.status == "completed", run.error
    assert {a["record_id"] for a in run.affected_records or []} == {
        str(r.id) for r in recs[:2]
    }
    check = build_context(project(perms))
    try:
        for r in recs[:2]:
            (found,) = check.job_svc.list_jobs(affected_record_id=str(r.id))
            assert found.id == run.id
        assert check.job_svc.list_jobs(affected_record_id=str(recs[2].id)) == []
    finally:
        check.close()


def test_a_run_log_starts_with_the_run_not_its_definition_or_the_schema_check(
    host,
) -> None:
    owner, recs, project, _ = host
    wf = WorkflowDef.model_validate(_WF)
    perms = Permissions.of(p.READ, p.WRITE_RECORDS)
    ctx = build_context(project(perms))
    ctx.job_svc.enqueue_run(wf, recs[:1], place="server")
    ctx.commit()
    ctx.close()
    (run,) = run_pending(project(perms), workflows={"tag": wf}, place="server")
    assert run.log is not None
    assert "Context impl" not in run.log and "alembic" not in run.log
    assert "name='tag'" not in run.log and "WorkflowDef" not in run.log
    assert "[s] ✓" in run.log and "▶ workflow" not in run.log
    assert "civex.workflows" not in run.log and "INFO" not in run.log


def test_a_host_hears_how_far_a_runs_save_has_got(host) -> None:
    from civex.workflows.host import run_job

    owner, recs, project, _ = host
    wf = WorkflowDef.model_validate(_WF)
    perms = Permissions.of(p.READ, p.WRITE_RECORDS)
    ctx = build_context(project(perms))
    job = ctx.job_svc.enqueue_run(wf, recs, place="server")
    ctx.commit()
    ctx.close()

    told: list[dict] = []
    done = run_job(project(perms), job.id, workflows={"tag": wf}, on_saving=told.append)
    assert done is not None and done.status == "completed"
    assert told and told[0]["done"] == 0
    assert told[-1]["done"] == told[-1]["total"] > 0


_KEEPS = {
    "format": 2,
    "name": "plots",
    "environment": {"image": "img:1"},
    "triggers": {"record_created": {"schema": "sample"}},
    "steps": [
        {
            "id": "draw",
            "run": "mkdir -p out/plots/by && echo a > out/plots/a.txt "
            "&& echo b > out/plots/by/b.txt && echo 7 > out/total.txt "
            "&& echo x > out/spare.txt",
            "gives": {
                "plots": {"kind": "files", "keep": True},
                "total": {"kind": "value", "keep": True},
                "spare": "value",
            },
        },
    ],
}


def _run_keeping(host, steps: list[dict], perms: Permissions):
    _, recs, project, _ = host
    wf = WorkflowDef.model_validate({**_KEEPS, "steps": steps})
    ctx = build_context(project(perms))
    ctx.job_svc.enqueue_run(wf, recs[:1], place="server")
    ctx.commit()
    ctx.close()
    (run,) = run_pending(project(perms), workflows={"plots": wf}, place="server")
    return run


def test_a_run_keeps_what_its_workflow_says_until_it_is_deleted(host) -> None:
    owner, *_ = host
    fails = {"id": "then", "run": "exit 3"}
    # What a host lets its run do, no more: it saves nothing but keeps files.
    (d,), _ = list_definitions({"w": yaml.safe_dump(_KEEPS)})
    may = Permissions.of(p.READ, *save_capabilities(d))
    run = _run_keeping(host, [*_KEEPS["steps"], fails], may)
    # Kept whatever became of the run after, and only what says so.
    assert run.status == "failed"
    assert {k["port"]: [f["filename"] for f in k["files"]] for k in run.kept} == {
        "plots": ["a.txt", "by/b.txt"],
        "total": ["total.txt"],
    }
    shas = [f["sha256"] for k in run.kept for f in k["files"]]

    def here() -> list[bool]:
        owner.gc_svc.run(dry_run=False, grace_days=0)
        owner.commit()
        return [owner.file_svc.exists(s) for s in shas]

    assert all(here())
    owner.gc_svc.rebuild_references()
    assert all(here())
    owner.job_svc.delete_runs([run.id])
    owner.commit()
    assert not any(here())


def test_what_cannot_be_kept_is_a_warning(host) -> None:
    run = _run_keeping(host, _KEEPS["steps"], Permissions.of(p.READ))
    assert run.status == "completed" and run.kept == []
    said = [w["message"] for w in run.warnings]
    assert sum("wasn't kept" in m for m in said) == 2, said
