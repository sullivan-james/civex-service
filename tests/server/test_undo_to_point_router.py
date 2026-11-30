"""Roll back to a point in history over HTTP: preview, then do it."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _setup(client: TestClient) -> tuple[str, str]:
    client.post("/api/schemas", json={"name": "trial"})
    client.post("/api/schemas/trial/fields", json={"name": "age", "type": "integer"})
    client.post("/api/collections", json={"name": "study"})
    rid = client.post(
        "/api/collections/study/records",
        json={"schema_name": "trial", "data": {"age": 1}},
    ).json()["id"]
    point = client.get("/api/audit", params={"limit": 1}).json()["items"][0]["id"]
    return rid, point


def test_preview_then_roll_back(client: TestClient) -> None:
    rid, point = _setup(client)
    client.patch(f"/api/records/{rid}", json={"data": {"age": 2}})
    client.patch(f"/api/records/{rid}", json={"data": {"age": 3}})

    plan = client.get("/api/audit/revert-after", params={"anchor": point}).json()
    assert plan["applied"] == 2 and plan["records"] == 1 and plan["fields"] >= 1
    assert client.get(f"/api/records/{rid}").json()["data"]["age"] == 3

    done = client.post("/api/audit/revert-after", json={"anchor": point})
    assert done.status_code == 200 and done.json()["left"] == 0
    assert client.get(f"/api/records/{rid}").json()["data"]["age"] == 1

    events = client.get("/api/audit/events").json()["items"]
    undo = [e for e in events if e["batch"] and e["batch"]["kind"] == "undo"]
    assert len(undo) == 1
    again = client.post(f"/api/audit/batches/{undo[0]['batch']['id']}/revert", json={})
    assert again.status_code == 200
    assert client.get(f"/api/records/{rid}").json()["data"]["age"] == 3


def test_bad_and_unknown_anchors(client: TestClient) -> None:
    assert (
        client.get("/api/audit/revert-after", params={"anchor": "x"}).status_code == 400
    )
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        client.post("/api/audit/revert-after", json={"anchor": missing}).status_code
        == 404
    )
