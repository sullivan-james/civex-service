"""A workflow's `test:` set: Try on every record, compared with what each holds."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from civex.main import app
from civex.workflows.definition import parse_workflow
from civex.workflows.test_set import run_test_set

_WF = """
name: tidy
record_schema: doc
triggers:
  record_created: {schema: doc}
%s
steps:
  - id: s
    plugin: civex.set_fields@1
    config: {fields: {clean: done}}
"""


@pytest.fixture()
def docs(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string"), ("clean", "string")])
    make_collection("study")
    recs = [
        ctx.record_svc.add("study", "doc", {"title": f"t{i}", "clean": c})
        for i, c in enumerate(["done", "done", "old"])
    ]
    ctx.commit()
    return recs


def _wf(test: str):
    return parse_workflow(_WF % test)


def test_records_that_already_hold_the_result_match_and_others_differ(ctx, docs) -> None:
    ids = ", ".join(f'"{r.id}"' for r in docs)
    out = run_test_set(ctx, _wf(f"test: {{records: [{ids}]}}"))
    assert out.summary() == "2 of 3 match · 1 differs"
    third = out.results[2]
    (row,) = third.rows
    assert (row.field, row.now, row.after, row.expected, row.pinned) == (
        "clean",
        "old",
        "done",
        "old",
        False,
    )
    # Nothing was kept.
    assert ctx.record_svc.get(str(docs[2].id)).data["clean"] == "old"


def test_a_pinned_value_is_what_is_expected(ctx, docs) -> None:
    rid = str(docs[2].id)
    out = run_test_set(
        ctx, _wf(f'test: {{records: ["{rid}"], expect: {{"{rid}": {{clean: done}}}}}}')
    )
    assert out.summary() == "1 of 1 match"
    assert out.results[0].rows[0].pinned


def test_where_finds_records_and_a_failure_to_find_is_said(ctx, docs) -> None:
    where = '{field: clean, op: eq, value: old}'
    out = run_test_set(ctx, _wf(f"test: {{where: {where}}}"))
    assert [r.record_id for r in out.results] == [str(docs[2].id)]
    from civex.domain.exceptions import ValidationError

    with pytest.raises(ValidationError):
        run_test_set(ctx, _wf("test: {records: []}"))


def test_a_missing_record_is_reported_not_raised(ctx, docs) -> None:
    out = run_test_set(
        ctx, _wf('test: {records: ["00000000-0000-0000-0000-000000000000"]}')
    )
    assert not out.results[0].ran and out.results[0].error == "No such record."


def test_the_endpoint_and_the_command_run_the_set(project_dir, ctx, docs) -> None:
    from fastapi.testclient import TestClient

    from civex.server.app import create_app

    ids = ", ".join(f'"{r.id}"' for r in docs)
    text = _WF % f"test: {{records: [{ids}]}}"
    client = TestClient(create_app())
    got = client.post("/api/workflows/test-set", json={"content": text})
    assert got.status_code == 200, got.text
    assert got.json()["summary"] == "2 of 3 match · 1 differs"
    wf_dir = ctx.config.civex_dir / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "tidy.yaml").write_text(text)
    ctx.close()
    out = CliRunner().invoke(app, ["workflow", "test"])
    assert out.exit_code == 1 and "2 of 3 match · 1 differs" in out.output, out.output
    assert "now old" in out.output


def test_a_value_input_nobody_gave_takes_its_default() -> None:
    from civex.workflows.executor import _with_input_defaults

    wf = parse_workflow(
        """
name: w
inputs:
  threshold: {type: value, default: "40"}
  other: {type: value}
steps:
  - id: s
    plugin: civex.set_fields@1
    config: {fields: {a: b}}
"""
    )
    assert _with_input_defaults(wf, None) == {"__input__": {"threshold": "40"}}
    assert _with_input_defaults(wf, {"__input__": {"threshold": "55"}}) == {
        "__input__": {"threshold": "55"}
    }
    assert _with_input_defaults(wf, {"x": {"y": 1}})["x"] == {"y": 1}
