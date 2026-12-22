"""Trying a workflow on a record keeps nothing, and says what it would do;
a workflow switched off starts no runs by itself."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


_COPY = """\
format: 2
name: copy-subject
triggers:
  record_updated:
    schema: doc
    fields: [subject]
steps:
  - id: read
    uses: civex/records
    config: {fields: [subject]}
    gives: {rows: {slot: records}}
  - id: save
    uses: civex/save
    gets: [rows]
    config: {schema: doc, columns: {subject: title}}
"""


def _record(client: TestClient, **data) -> str:
    client.post("/api/schemas", json={"name": "doc", "description": None})
    for name in ("subject", "title"):
        client.post(
            "/api/schemas/doc/fields",
            json={"name": name, "type": "string", "required": False},
        )
    client.post("/api/collections", json={"name": "study", "description": None})
    resp = client.post(
        "/api/collections/study/records",
        json={"schema_name": "doc", "data": data},
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["id"]


def _jobs(client: TestClient) -> list[dict]:
    return client.get("/api/jobs").json()


def test_a_trial_says_what_would_change_and_keeps_nothing(client: TestClient) -> None:
    rid = _record(client, subject="Whale song", title="old")
    resp = client.post("/api/workflows/try", json={"content": _COPY, "record_id": rid})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert [s["status"] for s in body["steps"]] == ["success", "success"]
    [change] = body["changes"]
    assert change["action"] == "updated"
    assert change["record_id"] == rid
    assert [(f["field"], f["before"], f["after"]) for f in change["fields"]] == [
        ("title", "old", "Whale song")
    ]
    # Nothing stayed: not the value, and not a run.
    record = client.get(f"/api/records/{rid}").json()
    assert record["data"]["title"] == "old"
    assert _jobs(client) == []


def test_a_trial_names_the_runs_its_saves_would_start(client: TestClient) -> None:
    rid = _record(client, subject="a", title="b")
    client.put("/api/workflows/copy-subject", json={"content": _COPY})
    # A workflow that saves the field copy-subject watches.
    setter = """\
format: 2
name: set-subject
steps:
  - id: save
    uses: civex/save
    config: {fields: {subject: other}}
"""
    resp = client.post("/api/workflows/try", json={"content": setter, "record_id": rid})
    assert resp.status_code == 200, resp.text
    assert resp.json()["would_start"] == {"copy-subject": 1}
    assert _jobs(client) == []


def test_a_failing_step_is_reported_not_raised(client: TestClient) -> None:
    rid = _record(client, subject="a")
    broken = _COPY.replace("{fields: [subject]}", "{collection: study}")
    resp = client.post("/api/workflows/try", json={"content": broken, "record_id": rid})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["step"] == "read"
    assert body["changes"] == []


def test_a_trial_checks_the_yaml_like_a_save(client: TestClient) -> None:
    rid = _record(client)
    resp = client.post(
        "/api/workflows/try",
        json={
            "content": _COPY.replace("civex/records", "civex/nope"),
            "record_id": rid,
        },
    )
    assert resp.status_code == 422
    assert isinstance(resp.json()["detail"], list)


def test_switching_off_stops_triggers_but_not_a_manual_run(client: TestClient) -> None:
    rid = _record(client, subject="a")
    commented = "# kept\n" + _COPY
    client.put("/api/workflows/copy-subject", json={"content": commented})

    resp = client.patch("/api/workflows/copy-subject", json={"enabled": False})
    assert resp.status_code == 200, resp.text
    assert resp.json()["enabled"] is False
    assert resp.json()["content"].startswith("# kept\n")
    assert client.get("/api/workflows").json()[0]["enabled"] is False

    client.patch(f"/api/records/{rid}", json={"data": {"subject": "b"}})
    assert _jobs(client) == []

    run = client.post("/api/workflows/copy-subject/run", json={"record_id": rid})
    assert run.status_code == 202

    resp = client.patch("/api/workflows/copy-subject", json={"enabled": True})
    assert "enabled: true\n" in resp.json()["content"]
    assert resp.json()["content"].count("enabled:") == 1


def test_trying_on_the_latest_records_needs_no_choice_and_keeps_nothing(
    client: TestClient,
) -> None:
    first = _record(client, subject="one", title="x")
    later = []
    for subject in ("two", "three"):
        resp = client.post(
            "/api/collections/study/records",
            json={"schema_name": "doc", "data": {"subject": subject, "title": "x"}},
        )
        later.append(resp.json()["id"])
    # The first record changed last, so it is tried first.
    client.patch(
        f"/api/records/{first}", json={"data": {"subject": "one!", "title": "x"}}
    )

    resp = client.post("/api/workflows/try-many", json={"content": _COPY, "sample": 2})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["sampled"] is True
    assert [t["record_id"] for t in body["trials"]] == [first, later[1]]
    afters = [t["result"]["changes"][0]["fields"][0]["after"] for t in body["trials"]]
    assert afters == ["one!", "three"]
    for rid in [first, *later]:
        assert client.get(f"/api/records/{rid}").json()["data"]["title"] == "x"
    assert _jobs(client) == []


def test_trying_on_named_records_says_where_it_cannot_run(client: TestClient) -> None:
    rid = _record(client, subject="a", title="b")
    resp = client.post(
        "/api/workflows/try-many",
        json={"content": _COPY, "record_ids": [rid, "ffffffff"]},
    )
    assert resp.status_code == 200, resp.text
    trials = resp.json()["trials"]
    assert trials[0]["result"]["ok"] is True
    assert trials[1]["problem"] == "No such record."


def test_a_trial_refuses_a_script_path_outside_civex(client: TestClient) -> None:
    rid = _record(client, subject="x", title="old")
    bad = client.post(
        "/api/workflows/try",
        json={"content": _COPY, "record_id": rid, "scripts": {"../x.py": "pass\n"}},
    )
    assert bad.status_code == 422
    ok = client.post(
        "/api/workflows/try",
        json={"content": _COPY, "record_id": rid, "scripts": {"steps/a.py": "pass\n"}},
    )
    assert ok.status_code == 200, ok.text


def test_a_step_script_is_read_and_saved_next_to_the_workflows(
    client: TestClient,
) -> None:
    assert client.get("/api/workflows/scripts/steps/a.py").json()["content"] is None
    saved = client.put("/api/workflows/scripts/steps/a.py", json={"content": "x = 1\n"})
    assert saved.status_code == 200
    assert (
        client.get("/api/workflows/scripts/steps/a.py").json()["content"] == "x = 1\n"
    )
    assert client.put(
        "/api/workflows/scripts/../a.py", json={"content": ""}
    ).status_code in (404, 422)
    assert (
        client.put(
            "/api/workflows/scripts/workflows/a.yaml", json={"content": ""}
        ).status_code
        == 422
    )


def test_a_trial_names_files_only_on_the_server(
    client: TestClient, monkeypatch
) -> None:
    """The same answer the trial itself gives (`sync/test_workflow_remote_files`)."""
    from civex.domain.exceptions import StepExecutionError
    from civex.workflows import remote_files

    away = {"sha256": "a" * 64, "filename": "scan.csv", "size": 8}

    def bring(ctx, files) -> None:
        ctx.files_not_here = [away]
        raise StepExecutionError("scan.csv isn't here", kind="files_not_here")

    monkeypatch.setattr(remote_files, "bring", bring)
    rid = _record(client, subject="Whale song", title="old")
    client.post(
        "/api/schemas/doc/fields",
        json={"name": "scan", "type": "file", "required": False},
    )
    client.patch(
        f"/api/records/{rid}",
        json={"data": {"scan": {"sha256": "a" * 64, "filename": "scan.csv", "size": 8}}},
    )
    reads = """\
format: 2
name: reads
steps:
  - {id: read, uses: civex/records, gives: {held: {slot: files}}}
  - {id: table, uses: civex/table, gets: {files: held}}
"""
    resp = client.post("/api/workflows/try", json={"content": reads, "record_id": rid})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is False and body["error"]["kind"] == "files_not_here"
    assert body["files_not_here"] == [away]
