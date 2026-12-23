"""Files in a workflow's folder that are not editable text (a JAR, a model): decided by
what they hold, kept as plain files on a machine and by hash in the object store on a host,
streamed, bounded, freed with their last version."""

from __future__ import annotations

import asyncio
import dataclasses
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from civex.config import load_config_at
from civex.context import build_context
from civex.domain import features as f
from civex.domain.library import SCRIPT, is_binary, megabytes
from civex.project import Project
from civex.server.app import create_app
from civex.workflows import workspace
from civex.workflows.contract import stage
from civex.workflows.ports import PortStore

JAR = b"PK\x03\x04\x00\x00" + bytes(range(256)) * 40  # NUL bytes: not text
HOST = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.ACCOUNTS})
URL = "/api/workflows/files/"


def _client(project_dir: Path, features=HOST, **limits) -> TestClient:
    config = load_config_at(project_dir)
    for k, v in limits.items():
        setattr(config.workflows, k, v)
    app = create_app(features=features)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(config), features=features
    )
    return TestClient(app, raise_server_exceptions=False)


def _blocks(n: int, size: int = 1024 * 1024):
    block = b"\x00" * size
    for _ in range(n):
        yield block


def test_text_or_binary_is_decided_by_the_content_not_the_name(
    project_dir: Path,
) -> None:
    c = _client(project_dir)
    text = c.put(URL + "steps/clean/helper.py", content=b"print('hi')\n")
    assert text.status_code == 200 and text.json()["binary"] is False
    odd = c.put(
        URL + "steps/clean/data.jar",
        content=b"plain words, so text, but not a script name",
    )
    assert (
        odd.json()["binary"] is True
    )  # text, yet no editable script name: a file to download
    jar = c.put(URL + "steps/clean/lib/tool.jar", content=JAR)
    assert jar.json() == {
        "path": "steps/clean/lib/tool.jar",
        "binary": True,
        "size": len(JAR),
        "version": 1,
    }
    fake_py = c.put(URL + "steps/clean/model.py", content=b"\x00\x01 not python at all")
    assert fake_py.json()["binary"] is True  # a `.py` that holds NUL bytes is not text
    listed = c.get("/api/workflows/clean/files").json()
    assert listed["files"] == ["steps/clean/helper.py"]
    assert {b["path"] for b in listed["binaries"]} == {
        "steps/clean/data.jar",
        "steps/clean/lib/tool.jar",
        "steps/clean/model.py",
    }
    got = c.get(URL + "steps/clean/lib/tool.jar")
    assert got.status_code == 200 and got.content == JAR
    assert (
        c.delete("/api/workflows/scripts/steps/clean/lib/tool.jar").status_code == 204
    )
    assert c.get(URL + "steps/clean/lib/tool.jar").status_code == 404


def test_limits_say_the_size_in_mb_and_are_refused_up_front_and_while_streaming(
    project_dir: Path,
) -> None:
    c = _client(project_dir, max_file_mb=1, max_files_mb=2)
    too_big = c.put(
        URL + "steps/w/a.bin", content=_blocks(2)
    )  # 2 MB, streamed, no Content-Length
    assert (
        too_big.status_code == 413
        and "Files in a workflow can be up to 1 MB" in too_big.text
    )
    declared = c.put(
        URL + "steps/w/a.bin",
        content=b"\x00" * 10,
        headers={"content-length": str(5 * 1024 * 1024)},
    )
    assert (
        declared.status_code == 413
    )  # said in the header: refused before any byte is read
    understated = c.put(
        URL + "steps/w/a.bin", content=_blocks(2), headers={"content-length": "10"}
    )
    assert (
        understated.status_code == 413
        and "longer than its Content-Length" in understated.text
    )
    assert (
        c.put(URL + "steps/w/a.bin", content=b"\x00" * (900 * 1024)).status_code == 200
    )
    assert (
        c.put(URL + "steps/w/b.bin", content=b"\x00" * (900 * 1024)).status_code == 200
    )
    third = c.put(
        URL + "steps/w/c.bin", content=b"\x00" * (900 * 1024)
    )  # 2.7 MB together
    assert third.status_code == 413 and "can be up to 2 MB together" in third.text
    assert megabytes(100 * 1024 * 1024) == "100 MB"


def test_replacing_a_file_and_pruning_its_old_version_frees_the_old_bytes(
    project_dir: Path,
) -> None:
    config = load_config_at(project_dir)
    project = dataclasses.replace(Project.local(config), features=HOST)
    ctx = build_context(project)

    async def one(data: bytes):
        async def gen():
            yield data

        return await ctx.library_svc.put_file("steps/w/tool.jar", gen())

    try:
        first = asyncio.run(one(b"\x00first jar"))
        second = asyncio.run(one(b"\x00second jar, replaced"))
        ctx.commit()
        assert (first.version, second.version) == (
            1,
            2,
        ) and first.sha256 != second.sha256
        assert ctx.file_svc.exists(first.sha256) and ctx.file_svc.exists(second.sha256)
        # a version that exists keeps its bytes: collecting now frees nothing of either,
        # nor once every reference has been worked out again
        ctx.gc_svc.rebuild_references()
        ctx.gc_svc.run(dry_run=False, grace_days=0)
        assert ctx.file_svc.exists(first.sha256) and ctx.file_svc.exists(second.sha256)
        ctx.library_svc._repo.prune(SCRIPT, "steps/w/tool.jar", 1, set())  # noqa: SLF001
        ctx.commit()
        report = ctx.gc_svc.run(dry_run=False, grace_days=0)
        assert first.sha256 in {o.sha256 for o in report.deleted}
        assert not ctx.file_svc.exists(first.sha256) and ctx.file_svc.exists(
            second.sha256
        )
        ctx.library_svc.withdraw(
            None, SCRIPT, "steps/w/tool.jar"
        )  # the last version goes
        ctx.commit()
        ctx.gc_svc.run(dry_run=False, grace_days=0)
        assert not ctx.file_svc.exists(second.sha256)
    finally:
        ctx.close()


def test_a_plain_folder_with_a_jar_works_unchanged(
    project_dir: Path, tmp_path: Path
) -> None:
    folder = project_dir / "_civex" / "steps" / "clean"
    (folder / "lib").mkdir(parents=True)
    (folder / "lib" / "tool.jar").write_bytes(JAR)
    (folder / "run.py").write_text("print('hi')\n")
    civex_dir = project_dir / "_civex"
    assert workspace.read_folder(civex_dir, "clean") == {
        "steps/clean/run.py": "print('hi')\n"
    }
    bins = workspace.read_folder_binaries(civex_dir, "clean")
    assert list(bins) == ["steps/clean/lib/tool.jar"] and bins[
        "steps/clean/lib/tool.jar"
    ]["size"] == len(JAR)
    store = PortStore(tmp_path / "store")
    text = workspace.read_folder(civex_dir, "clean")
    entries, _ = workspace.checked_out("clean", text, bins, store)
    work = tmp_path / "work"
    stage({"inputs": entries}, store.path, work)
    assert (work / "lib" / "tool.jar").read_bytes() == JAR
    assert (work / "run.py").exists()
    assert is_binary(JAR[:8192], len(JAR))


def test_a_host_names_the_file_by_hash_and_size_only(
    project_dir: Path,
) -> None:
    c = _client(project_dir)
    saved = c.put(URL + "steps/clean/lib/tool.jar", content=JAR).json()
    ctx = build_context(
        dataclasses.replace(Project.local(load_config_at(project_dir)), features=HOST)
    )
    try:
        bins = ctx.library_svc.workflow_binaries("clean")
        assert bins["steps/clean/lib/tool.jar"]["size"] == len(JAR)
        store = PortStore(project_dir / "store")
        ((entry,), _) = workspace.checked_out("clean", {}, bins, store)
        assert entry["path"] == "lib/tool.jar" and len(entry["sha256"]) == 64
        assert entry["size"] == saved["size"] and "source" not in entry
        assert not store.has(entry["sha256"])  # fetched only when it is asked for
    finally:
        ctx.close()


def test_a_150_mb_upload_streams_in_bounded_memory(project_dir: Path) -> None:
    out = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("_binary_files_rss.py")),
            str(project_dir),
            "150",
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=True,
    ).stdout
    facts = dict(kv.split("=") for kv in out.split())
    assert int(facts["size"]) > 149 * 1024 * 1024 and facts["binary"] == "True"
    assert (
        int(facts["grew_kb"]) < 60 * 1024
    )  # peak growth under 60 MB for 150 MB streamed


def test_python_bytecode_caches_are_not_part_of_a_workflows_files(
    project_dir: Path,
) -> None:
    folder = project_dir / "_civex" / "steps" / "clean"
    (folder / "__pycache__").mkdir(parents=True)
    (folder / "__pycache__" / "run.cpython-312.pyc").write_bytes(b"\x00\x01\x02")
    (folder / "run.pyc").write_bytes(b"\x00\x01")
    (folder / "run.py").write_text("print('hi')\n")
    civex_dir = project_dir / "_civex"
    assert list(workspace.read_folder(civex_dir, "clean")) == ["steps/clean/run.py"]
    assert workspace.read_folder_binaries(civex_dir, "clean") == {}
