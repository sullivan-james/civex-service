"""Where a workflow runs (`runs_on`) and batch triggers."""

from __future__ import annotations

import pytest

from civex.domain.exceptions import ValidationError

_STEPS = "steps:\n  - {id: a, plugin: civex.set_fields@1, config: {fields: {}}}\n"


def _write(ctx, name: str, extra: str) -> None:
    d = ctx.config.civex_dir / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yaml").write_text(
        f"name: {name}\n{extra}\ntriggers:\n  record_created: {{schema: doc}}\n{_STEPS}"
    )


@pytest.fixture()
def records(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    make_collection("study")
    out = [ctx.record_svc.add("study", "doc", {"title": str(i)}) for i in range(3)]
    ctx.commit()
    return out


def _jobs(ctx):
    return ctx.job_svc.list_jobs()


def test_a_server_workflow_is_left_alone_on_a_device(ctx, records) -> None:
    _write(ctx, "dev", "")
    _write(ctx, "srv", "runs_on: server")
    names = [w.name for w in ctx.job_svc.triggered_by("doc", "record_created")]
    assert names == ["dev"]
    names = [
        w.name
        for w in ctx.job_svc.triggered_by("doc", "record_created", place="server")
    ]
    assert names == ["srv"]
    with pytest.raises(ValidationError, match="runs on a server"):
        ctx.job_svc.enqueue_manual("srv", records[0])


def test_batch_makes_one_run_for_all_records_others_one_each(ctx, records) -> None:
    _write(ctx, "each", "")
    _write(ctx, "all", "batch: true")
    started = ctx.job_svc.trigger_for_batch(records, "record_created")
    ctx.commit()
    assert {w.name for w in started} == {"each", "all"}
    jobs = _jobs(ctx)
    assert sorted(j.workflow_name for j in jobs) == ["all", "each", "each", "each"]
    big = next(j for j in jobs if j.workflow_name == "all")
    assert big.trigger_detail["record_ids"] == [str(r.id) for r in records]
