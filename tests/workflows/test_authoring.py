"""Sampling, schema types, saved test cases and the CLI for them."""

from __future__ import annotations


import pytest
from typer.testing import CliRunner

from civex.main import app
from civex.workflows.authoring import (
    sample_records,
    schema_types,
)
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


def test_cli_dry_run_sample_and_templates(project_dir, ctx, docs) -> None:
    wf_dir = ctx.config.civex_dir / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "tidy.yaml").write_text(_WF)
    ctx.close()
    runner = CliRunner()
    out = runner.invoke(app, ["workflow", "run", "tidy", "--sample", "2", "--dry-run"])
    assert out.exit_code == 0, out.output
    assert "nothing was kept" in out.output and "2/2" in out.output
    assert runner.invoke(app, ["workflow", "run", "tidy"]).exit_code == 1


def test_authoring_api(project_dir, ctx, docs) -> None:
    from fastapi.testclient import TestClient

    from civex.server.app import create_app

    wf_dir = ctx.config.civex_dir / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "tidy.yaml").write_text(_WF)
    client = TestClient(create_app())
    types = client.get("/api/workflows/types/doc").json()
    assert "class Doc(TypedDict" in types["source"]
    assert client.get("/api/workflows/types/doc?language=ruby").status_code == 422
    detail = client.get("/api/workflows/tidy").json()
    assert detail["places"] == ["hub", "computers"] and detail["batch"] is False
