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
    for rel in ("p1/r_1.dat", "p1/r_2.dat", "p2/r_3.dat"):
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

    spec = {
        "name": "Runs",
        "collection": "runs",
        "tree": {
            "": [
                {
                    "how": "all",
                    "parts": [
                        {
                            "goes": "file",
                            "kind": "run",
                            "field": "data",
                            "kind_label": "Run",
                            "create": True,
                        }
                    ],
                }
            ]
        },
    }
    look = client.post(
        "/api/file-imports/look", json={"scan": scan["id"], "spec": spec}
    ).json()
    assert "tree" not in scan["result"] or not scan["result"]["tree"]["kids"]
    assert (look["found"]["placed"], look["found"]["open"]) == (3, 0)
    assert [i["name"] for i in look["found"]["groups"][0]["items"]] == ["p1", "p2"]
    number = look["names"]["run"][0]["readings"][0]["rule"]
    spec["names"] = {"run": [{**number, "field": "number", "create": True}]}
    gone = client.post("/api/file-imports/look", json={"scan": "no", "spec": spec})
    assert gone.status_code == 404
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
    kept = client.get("/api/file-imports").json()[0]
    assert kept["key"] == "runs" and kept["spec"]["tree"][""][0]["how"] == "all"


def test_a_folder_that_is_not_here_is_refused(client: TestClient, tmp_path: Path):
    got = client.post("/api/file-imports/scan", json={"folder": str(tmp_path / "no")})
    assert got.status_code == 422


def test_only_where_local_folders_are_read():
    hosted = LOCAL_FEATURES - {SERVER_PATH_IMPORT}
    paths = {r.prefix for r, _ in api_routers(hosted)}
    assert "/file-imports" not in paths
    assert "/file-imports" in {r.prefix for r, _ in api_routers(LOCAL_FEATURES)}


def test_a_preview_is_a_collection_to_look_through_and_change(
    client: TestClient, tmp_path: Path
):
    drive = tmp_path / "drive"
    for rel in ("p1/r_1.dat", "p2/r_2.dat"):
        (drive / rel).parent.mkdir(parents=True, exist_ok=True)
        (drive / rel).write_bytes(rel.encode())
    client.post("/api/collections", json={"name": "runs"})
    client.post("/api/schemas", json={"name": "run"})
    for name, dtype in (("number", "integer"), ("data", "file"), ("site", "string")):
        client.post(
            "/api/schemas/run/fields",
            json={"name": name, "type": dtype, "required": name == "site"},
        )
    dest = {"goes": "file", "kind": "run", "field": "data"}
    spec = {
        "name": "Runs",
        "collection": "runs",
        "tree": {
            "": [{"how": "pattern", "file": True, "match": "*.dat", "parts": [dest]}]
        },
        "names": {
            "run": [
                {"field": "number", "dtype": "integer", "shape": "r_{1}.*", "part": 0}
            ]
        },
    }
    body = {"spec": spec, "folder": str(drive)}
    scan = _wait(
        client,
        client.post("/api/file-imports/scan", json={"folder": str(drive)}).json(),
    )
    ask = {"scan": scan["id"], "spec": spec}
    look = client.post("/api/file-imports/look", json=ask).json()
    assert look["read"]["run"]["number"] == {"examples": [1, 2], "reads": 2, "of": 2}
    view = client.post("/api/file-imports/view", json={**ask, "opened": ["p1"]}).json()
    assert [x["path"] for x in view["lines"]] == ["p1", "p1/r_1.dat", "p2"]

    job = _wait(client, client.post("/api/file-imports/preview", json=body).json())
    assert job["status"] == "done", job["error"]
    made = job["result"]
    api = f"/previews/{made['id']}/api"
    records = client.get(f"{api}/collections/runs/records").json()
    items = records["items"] if isinstance(records, dict) else records
    assert sorted(r["data"]["number"] for r in items) == [1, 2]
    page = client.get(f"{made['url']}")
    assert page.status_code in (200, 503), page.text  # 503: no built page here
    state = f"/api/file-imports/preview/{made['id']}"
    assert client.get(state).json()["missing"] == [
        {"kind": "run", "field": "site", "records": 2}
    ]
    for r in items:
        done = client.patch(
            f"{api}/records/{r['id']}", json={"data": {**r["data"], "site": "A"}}
        )
        assert done.status_code == 200, done.text
    assert client.get(state).json()["missing"] == []
    # Nothing else can be written there, and the project has none of it.
    for method, path in (
        ("POST", "/collections"),
        ("POST", "/schemas"),
        ("DELETE", "/schemas/run"),
        ("DELETE", "/collections/runs"),
        ("PATCH", "/settings/x"),
    ):
        assert client.request(method, api + path, json={}).status_code == 403, path
    real = client.get("/api/collections/runs/records").json()
    assert (real["items"] if isinstance(real, dict) else real) == []
    assert client.delete("/api/file-imports/preview").status_code == 204
    assert client.get(f"{api}/collections").status_code == 404
