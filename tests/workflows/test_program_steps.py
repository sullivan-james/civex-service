"""Steps that are programs: the step contract and the local runner."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

from civex.domain.exceptions import StepContractError, StepExecutionError
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows import executor
from civex.workflows.definition import StepRun, WorkflowDef
from civex.workflows.step_contract import StepChanges, parse_response
from civex.workflows.step_runner import LocalStepRunner


def _py(path: Path) -> list[str]:
    return [sys.executable, str(path)]


def _script(ctx, name: str, body: str) -> str:
    d = ctx.config.civex_dir / "steps"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(textwrap.dedent(body))
    return f"steps/{name}"


@pytest.fixture()
def setup(ctx, make_schema, make_collection):
    make_schema(
        "doc", fields=[("title", "string"), ("clean", "string"), ("att", "file")]
    )
    ds = make_collection("study")
    recs = [ctx.record_svc.add("study", "doc", {"title": f"  t{i} "}) for i in range(3)]
    ctx.commit()
    return ds, recs


def _wf(script: str, **extra) -> WorkflowDef:
    return WorkflowDef.model_validate(
        {"name": "w", "steps": [{"id": "s", "run": {"script": script}, **extra}]}
    )


_CLEAN = """
    from civex_plugin_sdk.step import step

    @step
    def run(rec):
        rec.clean = rec.title.strip()
        print("cleaned", rec.id[:4])
"""


def test_response_may_only_name_records_it_was_given() -> None:
    req = {"records": [{"id": "a"}]}
    assert isinstance(parse_response({"set": {"a": {"x": 1}}}, req), StepChanges)
    for bad in (
        {"set": {"b": {}}},
        {"files": [{"record": "a", "field": "f", "path": "../x"}]},
        {"surprise": 1},
        {"create": [{"fields": {}}]},
    ):
        with pytest.raises(StepContractError):
            parse_response(bad, req)


def test_setup_hash_and_cache_key_change_only_with_what_they_name(tmp_path) -> None:
    from civex.workflows.step_runner import cache_key

    a = StepRun(
        command="true",
        image="x@sha256:1",
        setup=["pip install a"],
        cache={"dirs": ["/root/.cache"], "key": ["req.txt"]},
    )
    same = StepRun(
        command="true",
        image="x@sha256:1",
        setup=["pip install a"],
        cache={"dirs": ["/other"], "key": ["req.txt"]},
    )
    other = StepRun(command="true", image="x@sha256:1", setup=["pip install b"])
    assert a.setup_hash() == same.setup_hash() != other.setup_hash()
    assert StepRun(command="true", image="x").setup_hash() is None
    (tmp_path / "req.txt").write_text("numpy==1")
    k1 = cache_key(a, tmp_path)
    (tmp_path / "req.txt").write_text("numpy==2")
    assert cache_key(a, tmp_path) != k1
    with pytest.raises(ValueError):
        StepRun(command="true", setup=["x"])
    with pytest.raises(ValueError):
        StepRun(command="true", image="x", cache={"dirs": ["relative"]})


def test_a_run_step_that_outruns_its_timeout_is_killed(ctx, setup) -> None:
    ds, recs = setup
    wf_ctx = WorkflowContext(
        record=recs[0],
        dataset=ds,
        _app_ctx=ctx,
        step_runner=LocalStepRunner(ctx.config.civex_dir),
    )
    wf = WorkflowDef.model_validate(
        {"name": "w", "steps": [{"id": "s", "run": "sleep 30", "timeout": 1}]}
    )
    with pytest.raises(StepExecutionError, match="timeout"):
        executor.run(wf, wf_ctx, {})


def test_a_run_step_over_its_scratch_limit_fails(ctx, setup) -> None:
    ds, recs = setup
    # Staged input counts: give the record a file bigger than the limit.
    ref = ctx.file_svc.store_bytes(b"x" * 5000, "a.bin", str(ds.id))
    rec = ctx.record_svc.add("study", "doc", {"title": "t", "att": ref.to_dict()})
    ctx.commit()
    wf_ctx = WorkflowContext(
        record=rec,
        dataset=ds,
        _app_ctx=ctx,
        step_runner=LocalStepRunner(ctx.config.civex_dir),
    )
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "needs": {"resources": {"scratch": "1k"}},
            "steps": [{"id": "s", "run": "true"}],
        }
    )
    with pytest.raises(StepExecutionError, match="scratch"):
        executor.run(wf, wf_ctx, {})


def test_setup_is_a_block_or_lines_and_a_list_keeps_its_hash() -> None:
    """`setup: |` is one script; a list is read as its lines. A list's hash is
    what it was before blocks, so no image is built again."""
    from civex.workflows.definition import parse_workflow

    listed = StepRun(
        command="x",
        image="python:3.12-slim",
        setup=["pip install numpy", "pip install pandas"],
    )
    assert listed.setup_hash() == (
        "f2460b6325278a1d77a15b90545e7de58eee61a5747e4910ac91aad7b9c76844"
    )
    wf = parse_workflow(
        "name: w\nsteps:\n  - id: s\n    run:\n      command: x\n"
        "      image: python:3.12-slim\n      setup: |\n"
        "        cd /opt\n        for p in a b; do echo $p; done\n"
    )
    assert wf.steps[0].run.setup == ["cd /opt\nfor p in a b; do echo $p; done\n"]
    assert StepRun(command="x", image="i", setup="  ").setup == []


def test_requirements_txt_is_installed_after_the_setup() -> None:
    from civex.workflows.definition import with_requirements

    spec = StepRun(command="x", image="python:3.12-slim", setup=["apt-get update"])
    got = with_requirements(spec, "numpy==2.0\n")
    assert got.setup[0] == "apt-get update"
    assert "numpy==2.0" in got.setup[1] and "pip install" in got.setup[1]
    assert got.setup_hash() != with_requirements(spec, "numpy==2.1").setup_hash()
    assert with_requirements(spec, None) is spec
    on_machine = StepRun(command="x")
    assert with_requirements(on_machine, "numpy") is on_machine


def test_a_setup_runs_as_one_script_that_stops_at_a_failure(tmp_path) -> None:
    """The script the image is built with, run by a plain `sh`: the block's
    lines share one shell, and a failing command stops it."""
    import io
    import subprocess
    import tarfile

    from civex.workflows.definition import with_requirements
    from civex.workflows.step_runner import SETUP_SCRIPT, setup_context

    spec = with_requirements(
        StepRun(
            command="x",
            image="i",
            setup='cd /tmp\nexport A=1\necho "$PWD $A"\n',
        ),
        "numpy\n",
    )
    with tarfile.open(fileobj=io.BytesIO(setup_context("i", spec.setup))) as tar:
        script = tar.extractfile(SETUP_SCRIPT).read().decode()  # type: ignore[union-attr]
    script = script.replace("pip install --no-cache-dir -r", "cat").replace(
        "/tmp/", f"{tmp_path}/"
    )
    script = script.replace("cd /tmp", f"cd {tmp_path}")
    out = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert f"{tmp_path} 1" in out.stdout and "numpy" in out.stdout
    failing = setup_context("i", ["false", "echo never"])
    with tarfile.open(fileobj=io.BytesIO(failing)) as tar:
        script = tar.extractfile(SETUP_SCRIPT).read().decode()  # type: ignore[union-attr]
    out = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
    assert out.returncode != 0 and "never" not in out.stdout
