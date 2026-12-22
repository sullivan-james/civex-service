"""Trying a workflow on a record made up for the test: it is created inside
the trial's rolled-back transaction, tried on, and nothing of it is kept."""

from __future__ import annotations

import json
import uuid

from fastapi.testclient import TestClient
import pytest

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


_COPY = """\
name: copy-subject
record_schema: doc
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config:
      field: subject
  - id: save
    plugin: civex.set_fields@1
    config:
      field: title
    inputs:
      value: read.value
"""

_ON_CREATE = """\
name: on-create
triggers:
  record_created:
    schema: doc
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config:
      field: subject
"""


def _setup(client: TestClient) -> None:
    client.post("/api/schemas", json={"name": "doc", "description": None})
    for name, kind in (("subject", "string"), ("title", "string"), ("scan", "file")):
        client.post(
            "/api/schemas/doc/fields",
            json={"name": name, "type": kind, "required": False},
        )
    client.post("/api/collections", json={"name": "study", "description": None})


def _count(client: TestClient) -> int:
    got = client.get("/api/collections/study/records").json()
    return len(got if isinstance(got, list) else got["items"])


def _made_up(**data) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "collection": "study",
        "schema_name": "doc",
        "data": data,
    }


def test_a_made_up_record_is_tried_on_and_not_kept(client: TestClient) -> None:
    _setup(client)
    client.put("/api/workflows/on-create", json={"content": _ON_CREATE})
    made = _made_up(subject="Whale song", title="old")

    resp = client.post(
        "/api/workflows/try-many", json={"content": _COPY, "made_up": made}
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["sampled"] is False
    [trial] = body["trials"]
    assert trial["made_up"] is True
    assert trial["record_id"] == made["id"]
    # Seen as a change to the made-up record, not as making it.
    [change] = trial["result"]["changes"]
    assert change["action"] == "updated"
    assert [(f["field"], f["before"], f["after"]) for f in change["fields"]] == [
        ("title", "old", "Whale song")
    ]
    # What creating it would start is not this workflow's doing.
    assert trial["result"]["would_start"] == {}
    assert _count(client) == 0
    assert client.get(f"/api/records/{made['id']}").status_code == 404
    assert client.get("/api/jobs").json() == []


def test_a_made_up_record_carries_its_files(client: TestClient) -> None:
    _setup(client)
    made = _made_up(subject="x")
    resp = client.post(
        "/api/workflows/try-many",
        data={"content": _COPY, "made_up": json.dumps(made)},
        files={"made_up.scan": ("scan.txt", b"made-up bytes", "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    [trial] = resp.json()["trials"]
    assert trial["made_up"] is True and trial["result"]["ok"] is True
    assert _count(client) == 0


def test_a_made_up_record_is_checked_like_any_new_one(client: TestClient) -> None:
    _setup(client)
    made = {**_made_up(), "schema_name": "nothing-like-it"}
    resp = client.post(
        "/api/workflows/try-many", json={"content": _COPY, "made_up": made}
    )
    assert resp.status_code == 404, resp.text
    assert _count(client) == 0


def test_a_made_up_record_cannot_take_a_real_records_id(client: TestClient) -> None:
    _setup(client)
    real = client.post(
        "/api/collections/study/records",
        json={"schema_name": "doc", "data": {"subject": "real"}},
    ).json()["id"]
    made = {**_made_up(subject="fake"), "id": real}
    resp = client.post(
        "/api/workflows/try-many", json={"content": _COPY, "made_up": made}
    )
    assert resp.status_code == 422, resp.text
    assert client.get(f"/api/records/{real}").json()["data"]["subject"] == "real"


def test_a_made_up_record_holds_the_transaction_while_a_step_waits(
    client: TestClient, monkeypatch
) -> None:
    """A step waiting on a host's runner lets go of the transaction only when
    nothing is written yet; the made-up record is, so it must be held."""
    from civex.workflows import executor

    seen: list[bool] = []
    real = executor.run

    def run(wf, wf_ctx, *a, **k):
        seen.append(wf_ctx.wrote)
        return real(wf, wf_ctx, *a, **k)

    monkeypatch.setattr(executor, "run", run)
    _setup(client)
    resp = client.post(
        "/api/workflows/try-many",
        json={"content": _COPY, "made_up": _made_up(subject="s")},
    )
    assert resp.status_code == 200, resp.text
    assert seen == [True]
