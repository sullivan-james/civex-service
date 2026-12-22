"""Fixes from the review of the workflow stack: one test for each."""

from __future__ import annotations

import os

import pytest

from civex.workflows.definition import Environment, parse_workflow
from civex.workflows.step_files import is_safe_output


@pytest.fixture()
def recs(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    make_collection("study")
    found = [ctx.record_svc.add("study", "doc", {"title": str(i)}) for i in range(3)]
    ctx.commit()
    return found


def test_image_is_a_reference_not_an_option() -> None:
    for bad in ("--privileged", "a b", "-v", "img\nFROM x", ""):
        with pytest.raises(ValueError):
            Environment(image=bad)
    Environment(image="ghcr.io/x/y:1.2@sha256:abc")


def test_links_and_outside_paths_are_not_outputs(tmp_path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    secret = tmp_path / "secret"
    secret.write_text("s")
    (out / "ok.txt").write_text("x")
    os.symlink(secret, out / "link.txt")
    os.symlink(tmp_path, out / "dir")
    assert is_safe_output(out, "ok.txt")
    assert not is_safe_output(out, "link.txt")
    assert not is_safe_output(out, "dir/secret")
    assert not is_safe_output(out, "missing")


def test_a_deleted_record_is_skipped_and_ids_are_capped(ctx, recs, monkeypatch) -> None:
    from civex.services import workflow_job_service as svc
    from civex.workflows.run import prepare_context

    wf = parse_workflow(
        "format: 2\nname: w\ntriggers:\n  record_created: {schema: doc}\nsteps: []\n"
    )
    job = ctx.job_svc.enqueue_run(wf, recs)
    ctx.record_svc.delete(str(recs[1].id))
    ctx.commit()
    wf_ctx = prepare_context(ctx, ctx.job_svc.get_job(job.id))
    assert len(wf_ctx.batch or []) == 2
    monkeypatch.setattr(svc, "MAX_RUN_RECORDS", 2)
    from civex.domain.exceptions import ValidationError

    with pytest.raises(ValidationError, match="at most 2"):
        ctx.job_svc.enqueue_run(wf, recs)
    d = ctx.config.civex_dir / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    (d / "w.yaml").write_text(
        "format: 2\nname: w\ntriggers:\n  record_created: {schema: doc}\nsteps: []\n"
    )
    before = ctx.job_svc.count_jobs(workflow="w")
    ctx.job_svc.trigger_for_batch(recs, "record_created")
    assert ctx.job_svc.count_jobs(workflow="w") - before == 2  # 3 records, 2 a run
