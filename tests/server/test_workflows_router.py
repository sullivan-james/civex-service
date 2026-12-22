"""HTTP-level tests for /api/workflows, backed by WorkflowService (CIVEX-54).
No prior test coverage existed for this router -- new coverage, not just
characterization.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


_VALID_YAML = """\
name: parse-audio-dates
description: A workflow
steps:
  - id: step-one
    plugin: civex.value_from_filename@1
    config:
      field: subject
"""


def test_list_workflows_empty(client: TestClient) -> None:
    resp = client.get("/api/workflows")
    assert resp.status_code == 200
    assert resp.json() == []


def test_save_then_list_and_get(client: TestClient) -> None:
    put_resp = client.put(
        "/api/workflows/parse-audio-dates", json={"content": _VALID_YAML}
    )
    assert put_resp.status_code == 200
    body = put_resp.json()
    assert body["name"] == "parse-audio-dates"
    assert body["stem"] == "parse-audio-dates"
    assert body["content"] == _VALID_YAML

    list_resp = client.get("/api/workflows")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1
    assert list_resp.json()[0]["name"] == "parse-audio-dates"

    get_resp = client.get("/api/workflows/parse-audio-dates")
    assert get_resp.status_code == 200
    assert get_resp.json()["content"] == _VALID_YAML


def test_get_workflow_includes_a_readable_step_summary(client: TestClient) -> None:
    """CIVEX-263: the UI renders steps/inputs/outputs without parsing YAML
    itself, so the detail response carries a structured step list alongside
    the raw `content`."""
    content = """\
name: two-step
description: A workflow
triggers:
  record_created:
    schema: doc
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
    client.put("/api/workflows/two-step", json={"content": content})
    resp = client.get("/api/workflows/two-step")
    assert resp.status_code == 200
    body = resp.json()
    assert body["step_list"] == [
        {
            "id": "read",
            "plugin": "civex.value_from_filename@1",
            "config": {"field": "subject"},
            "inputs": {},
            "condition": None,
            "run": None,
        },
        {
            "id": "save",
            "plugin": "civex.set_fields@1",
            "config": {"field": "title"},
            "inputs": {"value": "read.value"},
            "condition": None,
            "run": None,
        },
    ]
    assert body["triggers"] == {
        "record_created": {
            "schema_name": "doc",
            "fields": None,
            "workflow": None,
            "when": None,
        }
    }


def test_save_rejects_bad_stem(client: TestClient) -> None:
    resp = client.put("/api/workflows/bad stem!", json={"content": _VALID_YAML})
    assert resp.status_code == 422


def test_save_rejects_invalid_yaml(client: TestClient) -> None:
    resp = client.put(
        "/api/workflows/parse-audio-dates", json={"content": "not: [valid"}
    )
    assert resp.status_code == 422
    assert isinstance(resp.json()["detail"], str)


def test_save_rejects_a_contract_violation_with_structured_per_step_errors(
    client: TestClient,
) -> None:
    """CIVEX-109: a plugin/config/input-reference violation returns a list
    of {step, message} instead of one flattened exception string, so a UI
    can point at the offending step directly."""
    resp = client.put(
        "/api/workflows/broken",
        json={
            "content": """\
name: broken
steps:
  - id: one
    plugin: civex.value_from_filename@1
    config:
      field: subject
      fileds: subject
"""
        },
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail == [
        {
            "step": "one",
            "message": (
                "Step 'one' config has unknown key 'fileds' for plugin "
                "'civex.value_from_filename@1' (accepts: date_format, field, output_type, pattern). "
                "Remove 'fileds' from this step's settings, or rename it to one of those."
            ),
        }
    ]


def test_get_unknown_stem_returns_404(client: TestClient) -> None:
    resp = client.get("/api/workflows/ghost")
    assert resp.status_code == 404


def test_delete_removes_workflow(client: TestClient) -> None:
    client.put("/api/workflows/parse-audio-dates", json={"content": _VALID_YAML})
    del_resp = client.delete("/api/workflows/parse-audio-dates")
    assert del_resp.status_code == 204
    assert client.get("/api/workflows").json() == []


def test_delete_unknown_stem_returns_404(client: TestClient) -> None:
    resp = client.delete("/api/workflows/ghost")
    assert resp.status_code == 404


def test_run_unknown_workflow_returns_404(client: TestClient) -> None:
    resp = client.post("/api/workflows/ghost/run", json={"record_id": "x"})
    assert resp.status_code == 404


def test_run_with_a_files_input_actually_seeds_input_data(client: TestClient) -> None:
    """A manual run posted as multipart/form-data with an uploaded file must
    reach the executor as __input__.<name> -- `await request.form()` on a raw
    Starlette `Request` hands back `starlette.datastructures.UploadFile`
    instances, not `fastapi.UploadFile` (a subclass of it), so isinstance
    checks against the wrong one silently drop every uploaded file."""
    import io

    content = """\
name: import-files
inputs:
  files:
    type: files
steps:
  - id: save
    plugin: civex.set_fields@1
    config:
      field: attachments
    inputs:
      value: __input__.files
"""
    client.put("/api/workflows/import-files", json={"content": content})
    client.post("/api/schemas", json={"name": "doc", "description": None})
    client.post(
        "/api/schemas/doc/fields",
        json={"name": "attachments", "type": "file_list", "required": False},
    )
    client.post("/api/collections", json={"name": "study", "description": None})
    rec_resp = client.post(
        "/api/collections/study/records",
        json={"schema_name": "doc", "data": {}},
    )
    record_id = rec_resp.json()["id"]

    resp = client.post(
        "/api/workflows/import-files/run",
        data={"record_id": record_id},
        files=[("files", ("f.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv"))],
    )
    assert resp.status_code == 202

    job = client.get(f"/api/jobs/{resp.json()['id']}").json()
    assert job["status"] == "completed", job
    # The old `inputs: files` was upgraded to a Files step named `files`.
    assert job["step_executions"][0]["plugin"] == "civex.files@1"
    assert job["step_executions"][1]["inputs"]["value"][0]["filename"] == "f.csv"


def test_delete_blocked_by_pending_job_returns_422(client: TestClient) -> None:
    """Enqueues the job directly against the same on-disk project rather
    than via POST .../run -- TestClient executes FastAPI BackgroundTasks
    synchronously before the request returns, so a /run call would drain
    the job to 'completed' before delete ever saw it as pending."""
    from civex.config import load_config
    from civex.context import build_local_context

    client.put("/api/workflows/parse-audio-dates", json={"content": _VALID_YAML})
    client.post("/api/schemas", json={"name": "doc", "description": None})
    client.post(
        "/api/schemas/doc/fields",
        json={"name": "subject", "type": "string", "required": False},
    )
    client.post("/api/collections", json={"name": "study", "description": None})
    rec_resp = client.post(
        "/api/collections/study/records",
        json={"schema_name": "doc", "data": {"subject": "x"}},
    )
    record_id = rec_resp.json()["id"]

    ctx = build_local_context(load_config())
    record = ctx.record_svc.get(record_id)
    ctx.job_svc.enqueue_manual("parse-audio-dates", record)
    ctx.commit()
    ctx.close()

    del_resp = client.delete("/api/workflows/parse-audio-dates")
    # ValidationError now maps to 422 everywhere (see server/errors.py
    # _status_for) rather than this endpoint special-casing it to 409 while
    # every other ValidationError in the API maps to 422.
    assert del_resp.status_code == 422

    force_resp = client.delete("/api/workflows/parse-audio-dates?force=true")
    assert force_resp.status_code == 204


_PER_RECORD = """\
name: stamp
record_schema: doc
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config:
      field: title
"""


def _doc_records(client: TestClient, n: int) -> list[str]:
    client.post("/api/schemas", json={"name": "doc", "description": None})
    client.post(
        "/api/schemas/doc/fields",
        json={"name": "title", "type": "string", "required": False},
    )
    client.post("/api/schemas", json={"name": "note", "description": None})
    client.post("/api/collections", json={"name": "study", "description": None})
    return [
        client.post(
            "/api/collections/study/records",
            json={"schema_name": "doc", "data": {"title": f"t{i}"}},
        ).json()["id"]
        for i in range(n)
    ]


def test_run_many_queues_one_run_per_record_in_one_request(client: TestClient) -> None:
    client.put("/api/workflows/stamp", json={"content": _PER_RECORD})
    ids = _doc_records(client, 3)

    resp = client.post("/api/workflows/stamp/run-many", json={"record_ids": ids})

    assert resp.status_code == 202
    body = resp.json()
    assert [j["record_id"] for j in body["started"]] == ids
    assert body["skipped"] == []
    runs = client.get("/api/jobs").json()
    assert sorted(j["record_id"] for j in runs) == sorted(ids)
    assert {j["status"] for j in runs} == {"completed"}


def test_run_many_says_which_records_it_could_not_run_on_and_why(
    client: TestClient,
) -> None:
    client.put("/api/workflows/stamp", json={"content": _PER_RECORD})
    ids = _doc_records(client, 1)
    note = client.post(
        "/api/collections/study/records", json={"schema_name": "note", "data": {}}
    )
    # (a collection may refuse a schema it doesn't list; only what was made counts)
    wrong = [note.json()["id"]] if note.status_code < 300 else []

    resp = client.post(
        "/api/workflows/stamp/run-many",
        json={"record_ids": [*ids, *wrong, "not-a-record", ids[0]]},
    )

    body = resp.json()
    assert [j["record_id"] for j in body["started"]] == ids  # the repeat is dropped
    reasons = {s["id"]: s["reason"] for s in body["skipped"]}
    assert reasons["not-a-record"] == "No such record."
    for w in wrong:
        assert "Not a doc record" in reasons[w]


def test_run_many_refuses_a_workflow_that_needs_files(client: TestClient) -> None:
    client.put(
        "/api/workflows/needs-files",
        json={
            "content": "name: needs-files\ninputs:\n  files:\n    type: files\n"
            "steps:\n  - id: a\n    plugin: civex.value_from_filename@1\n    config:\n      field: x\n"
        },
    )
    ids = _doc_records(client, 1)

    resp = client.post("/api/workflows/needs-files/run-many", json={"record_ids": ids})

    assert resp.status_code == 422
    assert "files" in resp.json()["detail"]
    assert client.get("/api/jobs").json() == []


def test_run_many_unknown_workflow_is_404(client: TestClient) -> None:
    resp = client.post("/api/workflows/ghost/run-many", json={"record_ids": ["x"]})
    assert resp.status_code == 404


_BATCH = _PER_RECORD.replace(
    "name: stamp",
    "name: stamp-all\nbatch: true\ntriggers:\n  record_created:\n    schema: doc",
)


def _more_docs(client: TestClient, n: int) -> list[str]:
    return [
        client.post(
            "/api/collections/study/records",
            json={"schema_name": "doc", "data": {"title": f"m{i}"}},
        ).json()["id"]
        for i in range(n)
    ]


def test_run_many_on_a_filter_goes_past_500_records(
    client: TestClient, monkeypatch
) -> None:
    from civex.workflows import selection

    monkeypatch.setattr(selection, "PAGE_RECORDS", 100)  # several pages
    client.put("/api/workflows/stamp", json={"content": _PER_RECORD})
    _doc_records(client, 0)
    ids = _more_docs(client, 520)
    other = client.post(
        "/api/collections/study/records", json={"schema_name": "doc", "data": {}}
    ).json()["id"]

    resp = client.post(
        "/api/workflows/stamp/run-many",
        json={
            "schema_name": "doc",
            "collection": "study",
            "filter": {"field": "title", "op": "contains", "value": "m"},
        },
    )

    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["runs"] == 520 and body["records"] == 520
    assert len(body["started"]) == 500  # the answer lists the first 500
    done = [
        *client.get("/api/jobs?limit=500&offset=0").json(),
        *client.get("/api/jobs?limit=500&offset=500").json(),
    ]
    assert other not in {j["record_id"] for j in done}
    assert {j["record_id"] for j in done} <= set(ids)
    assert len(done) == 520


def test_run_many_batch_workflow_splits_by_the_run_limit(
    client: TestClient, monkeypatch
) -> None:
    from civex.services import workflow_job_service
    from civex.workflows import selection

    monkeypatch.setattr(selection, "MAX_RUN_RECORDS", 100)
    monkeypatch.setattr(workflow_job_service, "MAX_RUN_RECORDS", 100)
    put = client.put("/api/workflows/stamp-all", json={"content": _BATCH})
    assert put.status_code == 200, put.text
    _doc_records(client, 0)
    _more_docs(client, 250)

    resp = client.post(
        "/api/workflows/stamp-all/run-many",
        json={"schema_name": "doc", "collection": "study"},
    )

    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["runs"] == 3 and body["records"] == 250
    sizes = sorted(
        len((j["trigger_detail"] or {}).get("record_ids", [j["record_id"]]))
        for j in body["started"]
    )
    assert sizes == [50, 100, 100]


def test_run_many_needs_ids_or_a_kind(client: TestClient) -> None:
    client.put(
        "/api/workflows/any",
        json={
            "content": "name: any\nsteps:\n  - id: r\n    plugin: civex.value_from_filename@1\n"
            "    config:\n      field: title\n"
        },
    )
    assert client.post("/api/workflows/any/run-many", json={}).status_code == 422


def test_run_many_refuses_more_than_the_cap_before_queueing(
    client: TestClient, monkeypatch
) -> None:
    from civex.workflows import selection

    monkeypatch.setattr(selection, "MAX_RUN_MANY_RECORDS", 5)
    client.put("/api/workflows/stamp", json={"content": _PER_RECORD})
    _doc_records(client, 6)

    resp = client.post(
        "/api/workflows/stamp/run-many",
        json={"schema_name": "doc", "collection": "study"},
    )

    assert resp.status_code == 422 and "Narrow the filter" in resp.json()["detail"]
    assert client.get("/api/jobs").json() == []


def test_run_many_ids_can_be_more_than_500(client: TestClient) -> None:
    client.put("/api/workflows/stamp", json={"content": _PER_RECORD})
    _doc_records(client, 0)
    ids = _more_docs(client, 520)
    resp = client.post("/api/workflows/stamp/run-many", json={"record_ids": ids})
    assert resp.status_code == 202 and resp.json()["records"] == 520


def test_a_workflow_that_follows_another_says_which(client: TestClient) -> None:
    content = """\
name: after
record_schema: doc
triggers:
  workflow_finished: {workflow: first, when: finished}
  where: {field: title, op: is_null, value: false}
steps:
  - id: s
    plugin: civex.set_fields@1
    config: {field: title}
"""
    assert (
        client.put("/api/workflows/after", json={"content": content}).status_code == 200
    )
    body = client.get("/api/workflows/after").json()
    assert body["triggers"]["workflow_finished"] == {
        "schema_name": None,
        "fields": None,
        "workflow": "first",
        "when": "finished",
    }
    (row,) = [w for w in client.get("/api/workflows").json() if w["name"] == "after"]
    assert row["runs_on"] == ["after first finishes"]
