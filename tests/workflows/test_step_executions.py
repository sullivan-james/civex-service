"""Per-step execution records (CIVEX-117): `executor.run()` already knew each
step's resolved inputs, outputs, and duration in memory -- these assert that
data is actually returned/persisted, not just computed and discarded, mirroring
how test_error_envelope.py asserts the envelope reaches the job record rather
than just the exception.
"""

from __future__ import annotations

import yaml

from civex.workflows.workflow_context import WorkflowContext
from civex.workflows.builtins import BUILTINS
from civex.workflows import executor
from civex.workflows.definition import WorkflowDef
from civex.workflows.step_flow import GIVEN_KEY
import pytest

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")



def _given(record) -> dict:
    """What the run hands a step of a one-record run: that record."""
    fields = {"name": "alice"}
    one = {
        "id": str(record.id),
        "name": "alice",
        "schema": "doc",
        "collection": str(record.dataset_id),
        "fields": fields,
    }
    return {GIVEN_KEY: {"count": 1, "records": [one]}}


def test_run_returns_a_success_record_per_step(
    ctx, make_collection, make_schema, make_record
):
    dataset = make_collection("study")
    make_schema("doc", fields=[("name", "string")])
    record = make_record("study", "doc", {"name": "alice"})
    wf_ctx = WorkflowContext(record=record, dataset=dataset, _app_ctx=ctx)

    wf = WorkflowDef.model_validate(
        yaml.safe_load("""
name: wf
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config: {field: name}
""")
    )

    step_executions = executor.run(wf, wf_ctx, BUILTINS)

    assert step_executions == [
        {
            "step_id": "read",
            "plugin": "civex.value_from_filename@1",
            "status": "success",
            "inputs": _given(record),
            "outputs": {"value": "alice", "filename": "alice", "extracted": "alice"},
            "duration_seconds": step_executions[0]["duration_seconds"],
            "error": None,
            "depends_on": [],
        }
    ]
    assert step_executions[0]["duration_seconds"] >= 0.0


def test_run_records_depends_on_for_a_step_that_reads_another_steps_output(
    ctx, make_collection, make_schema, make_record
):
    dataset = make_collection("study")
    make_schema("doc", fields=[("name", "string"), ("copy", "string")])
    record = make_record("study", "doc", {"name": "alice"})
    wf_ctx = WorkflowContext(record=record, dataset=dataset, _app_ctx=ctx)

    wf = WorkflowDef.model_validate(
        yaml.safe_load("""
name: wf
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config: {field: name}
  - id: write
    plugin: civex.set_fields@1
    config: {field: copy}
    inputs: {value: read.value}
""")
    )

    step_executions = executor.run(wf, wf_ctx, BUILTINS)

    assert [(s["step_id"], s["depends_on"]) for s in step_executions] == [
        ("read", []),
        ("write", ["read"]),
    ]


def test_run_records_a_skipped_step(ctx, make_collection, make_schema, make_record):
    dataset = make_collection("study")
    make_schema("doc", fields=[("name", "string")])
    record = make_record("study", "doc", {"name": "alice"})
    wf_ctx = WorkflowContext(record=record, dataset=dataset, _app_ctx=ctx)

    wf = WorkflowDef.model_validate(
        yaml.safe_load("""
name: wf
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config: {field: name}
    if: "1 == 2"
""")
    )

    step_executions = executor.run(wf, wf_ctx, BUILTINS)

    assert step_executions == [
        {
            "step_id": "read",
            "plugin": "civex.value_from_filename@1",
            "status": "skipped",
            "inputs": {},
            "outputs": None,
            "duration_seconds": 0.0,
            "error": None,
            "depends_on": [],
        }
    ]


def test_a_failing_step_attaches_partial_records_to_the_exception(
    ctx, make_collection, make_schema, make_record
):
    dataset = make_collection("study")
    make_schema("doc", fields=[("name", "string"), ("attachment", "file")])
    record = make_record("study", "doc", {"name": "alice"})
    wf_ctx = WorkflowContext(record=record, dataset=dataset, _app_ctx=ctx)

    wf = WorkflowDef.model_validate(
        yaml.safe_load("""
name: wf
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config: {field: name}
  - id: load-the-attachment
    plugin: civex.table@1
    inputs: {files: __record__.attachment}
""")
    )

    try:
        executor.run(wf, wf_ctx, BUILTINS)
        assert False, "expected the second step to raise"
    except Exception as e:
        recorded = e.step_executions  # type: ignore[attr-defined]

    assert [r["step_id"] for r in recorded] == ["read", "load-the-attachment"]
    assert recorded[0]["status"] == "success"
    assert recorded[1]["status"] == "failed"
    assert recorded[1]["outputs"] is None
    assert recorded[1]["error"]


def test_drain_jobs_persists_step_executions_on_a_completed_job(
    ctx, make_collection, make_schema, make_record
):
    from civex.cli.utils import drain_jobs

    dataset = make_collection("study")
    make_schema("doc", fields=[("name", "string")])
    record = make_record("study", "doc", {"name": "alice"})

    wf_dir = ctx.workflow_svc._dir
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "fine.yaml").write_text("""
name: fine
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config: {field: name}
""")
    job = ctx.job_svc.enqueue_manual("fine", record)
    ctx.commit()

    drain_jobs(ctx)

    finished = ctx.job_svc.get_job(job.id)
    assert finished is not None
    assert finished.status == "completed"
    assert finished.step_executions == [
        {
            "step_id": "read",
            "plugin": "civex.value_from_filename@1",
            "status": "success",
            "inputs": _given(record),
            "outputs": {"value": "alice", "filename": "alice", "extracted": "alice"},
            "duration_seconds": finished.step_executions[0]["duration_seconds"],
            "error": None,
            "depends_on": [],
        }
    ]


def test_drain_jobs_persists_partial_step_executions_on_a_failed_job(
    ctx, make_collection, make_schema, make_record
):
    from civex.cli.utils import drain_jobs

    dataset = make_collection("study")
    make_schema("doc", fields=[("attachment", "file")])
    record = make_record("study", "doc", {})

    wf_dir = ctx.workflow_svc._dir
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "failing.yaml").write_text("""
name: failing
steps:
  - id: load-the-attachment
    plugin: civex.table@1
    inputs: {files: __record__.attachment}
""")
    job = ctx.job_svc.enqueue_manual("failing", record)
    ctx.commit()

    drain_jobs(ctx)

    failed = ctx.job_svc.get_job(job.id)
    assert failed is not None
    assert failed.status == "failed"
    assert failed.step_executions is not None
    assert len(failed.step_executions) == 1
    assert failed.step_executions[0]["status"] == "failed"
    assert failed.step_executions[0]["step_id"] == "load-the-attachment"


def test_failure_counts_by_step_aggregates_across_jobs(
    ctx, make_collection, make_schema, make_record
):
    """The step_executions table (CIVEX-170) exists so questions like "which
    plugin fails most often" are a GROUP BY instead of a JSON scan -- this
    is that query, run against two failed jobs sharing a failing plugin and
    one successful job that shouldn't count."""
    from civex.cli.utils import drain_jobs

    make_collection("study")
    make_schema("doc", fields=[("name", "string"), ("attachment", "file")])

    wf_dir = ctx.workflow_svc._dir
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / "failing.yaml").write_text("""
name: failing
steps:
  - id: load-the-attachment
    plugin: civex.table@1
    inputs: {files: __record__.attachment}
""")
    (wf_dir / "fine.yaml").write_text("""
name: fine
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config: {field: name}
""")

    for _ in range(2):
        record = make_record("study", "doc", {})
        ctx.job_svc.enqueue_manual("failing", record)
        ctx.commit()

    fine_record = make_record("study", "doc", {"name": "alice"})
    ctx.job_svc.enqueue_manual("fine", fine_record)
    ctx.commit()

    drain_jobs(ctx)

    assert ctx.job_svc.failure_counts_by_step() == {"civex.table@1": 2}
