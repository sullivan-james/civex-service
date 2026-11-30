"""Artifacts: the `civex artifact` command, the manifest, a later job getting an
earlier job's, and a local run keeping them beside its record."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from civex.workflows.workflow_context import WorkflowContext
from civex.workflows import artifacts, executor, step_cli
from civex.workflows.definition import WorkflowDef
from civex.workflows.step_runner import LocalStepRunner


def cli(*args: str) -> int:
    return step_cli.main(list(args))


@pytest.fixture
def job_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CIVEX_ARTIFACTS", str(tmp_path / "artifacts"))
    monkeypatch.delenv("CIVEX_ARTIFACTS_IN", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_upload_copies_files_and_folders_under_the_name(job_dir, capsys) -> None:
    (job_dir / "r.txt").write_text("report")
    (job_dir / "dist" / "sub").mkdir(parents=True)
    (job_dir / "dist" / "sub" / "a.bin").write_bytes(b"\x00\x01")
    assert cli("artifact", "upload", "build", "r.txt", "dist") == 0
    assert "build: 2 file(s)" in capsys.readouterr().out
    base = job_dir / "artifacts" / "build"
    assert (base / "r.txt").read_text() == "report"
    assert (base / "dist" / "sub" / "a.bin").read_bytes() == b"\x00\x01"


def test_upload_refuses_bad_names_links_and_nothing(job_dir, capsys) -> None:
    (job_dir / "f").write_text("x")
    (job_dir / "link").symlink_to(job_dir / "f")
    (job_dir / "empty").mkdir()
    assert cli("artifact", "upload", "../x", "f") == 1
    assert "isn't an artifact name" in capsys.readouterr().err
    assert cli("artifact", "upload", "a", "link") == 1
    assert cli("artifact", "upload", "a", "empty") == 1
    assert "nothing to upload" in capsys.readouterr().err
    assert cli("artifact", "upload", "a", "missing") == 1


def test_get_reads_this_jobs_plain_folder(job_dir) -> None:
    plain = job_dir / "artifacts" / "docs"
    plain.mkdir(parents=True)
    (plain / "x.md").write_text("hi")
    assert cli("artifact", "get", "docs", "got") == 0
    assert (job_dir / "got" / "x.md").read_text() == "hi"
    assert cli("artifact", "get", "docs") == 0  # default: ./docs
    assert (job_dir / "docs" / "x.md").read_text() == "hi"
    assert cli("artifact", "get", "nope") == 1


def test_the_manifest_lists_files_sizes_and_hashes(tmp_path) -> None:
    (tmp_path / "w" / "d").mkdir(parents=True)
    (tmp_path / "w" / "a.txt").write_bytes(b"abc")
    (tmp_path / "w" / "d" / "b.txt").write_bytes(b"")
    (tmp_path / "w" / "ln").symlink_to(tmp_path / "w" / "a.txt")
    m = step_cli.artifact_manifest("n", tmp_path / "w")
    assert m["name"] == "n" and m["size"] == 3
    assert [f["path"] for f in m["files"]] == ["a.txt", "d/b.txt"]
    assert m["files"][0]["sha256"] == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_keep_stage_and_get_verify_the_manifest(tmp_path, monkeypatch, capsys) -> None:
    made = tmp_path / "made"
    (made / "rep").mkdir(parents=True)
    (made / "rep" / "a.txt").write_text("one")
    (made / "bad name").mkdir()
    (made / "bad name" / "x").write_text("x")
    store = tmp_path / "store"
    (kept,) = artifacts.keep(made, store)
    assert kept["name"] == "rep"
    assert [a["name"] for a in artifacts.list_artifacts(store)] == ["rep"]
    assert not (store / "bad name").exists()
    work = tmp_path / "work"
    artifacts.stage(store, work)
    monkeypatch.setenv("CIVEX_ARTIFACTS", str(work / "artifacts"))
    monkeypatch.setenv("CIVEX_ARTIFACTS_IN", str(work / "in" / "_artifacts"))
    monkeypatch.chdir(tmp_path)
    assert cli("artifact", "get", "rep", "out") == 0
    assert (tmp_path / "out" / "a.txt").read_text() == "one"
    assert cli("artifact", "list") == 0
    assert "rep" in capsys.readouterr().out
    (work / "in" / "_artifacts" / "rep" / "files" / "a.txt").write_text("tampered")
    assert cli("artifact", "get", "rep", "out2") == 1
    assert "doesn't match its manifest" in capsys.readouterr().err


def test_a_zip_holds_the_files_by_path(tmp_path) -> None:
    made = tmp_path / "made" / "rep" / "d"
    made.mkdir(parents=True)
    (made / "a.txt").write_text("one")
    store = tmp_path / "store"
    artifacts.keep(tmp_path / "made", store)
    z = artifacts.open_zip(store, "rep")
    assert z is not None
    with zipfile.ZipFile(z) as zf:
        assert zf.namelist() == ["d/a.txt"]
    z.unlink()
    assert artifacts.open_zip(store, "../rep") is None
    assert artifacts.open_zip(store, "other") is None


@pytest.fixture
def world(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    ds = make_collection("study")
    rec = ctx.record_svc.add("study", "doc", {"title": "t"})
    ctx.commit()

    def go(steps: list[dict[str, Any]], keeper: Any = None):
        wf = WorkflowDef.model_validate({"name": "w", "steps": steps})
        wf_ctx = WorkflowContext(
            record=rec,
            dataset=ds,
            _app_ctx=ctx,
            step_runner=LocalStepRunner(),
            workflow_name="w",
            keep_artifacts=keeper,
        )
        return executor.run(wf, wf_ctx, {})

    return go


def test_a_later_step_in_the_same_job_gets_an_artifact(world, tmp_path) -> None:
    out = tmp_path / "got"
    world(
        [
            {
                "id": "a",
                "run": {
                    "command": "echo data > r.txt; civex artifact upload rep r.txt"
                },
            },
            {"id": "b", "run": {"command": f"civex artifact get rep {out}"}},
        ]
    )
    assert (out / "r.txt").read_text() == "data\n"


def test_a_later_job_gets_an_earlier_jobs_artifact_and_the_run_keeps_it(
    world, tmp_path
) -> None:
    out = tmp_path / "got"
    seen: list[dict[str, Any]] = []

    def keeper(store: Path) -> None:
        seen.extend(artifacts.list_artifacts(store))

    world(
        [
            {
                "id": "a",
                "run": {
                    "command": "mkdir -p o; echo x > o/f; civex artifact upload rep o; "
                    'printf 1 > "$CIVEX_OUT/v"',
                    "outputs": ["v"],
                },
            },
            # `if:` on a: a new job (its own workspace), run after a
            {
                "id": "b",
                "if": "a.v == '1'",
                "run": {"command": f"civex artifact get rep {out}"},
            },
        ],
        keeper,
    )
    assert (out / "o" / "f").read_text() == "x\n"
    assert [(a["name"], a["size"]) for a in seen] == [("rep", 2)]


def test_a_failed_job_still_keeps_what_it_uploaded(world) -> None:
    seen: list[str] = []
    with pytest.raises(Exception):
        world(
            [
                {
                    "id": "a",
                    "run": {
                        "command": "echo x > f; civex artifact upload log f; exit 3"
                    },
                }
            ],
            lambda store: seen.extend(
                a["name"] for a in artifacts.list_artifacts(store)
            ),
        )
    assert seen == ["log"]


def _local_project(root: Path, runner: Any = None):
    from civex.config import FileConfigStore, load_config_at
    from civex.domain import features, permissions as p
    from civex.domain.permissions import Permissions
    from civex.project import Project

    return Project(
        config=load_config_at(root),
        config_store=FileConfigStore(root),
        actor="me",
        permissions=Permissions.of(p.READ, p.WRITE_RECORDS),
        features=frozenset({features.WORKFLOW_RUNS}),
        step_runner=runner,
    )


def test_a_local_run_keeps_artifacts_beside_its_record(tmp_path) -> None:
    from civex.config import load_config_at
    from civex.context import build_context, build_local_context
    from civex.project import scaffold_project
    from civex.workflows.run import run_pending

    root = tmp_path / "p"
    scaffold_project(root)
    owner = build_local_context(load_config_at(root))
    owner.schema_svc.create("sample")
    owner.dataset_svc.create("c")
    rec = owner.record_svc.add("c", "sample", {})
    owner.commit()
    wf = WorkflowDef.model_validate(
        {
            "name": "rep",
            "runs_on": "device",
            "steps": [
                {
                    "id": "s",
                    "run": {
                        "command": "echo hi > r.txt; civex artifact upload report r.txt"
                    },
                }
            ],
        }
    )
    ctx = build_context(_local_project(root))
    job = ctx.job_svc.enqueue_run(wf, [rec], place="device")
    ctx.commit()
    ctx.close()
    (run,) = run_pending(_local_project(root), workflows={"rep": wf}, place="device")
    assert run.status == "completed", run.error
    store = artifacts.local_root(owner.config.civex_dir, str(job.id))
    (m,) = artifacts.list_artifacts(store)
    assert (m["name"], m["size"]) == ("report", 3)

    owner.close()


def test_the_jobs_api_lists_and_downloads_a_runs_artifacts(
    project_dir, ctx, make_schema, make_collection
) -> None:
    from fastapi.testclient import TestClient

    from civex.server.app import create_app

    make_schema("sample", fields=[("label", "string")])
    make_collection("c")
    rec = ctx.record_svc.add("c", "sample", {"label": "x"})
    job = ctx.job_svc.enqueue_manual("w", rec)
    ctx.commit()
    made = project_dir / "made" / "rep"
    made.mkdir(parents=True)
    (made / "a.txt").write_text("hello")
    artifacts.keep(
        project_dir / "made", artifacts.local_root(ctx.config.civex_dir, str(job.id))
    )
    client = TestClient(create_app())
    (row,) = client.get(f"/api/jobs/{job.id}/artifacts").json()
    assert (row["name"], row["size"], row["files"]) == ("rep", 5, 1)
    got = client.get(f"/api/jobs/{job.id}/artifacts/rep")
    assert got.status_code == 200
    assert got.headers["content-type"] == "application/zip"
    import io

    assert zipfile.ZipFile(io.BytesIO(got.content)).read("a.txt") == b"hello"
    assert client.get(f"/api/jobs/{job.id}/artifacts/none").status_code == 404
    assert client.get("/api/jobs/not-an-id/artifacts").status_code == 400
    assert client.delete(f"/api/jobs/{job.id}").status_code == 204
    assert not artifacts.local_root(ctx.config.civex_dir, str(job.id)).exists()


def test_a_host_run_detail_carries_its_artifacts() -> None:
    from civex.server.models import WorkflowRunResponse
    from civex.workflows.hosted_runs import HostArtifact, HostRun

    run = HostRun(id="r", workflow="w", status="completed")
    shown = WorkflowRunResponse.from_host(
        run, ["l"], [HostArtifact(name="rep", size=5, url="/dl/rep")]
    )
    assert shown.artifacts and shown.artifacts[0].url == "/dl/rep"
    assert WorkflowRunResponse.from_host(run, []).artifacts is None
