"""Undo this run: everything a workflow run wrote, put back as one event."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from civex.config import load_config
from civex.context import build_local_context


def _world(client: TestClient):
    client.post("/api/schemas", json={"name": "doc", "description": None})
    client.post(
        "/api/schemas/doc/fields",
        json={"name": "title", "type": "string", "required": False},
    )
    client.post("/api/collections", json={"name": "study", "description": None})
    return client.post(
        "/api/collections/study/records",
        json={"schema_name": "doc", "data": {"title": "before"}},
    ).json()["id"]


def test_a_run_is_undone_as_one_event_and_a_run_that_wrote_nothing_says_so(
    client: TestClient,
) -> None:
    rid = _world(client)
    run = str(uuid.uuid4())
    ctx = build_local_context(load_config())
    with ctx.history_svc.batch("workflow", "retitle", run):
        ctx.record_svc.update(rid, {"title": "after"})
    ctx.commit()
    ctx.close()

    plan = client.get(f"/api/runs/{run}/undo")
    assert plan.status_code == 200, plan.text
    assert plan.json()["applied"] == 1 and plan.json()["fields"] == 1
    # The plan changes nothing.
    assert client.get(f"/api/records/{rid}").json()["data"]["title"] == "after"

    done = client.post(f"/api/runs/{run}/undo")
    assert done.status_code == 200, done.text
    assert client.get(f"/api/records/{rid}").json()["data"]["title"] == "before"
    # The batch id lists each record's changed fields.
    page = client.get(f"/api/audit/batches/{plan.json()['batch_id']}")
    assert page.status_code == 200

    nothing = client.post(f"/api/runs/{uuid.uuid4()}/undo")
    assert nothing.status_code == 404 and "nothing to undo" in nothing.text
