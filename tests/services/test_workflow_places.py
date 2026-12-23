"""Records that change together start one run of each workflow."""

from __future__ import annotations

import pytest


_STEPS = "steps:\n  - {id: a, run: echo}\n"


def _write(ctx, name: str, extra: str) -> None:
    d = ctx.config.civex_dir / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.yaml").write_text(
        f"format: 2\nname: {name}\n{extra}\ntriggers:\n  record_created: {{schema: doc}}\n{_STEPS}"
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


def test_records_changed_together_start_one_run_holding_them_all(ctx, records) -> None:
    _write(ctx, "all", "")
    started = ctx.job_svc.trigger_for_batch(records, "record_created")
    ctx.commit()
    assert [w.name for w in started] == ["all"]
    (job,) = _jobs(ctx)
    assert job.trigger_detail["record_ids"] == [str(r.id) for r in records]
