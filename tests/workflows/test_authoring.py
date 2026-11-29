"""Sampling, schema types, saved test cases, templates and the CLI for them."""

from __future__ import annotations

import sys
import textwrap

import pytest
from typer.testing import CliRunner

from civex.main import app
from civex.workflows.authoring import (
    TEMPLATES,
    parse_cases,
    run_cases,
    sample_records,
    schema_types,
)
from civex.workflows.authoring import tests_path as saved_tests_path
from civex.workflows.definition import parse_workflow

_WF = """
name: tidy
triggers:
  record_created: {schema: doc}
steps:
  - id: s
    plugin: civex.set_fields@1
    config: {fields: {clean: done}}
"""


@pytest.fixture()
def docs(ctx, make_schema, make_collection):
    make_schema(
        "doc", fields=[("title", "string"), ("clean", "string"), ("n", "integer")]
    )
    make_collection("study")
    recs = [ctx.record_svc.add("study", "doc", {"title": f"t{i}"}) for i in range(4)]
    ctx.commit()
    return recs


def test_sample_takes_n_of_the_workflows_records(ctx, docs) -> None:
    assert len(sample_records(ctx, parse_workflow(_WF), 3)) == 3


def test_types_for_python_and_typescript(ctx, docs) -> None:
    py = schema_types(ctx, "doc")
    assert "class Doc(TypedDict" in py and "title: str" in py and "n: int" in py
    ts = schema_types(ctx, "doc", "typescript")
    assert "interface Doc" in ts and "n?: number" in ts


def test_saved_cases_pass_and_fail_and_keep_nothing(ctx, docs) -> None:
    wf = parse_workflow(_WF)
    cases = parse_cases(
        textwrap.dedent(
            """
            - name: sets clean
              fields: {title: x}
              expect: {clean: done}
            - name: wrong expectation
              fields: {title: x}
              expect: {clean: nope}
            """
        )
    )
    before = ctx.record_svc.count("study") if hasattr(ctx.record_svc, "count") else None
    good, bad = run_cases(ctx, wf, cases)
    assert good.ok and not bad.ok and "expected 'nope'" in bad.problems[0]
    assert len(sample_records(ctx, wf, 50)) == 4  # nothing was kept
    assert before is None or ctx.record_svc.count("study") == before


def test_every_template_is_a_valid_workflow() -> None:
    for t in TEMPLATES:
        parse_workflow(t.workflow.replace("SCHEMA", "s").replace("FIELD", "f"))
    assert any("sox" in t.workflow for t in TEMPLATES)


def test_cli_dry_run_sample_test_and_templates(project_dir, ctx, docs) -> None:
    wf_dir = ctx.config.civex_dir / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "tidy.yaml").write_text(_WF)
    tdir = ctx.config.civex_dir / "workflow-tests"
    tdir.mkdir(exist_ok=True)
    saved_tests_path(ctx.config.civex_dir, "tidy").write_text(
        "- name: a\n  fields: {title: x}\n  expect: {clean: done}\n"
    )
    ctx.close()
    runner = CliRunner()
    out = runner.invoke(app, ["workflow", "run", "tidy", "--sample", "2", "--dry-run"])
    assert out.exit_code == 0, out.output
    assert "nothing was kept" in out.output and "2/2" in out.output
    out = runner.invoke(app, ["workflow", "test"])
    assert out.exit_code == 0 and "a" in out.output, out.output
    out = runner.invoke(
        app,
        ["workflow", "templates", "clean-text", "--schema", "doc", "--field", "title"],
    )
    assert out.exit_code == 0, out.output
    assert (wf_dir / "clean-text.yaml").exists()
    assert (ctx.config.civex_dir / "steps" / "clean-text.py").exists()
    assert runner.invoke(app, ["workflow", "run", "tidy"]).exit_code == 1


def test_authoring_api(project_dir, ctx, docs) -> None:
    from fastapi.testclient import TestClient

    from civex.server.app import create_app

    wf_dir = ctx.config.civex_dir / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "tidy.yaml").write_text(_WF)
    client = TestClient(create_app())
    ids = [t["id"] for t in client.get("/api/workflows/templates").json()]
    assert "resample-audio" in ids
    types = client.get("/api/workflows/types/doc").json()
    assert "class Doc(TypedDict" in types["source"]
    assert client.get("/api/workflows/types/doc?language=ruby").status_code == 422
    assert client.get("/api/workflows/tidy/tests").json()["content"] == ""
    bad = client.put("/api/workflows/tidy/tests", json={"content": "- name: x\n"})
    assert bad.status_code == 422
    ok = client.put(
        "/api/workflows/tidy/tests",
        json={"content": "- name: a\n  fields: {title: x}\n  expect: {clean: done}\n"},
    )
    assert ok.status_code == 200
    ran = client.post("/api/workflows/tidy/tests/run").json()
    assert ran == [{"name": "a", "ok": True, "problems": []}]
    detail = client.get("/api/workflows/tidy").json()
    assert detail["place"] == "device" and detail["batch"] is False
