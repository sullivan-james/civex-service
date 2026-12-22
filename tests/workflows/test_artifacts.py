"""Artifacts: the `civex artifact` command, the manifest, and reading what older
runs kept."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from civex.workflows import artifacts, step_cli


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


def test_kept_artifacts_are_listed_and_odd_names_left_out(tmp_path) -> None:
    made = tmp_path / "made"
    for name in ("rep", "bad name"):
        (made / name).mkdir(parents=True)
        (made / name / "a.txt").write_text("one")
    store = tmp_path / "store"
    (kept,) = artifacts.keep(made, store)
    assert kept["name"] == "rep" and not (store / "bad name").exists()
    assert [a["name"] for a in artifacts.list_artifacts(store)] == ["rep"]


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
