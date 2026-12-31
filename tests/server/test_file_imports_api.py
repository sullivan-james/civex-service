"""`/api/file-imports`: scan, propose, check and run a folder import as
background jobs, and refuse it where the host doesn't read local folders."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from civex.domain.features import LOCAL_FEATURES, SERVER_PATH_IMPORT
from civex.server.app import api_routers


def _wait(client: TestClient, job: dict[str, Any]) -> dict[str, Any]:
    for _ in range(200):
        if job["status"] != "running":
            return job
        time.sleep(0.05)
        job = client.get(f"/api/file-imports/jobs/{job['id']}").json()
    raise AssertionError(f"job still running: {job}")


def test_a_folder_comes_in_through_the_api(client: TestClient, tmp_path: Path):
    drive = tmp_path / "drive"
    for rel in ("p1/r_1.dat", "p1/r_2.dat", "p2/r_1.dat"):
        (drive / rel).parent.mkdir(parents=True, exist_ok=True)
        (drive / rel).write_bytes(rel.encode())
    assert client.post("/api/collections", json={"name": "runs"}).status_code in (
        200,
        201,
    )

    scan = _wait(
        client,
        client.post("/api/file-imports/scan", json={"folder": str(drive)}).json(),
    )
    assert scan["status"] == "done", scan
    assert scan["result"]["files"] == 3

    layout = client.post(
        "/api/file-imports/layout", json={"samples": scan["result"]["samples"]}
    ).json()
    (folder,), files = layout["folders"], layout["files"][0]
    parts = {"p": folder, files["parts"][0]["name"]: files["parts"][0]}
    rules = [
        {**part["readings"][0]["rule"], "field": name, "create": True}
        for name, part in parts.items()
    ]
    assert set(parts) == {"p", "r"}
    spec = {
        "name": "Runs",
        "collection": "runs",
        "kind": "run",
        "kind_label": "Run",
        "file_field": "data",
        "create_file_field": True,
        "rules": rules,
    }
    check = _wait(
        client,
        client.post(
            "/api/file-imports/check", json={"spec": spec, "folder": str(drive)}
        ).json(),
    )
    assert check["result"]["files"] == 3 and check["result"]["problems"] == []

    run = _wait(
        client,
        client.post(
            "/api/file-imports/runs", json={"spec": spec, "folder": str(drive)}
        ).json(),
    )
    assert run["status"] == "done", run
    assert run["result"]["counts"] == {"added": 3}
    listed = client.get("/api/file-imports/runs").json()
    assert listed[0]["id"] == run["run_id"] and listed[0]["status"] == "done"

    saved = client.post("/api/file-imports/saved", json=spec)
    assert saved.status_code == 201
    assert client.get("/api/file-imports").json()[0]["key"] == "runs"


def test_a_folder_that_is_not_here_is_refused(client: TestClient, tmp_path: Path):
    got = client.post("/api/file-imports/scan", json={"folder": str(tmp_path / "no")})
    assert got.status_code == 422


def test_only_where_local_folders_are_read():
    hosted = LOCAL_FEATURES - {SERVER_PATH_IMPORT}
    paths = {r.prefix for r, _ in api_routers(hosted)}
    assert "/file-imports" not in paths
    assert "/file-imports" in {r.prefix for r, _ in api_routers(LOCAL_FEATURES)}
