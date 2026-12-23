"""Values a workflow asks for when it is started (`inputs: {x: {type: value,
default: ...}}`): given with a test, a run or a run on many records, checked,
and the default when left out or blank."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest


_WF = """\
format: 2
name: label
triggers: {record_created: {schema: doc}}
inputs:
  word: {type: value, label: Word, default: plain}
steps:
  - id: say
    run: cp in/word.txt out/said.txt
    gets: [word]
    gives: {said: value}
"""


def _records(client: TestClient, n: int = 1) -> list[str]:
    client.post("/api/schemas", json={"name": "doc", "description": None})
    client.post(
        "/api/schemas/doc/fields",
        json={"name": "title", "type": "string", "required": False},
    )
    client.post("/api/collections", json={"name": "study", "description": None})
    return [
        client.post(
            "/api/collections/study/records",
            json={"schema_name": "doc", "data": {"title": "old"}},
        ).json()["id"]
        for _ in range(n)
    ]


def _tried(client: TestClient, rid: str, **extra) -> object:
    resp = client.post(
        "/api/workflows/try-many",
        json={"content": _WF, "record_ids": [rid], **extra},
    )
    assert resp.status_code == 200, resp.text
    [step] = resp.json()["trials"][0]["result"]["steps"]
    return step["outputs"]["ports"]["said"]["value"]


def test_a_test_takes_the_value_given_else_the_default(client: TestClient) -> None:
    (rid,) = _records(client)
    assert _tried(client, rid) == "plain"
    assert _tried(client, rid, values={"word": "fancy"}) == "fancy"
    assert _tried(client, rid, values={"word": "  "}) == "plain"


def test_a_value_it_does_not_ask_for_or_cannot_hold_is_refused(
    client: TestClient,
) -> None:
    (rid,) = _records(client)
    for values, says in (
        ({"other": "x"}, "isn't a value this workflow asks for"),
        ({"word": ["a"]}, "must be a number, yes/no or text"),
    ):
        resp = client.post(
            "/api/workflows/try-many",
            json={"content": _WF, "record_ids": [rid], "values": values},
        )
        assert resp.status_code == 422 and says in resp.text


def test_the_list_says_what_it_asks_for_and_its_default(client: TestClient) -> None:
    _records(client)
    client.put("/api/workflows/label", json={"content": _WF})
    [wf] = client.get("/api/workflows").json()
    assert wf["inputs"]["word"] == {
        "type": "value",
        "label": "Word",
        "description": None,
        "default": "plain",
    }


def test_a_run_and_a_run_on_many_take_the_values(client: TestClient) -> None:
    ids = _records(client, 3)
    client.put("/api/workflows/label", json={"content": _WF})
    r = client.post(
        "/api/workflows/label/run",
        json={"record_id": ids[0], "values": {"word": "one"}},
    )
    assert r.status_code == 202, r.text
    r = client.post(
        "/api/workflows/label/run-many",
        json={"record_ids": ids[1:], "values": {"word": "many"}},
    )
    assert r.status_code == 202, r.text
    jobs = [
        client.get(f"/api/jobs/{j['id']}").json()
        for j in client.get("/api/jobs").json()
    ]
    said = [j["step_executions"][0]["outputs"]["ports"]["said"]["value"] for j in jobs]
    assert sorted(said) == ["many", "one"]  # one run holds the many
    r = client.post(
        "/api/workflows/label/run-many",
        json={"record_ids": ids, "values": {"nope": 1}},
    )
    assert r.status_code == 422
