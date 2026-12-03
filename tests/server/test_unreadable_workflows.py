"""A workflow this civex can't read (an older format, a mistake) stays listed
with its name and the first problem, opens as text so it can be fixed and
saved, and never runs: on a computer and on a host."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

from civex.config import load_config_at
from civex.context import build_context
from civex.domain import features as f
from civex.project import Project
from civex.server.app import create_app
from civex.workflows.host import list_definitions, match_triggers

_GOOD = """\
name: Tidy titles
record_schema: doc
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
_OLD = _GOOD.replace("name: Tidy titles", "name: Old one\nruns_on: hub")
HOST = frozenset({f.WORKFLOW_LIBRARY, f.WORKFLOW_RUNS, f.HOSTED_RUNS, f.ACCOUNTS})


def _host(project_dir: Path) -> TestClient:
    app = create_app(features=HOST)
    app.state.project_resolver = lambda request: dataclasses.replace(
        Project.local(load_config_at(project_dir)), features=HOST
    )
    return TestClient(app, raise_server_exceptions=False)


def _check_listed_opened_fixed(client: TestClient) -> None:
    rows = {w["stem"]: w for w in client.get("/api/workflows").json()}
    assert rows["good"]["cant_read"] is None
    old = rows["old"]
    assert old["name"] == "Old one" and old["enabled"] is False
    assert "'runs_on' isn't a workflow setting any more" in old["cant_read"]
    assert "\n" not in old["cant_read"]

    got = client.get("/api/workflows/old")
    assert got.status_code == 200, got.text
    body = got.json()
    assert _OLD in body["content"] and body["cant_read"] == old["cant_read"]

    # it never runs
    assert client.post("/api/workflows/Old one/run", json={}).status_code in (404, 422)
    assert client.post("/api/workflows/old/run", json={}).status_code in (404, 422)

    # fixed and saved, it reads again
    saved = client.put(
        "/api/workflows/old", json={"content": _OLD.replace("runs_on: hub\n", "")}
    )
    assert saved.status_code == 200, saved.text
    rows = {w["stem"]: w for w in client.get("/api/workflows").json()}
    assert rows["old"]["cant_read"] is None and rows["old"]["name"] == "Old one"


def test_a_computer_lists_opens_and_fixes_one_it_cant_read(
    client: TestClient, project_dir: Path
) -> None:
    r = client.put("/api/workflows/good", json={"content": _GOOD})
    assert r.status_code == 200, r.text
    (project_dir / "_civex" / "workflows" / "old.yaml").write_text(
        _OLD, encoding="utf-8"
    )
    _check_listed_opened_fixed(client)


def test_a_host_lists_opens_and_fixes_one_it_cant_read(project_dir: Path) -> None:
    host = _host(project_dir)
    r = host.put("/api/workflows/good", json={"content": _GOOD})
    assert r.status_code == 200, r.text
    assert host.put("/api/workflows/old", json={"content": _GOOD}).status_code == 200
    project = Project.local(load_config_at(project_dir))
    ctx = build_context(project)
    try:  # stored by an older civex: the library refuses such text today
        ctx._session.execute(
            text("UPDATE library_items SET content = :c WHERE name = 'old'"),
            {"c": _OLD},
        )
        ctx.commit()
    finally:
        ctx.close()

    # what a host reads: the broken one is a problem, never a definition, and
    # a trigger scan simply leaves it out
    defs, problems = list_definitions(project)
    assert [d.name for d in defs] == ["Tidy titles"]
    assert "'runs_on' isn't a workflow setting any more" in problems["old"]
    scan = match_triggers(project, defs, 0, place="server")
    assert all(m.workflow != "Old one" for m in scan.matches)

    assert host.get("/api/workflows/old/rules").status_code != 422
    _check_listed_opened_fixed(host)
