"""Fixes from the review of the workflow stack: one test for each."""

from __future__ import annotations

import os
import stat
import sys
import textwrap

import pytest

from civex.domain.exceptions import (
    StepContractError,
    StepExecutionError,
    StepTimeoutError,
)
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows import executor
from civex.workflows.definition import Environment, WorkflowDef, parse_workflow
from civex.workflows.jobs import StepRun
from civex.workflows.step_contract import (
    StepChanges,
    apply_changes,
    preview_step,
)
from civex.workflows.step_files import is_safe_output
from civex.workflows.step_runner import LocalStepRunner

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")



def _py(path):
    return [sys.executable, str(path)]


def _script(ctx, name: str, body: str) -> str:
    d = ctx.config.civex_dir / "steps"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(textwrap.dedent(body))
    return f"steps/{name}"


@pytest.fixture()
def setup(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string"), ("att", "file")])
    ds = make_collection("study")
    recs = [ctx.record_svc.add("study", "doc", {"title": str(i)}) for i in range(3)]
    ctx.commit()
    return ds, recs


def _untar(data: bytes) -> dict[str, str]:
    import io
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {
            m.name: tar.extractfile(m).read().decode()  # type: ignore[union-attr]
            for m in tar.getmembers()
        }


# 1
def test_image_is_a_reference_not_an_option(tmp_path) -> None:
    for bad in ("--privileged", "a b", "-v", "img\nFROM x", ""):
        with pytest.raises(ValueError):
            Environment(image=bad)
    # A setup is a script, never Dockerfile lines: a newline in it can't add one.
    from civex.workflows.step_runner import setup_context

    built = _untar(setup_context("ok", ["a\nRUN b"]))
    assert built["Dockerfile"].count("\n") == 3 and "RUN b" in built["civex-setup.sh"]
    Environment(image="ghcr.io/x/y:1.2@sha256:abc")


def test_docker_gets_double_dash_before_the_image(ctx, setup, tmp_path) -> None:
    ds, recs = setup
    log = tmp_path / "argv.txt"
    fake = tmp_path / "docker"
    fake.write_text(
        f"#!{sys.executable}\nimport sys\nopen({str(log)!r}, 'w').write('\\n'.join(sys.argv))\nprint('{{}}')\n"
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    runner = LocalStepRunner(ctx.config.civex_dir, docker_bin=str(fake))
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    preview_step(wf_ctx, runner, StepRun(command="true", image="img:1"), recs[:1])
    argv = log.read_text().split("\n")
    assert argv[argv.index("img:1") - 1] == "--"


# 2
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


def test_apply_refuses_a_linked_output(ctx, setup, tmp_path) -> None:
    ds, recs = setup
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(tmp_path, out / "x")
    changes = StepChanges(
        files=[{"record": str(recs[0].id), "field": "att", "path": "x"}]
    )
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    with pytest.raises(StepContractError, match="regular file"):
        apply_changes(wf_ctx, changes, out, recs)


# 3


# 4
def test_a_server_run_without_a_runner_refuses_program_steps(ctx, setup) -> None:
    ds, recs = setup
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "setup": {"hub": {"image": "img:1"}},
            "steps": [{"id": "s", "run": "true"}],
        }
    )
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx, place="server")
    with pytest.raises(StepExecutionError, match="no step runner"):
        executor.run(wf, wf_ctx, {})


# 5


# 6


# 7


# 8
# 9


def test_docker_build_and_inspect_have_timeouts(
    ctx, setup, tmp_path, monkeypatch
) -> None:
    from civex.workflows import step_runner

    monkeypatch.setattr(step_runner, "_INSPECT_SECONDS", 0.2)
    fake = tmp_path / "docker"
    fake.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(5)\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    runner = LocalStepRunner(ctx.config.civex_dir, docker_bin=str(fake))
    with pytest.raises(StepTimeoutError):
        runner._image(StepRun(command="true", image="x", setup=["true"]))


# 10
def test_a_deleted_record_is_skipped_and_ids_are_capped(
    ctx, setup, monkeypatch
) -> None:
    from civex.services import workflow_job_service as svc
    from civex.workflows.run import prepare_context

    ds, recs = setup
    wf = parse_workflow(
        "name: w\nbatch: true\ntriggers:\n  record_created: {schema: doc}\nsteps: []\n"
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
        "name: w\nbatch: true\ntriggers:\n  record_created: {schema: doc}\nsteps: []\n"
    )
    before = ctx.job_svc.count_jobs(workflow="w")
    ctx.job_svc.trigger_for_batch(recs, "record_created")
    assert ctx.job_svc.count_jobs(workflow="w") - before == 2  # 3 records, 2 a run


# 11


# 12
