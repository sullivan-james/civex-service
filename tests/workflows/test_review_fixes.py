"""Fixes from the review of the workflow stack: one test for each."""

from __future__ import annotations

import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

from civex.domain.exceptions import (
    PluginContractError,
    PluginExecutionError,
    PluginTimeoutError,
)
from civex.plugins.base import WorkflowContext
from civex.workflows import executor
from civex.workflows.definition import StepRun, WorkflowDef, parse_workflow
from civex.workflows.step_contract import (
    StepChanges,
    apply_changes,
    preview_step,
)
from civex.workflows.step_files import is_safe_output
from civex.workflows.step_runner import (
    LocalStepRunner,
    cache_key,
    expand_cmd,
)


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


# 1
def test_image_is_a_reference_not_an_option(tmp_path) -> None:
    for bad in ("--privileged", "a b", "-v", "img\nFROM x", ""):
        with pytest.raises(ValueError):
            StepRun(image=bad)
    with pytest.raises(ValueError):
        StepRun(image="ok", setup=["a\nRUN b"])
    StepRun(image="ghcr.io/x/y:1.2@sha256:abc")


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
    preview_step(wf_ctx, runner, StepRun(image="img:1"), recs[:1])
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
    with pytest.raises(PluginContractError, match="regular file"):
        apply_changes(wf_ctx, changes, out, recs)


# 3
def test_braces_in_values_are_left_alone() -> None:
    spec = StepRun(image="x", cmd=["echo", "{param.v}", "{unknown}", "{", "}{in.a}"])
    rec = {"id": "r1", "files": {"a": "in/r1/a/a.wav"}}
    argv, _ = expand_cmd(spec, rec, {"v": "{in.a} {param.v}"})
    assert argv == [
        "echo",
        "{in.a} {param.v}",
        "{unknown}",
        "{",
        "}/work/in/r1/a/a.wav",
    ]


# 4
def test_a_server_run_without_a_runner_refuses_program_steps(ctx, setup) -> None:
    ds, recs = setup
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "runs_on": "server",
            "steps": [{"id": "s", "run": {"image": "x"}}],
        }
    )
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx, place="server")
    with pytest.raises(PluginExecutionError, match="no step runner"):
        executor.run(wf, wf_ctx, {})


def test_the_cache_is_per_project(tmp_path) -> None:
    spec = StepRun(image="x", cache={"dirs": ["/c"], "key": ["req.txt"]})
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    assert cache_key(spec, a) != cache_key(spec, b)
    assert cache_key(spec, a, scope="p1") != cache_key(spec, a, scope="p2")


# 5
def test_each_drain_takes_only_its_own_place(ctx, setup) -> None:
    ds, recs = setup
    d = ctx.config.civex_dir / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    for name, place in (("dev", "device"), ("srv", "server")):
        (d / f"{name}.yaml").write_text(f"name: {name}\nruns_on: {place}\nsteps: []\n")
    dev = parse_workflow("name: dev\nsteps: []\n")
    srv = parse_workflow("name: srv\nruns_on: server\nsteps: []\n")
    ctx.job_svc.enqueue_run(srv, recs[:1], place="server")
    ctx.job_svc.enqueue_run(dev, recs[:1])
    ctx.commit()
    first = ctx.job_svc.claim_pending()  # the device drain
    assert first is not None and first.workflow_name == "dev"
    assert ctx.job_svc.claim_pending() is None  # the server job is left
    taken = ctx.job_svc.claim_pending("server", ["srv"])
    assert taken is not None and taken.workflow_name == "srv"


# 6
def test_staged_inputs_are_per_field_and_lookup_keys_never_share_a_folder(
    ctx, setup
) -> None:
    from civex.workflows.step_context import _slug

    assert _slug({"a": "a/b"}) != _slug({"a": "a_b"})
    ds, recs = setup
    ref = ctx.file_svc.store_bytes(b"x", "a.txt", str(ds.id))
    rec = ctx.record_svc.add("study", "doc", {"title": "t", "att": ref.to_dict()})
    ctx.commit()
    wf_ctx = WorkflowContext(record=rec, dataset=ds, _app_ctx=ctx)
    path = _script(ctx, "n.py", "import sys\nprint('{}')\n")
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    _, requests = preview_step(wf_ctx, runner, StepRun(script=path), [rec])
    assert requests[0]["records"][0]["files"]["att"] == f"in/{rec.id}/att/a.txt"


def test_a_lookup_matching_two_records_is_refused(
    ctx, make_schema, make_collection
) -> None:
    make_schema("enc", fields=[("loc", "string")])
    ctx.schema_svc.create("sel", parent="enc")
    make_schema("clf", fields=[("loc", "string"), ("f", "file")])
    study, clfs = make_collection("study"), make_collection("clfs")
    ref = ctx.file_svc.store_bytes(b"m", "m.bin", str(clfs.id))
    for _ in range(2):
        ctx.record_svc.add("clfs", "clf", {"loc": "n", "f": ref.to_dict()})
    enc = ctx.record_svc.add("study", "enc", {"loc": "n"})
    sel = ctx.record_svc.add("study", "sel", {}, parent_record_id=str(enc.id))
    ctx.commit()
    spec = StepRun.model_validate(
        {
            "script": "steps/x.py",
            "context": {"loc": "enc.loc"},
            "lookup": {
                "m": {"from": "clfs", "where": {"loc": "{context.loc}"}, "file": "f"}
            },
        }
    )
    wf_ctx = WorkflowContext(record=sel, dataset=study, _app_ctx=ctx)
    with pytest.raises(PluginExecutionError, match="exactly one"):
        preview_step(
            wf_ctx, LocalStepRunner(ctx.config.civex_dir, script_argv=_py), spec, [sel]
        )


# 7
def test_each_group_has_its_own_out_folder(ctx, setup) -> None:
    ds, recs = setup
    path = _script(
        ctx,
        "g.py",
        """
        from civex_plugin_sdk.step import step

        @step(batch=True)
        def run(records, params=None):
            from civex_plugin_sdk.step import Record
            for rec in records:
                p = rec._changes.out_dir / "same.txt"
                p.write_text(rec.id)
                rec.add_file("att", p)
        """,
    )
    spec = StepRun.model_validate(
        {"script": path, "context": {"t": "doc.title"}, "group_by": "context.t"}
    )
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    changes, requests = preview_step(wf_ctx, runner, spec, recs)
    assert len(requests) == 3
    assert len({f["path"] for f in changes.files}) == 3  # g0/same.txt, g1/..., g2/...


# 8
def test_batch_params_refuse_from_field(ctx, setup) -> None:
    ds, recs = setup
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "steps": [
                {
                    "id": "s",
                    "run": {"script": "a.py", "params": {"x": {"from_field": "title"}}},
                }
            ],
        }
    )
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx, batch=recs)
    with pytest.raises(ValueError, match="from_field"):
        executor.run(wf, wf_ctx, {})


# 9
def test_one_time_budget_covers_all_groups(ctx, setup) -> None:
    ds, recs = setup
    path = _script(
        ctx,
        "slow.py",
        "import time, json, sys\nsys.stdin.read()\ntime.sleep(0.8)\nprint(json.dumps({}))\n",
    )
    spec = StepRun.model_validate(
        {"script": path, "context": {"t": "doc.title"}, "group_by": "context.t"}
    )
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    with pytest.raises(PluginTimeoutError):
        preview_step(wf_ctx, runner, spec, recs, timeout=1.4)  # 3 groups x 0.8 s


def test_docker_build_and_inspect_have_timeouts(
    ctx, setup, tmp_path, monkeypatch
) -> None:
    from civex.workflows import step_runner

    monkeypatch.setattr(step_runner, "_INSPECT_SECONDS", 0.2)
    fake = tmp_path / "docker"
    fake.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(5)\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    runner = LocalStepRunner(ctx.config.civex_dir, docker_bin=str(fake))
    with pytest.raises(PluginTimeoutError):
        runner._image(StepRun(image="x", setup=["true"]))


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


def test_a_step_that_answers_without_end_is_stopped(ctx, setup, monkeypatch) -> None:
    from civex.workflows import step_runner

    monkeypatch.setattr(step_runner, "_MAX_ANSWER", 100)
    ds, recs = setup
    path = _script(ctx, "big.py", "import sys\nsys.stdin.read()\nprint('x' * 10000)\n")
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    with pytest.raises(PluginExecutionError, match="answered with"):
        preview_step(wf_ctx, runner, StepRun(script=path), recs[:1])


# 11
def test_trying_a_server_workflow_runs_builtins_but_not_programs(ctx, setup) -> None:
    from civex.workflows.trial import try_workflow

    ds, recs = setup
    prog = parse_workflow(
        "name: p\nruns_on: server\nsteps:\n  - id: s\n    run: {image: x}\n"
    )
    result = try_workflow(ctx, prog, str(recs[0].id))
    assert not result.ok and "no step runner" in (result.error or {}).get("message", "")
    builtin = parse_workflow(
        "name: b\nruns_on: server\nsteps:\n  - id: s\n    plugin: civex.set_fields@1\n"
        "    config: {fields: {title: z}}\n"
    )
    assert try_workflow(ctx, builtin, str(recs[0].id)).ok


# 12
def test_cache_paths_are_checked() -> None:
    for bad in (
        {"dirs": ["rel"]},
        {"dirs": ["/a:/etc"]},
        {"dirs": ["/a,b"]},
        {"dirs": ["/a/../b"]},
        {"dirs": ["/ok"], "key": ["../../etc/passwd"]},
        {"dirs": ["/ok"], "key": ["/etc/passwd"]},
    ):
        with pytest.raises(ValueError):
            StepRun(image="x", cache=bad)
    StepRun(image="x", cache={"dirs": ["/root/.cache/pip"], "key": ["req/lock.txt"]})


def test_cache_key_never_reads_outside_the_project(tmp_path) -> None:
    (tmp_path / "proj").mkdir()
    (tmp_path / "outside.txt").write_text("secret")
    spec = StepRun.model_construct(
        image="x",
        script=None,
        setup=[],
        cache=type("C", (), {"key": ["../outside.txt"], "dirs": []})(),
    )
    a = cache_key(spec, tmp_path / "proj", scope="s")
    (tmp_path / "outside.txt").write_text("changed")
    assert cache_key(spec, tmp_path / "proj", scope="s") == a
