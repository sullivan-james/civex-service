"""Steps that are programs: the step contract, the local runner, the SDK."""

from __future__ import annotations

import stat
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

from civex.domain.exceptions import PluginContractError, PluginExecutionError
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows import executor
from civex.workflows.definition import StepRun, WorkflowDef
from civex.workflows.step_contract import StepChanges, parse_response, preview_step
from civex.workflows.step_runner import LocalStepRunner, expand_cmd

from civex_plugin_sdk import step as sdk_step_module  # noqa: F401  (import check)
from civex_plugin_sdk.step import handle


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


def test_a_script_step_changes_the_record_and_logs(ctx, setup) -> None:
    ds, recs = setup
    path = _script(ctx, "clean.py", _CLEAN)
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(
        record=recs[0], dataset=ds, _app_ctx=ctx, step_runner=runner
    )
    out = executor.run(_wf(path), wf_ctx, {})
    assert out[0]["status"] == "success"
    assert out[0]["outputs"]["records_set"] == 1
    assert ctx.record_svc.get(str(recs[0].id)).data["clean"] == "t0"
    assert any("cleaned" in line for line in out[0]["outputs"]["log"])


def test_a_batch_run_gives_the_step_every_record(ctx, setup) -> None:
    ds, recs = setup
    path = _script(ctx, "clean.py", _CLEAN)
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(
        record=recs[0], dataset=ds, _app_ctx=ctx, step_runner=runner, batch=recs
    )
    executor.run(_wf(path), wf_ctx, {})
    assert [ctx.record_svc.get(str(r.id)).data["clean"] for r in recs] == [
        "t0",
        "t1",
        "t2",
    ]


def test_preview_returns_changes_and_writes_nothing(ctx, setup) -> None:
    ds, recs = setup
    path = _script(ctx, "clean.py", _CLEAN)
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    changes, requests = preview_step(wf_ctx, runner, StepRun(script=path), recs)
    request = requests[0]
    assert set(changes.set) == {str(r.id) for r in recs}
    assert changes.set[str(recs[1].id)] == {"clean": "t1"}
    assert request["records"][0]["schema"] == "doc"
    assert "clean" not in ctx.record_svc.get(str(recs[0].id)).data


def test_a_failing_script_fails_the_step_with_its_error(ctx, setup) -> None:
    ds, recs = setup
    path = _script(
        ctx,
        "bad.py",
        "from civex_plugin_sdk.step import step\n@step\ndef run(rec):\n    raise RuntimeError('boom')\n",
    )
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(
        record=recs[0], dataset=ds, _app_ctx=ctx, step_runner=runner
    )
    with pytest.raises(PluginExecutionError, match="boom"):
        executor.run(_wf(path), wf_ctx, {})


def test_a_step_that_outruns_its_timeout_is_killed(ctx, setup) -> None:
    from civex.domain.exceptions import PluginTimeoutError

    ds, recs = setup
    path = _script(ctx, "slow.py", "import time\ntime.sleep(30)\n")
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(
        record=recs[0], dataset=ds, _app_ctx=ctx, step_runner=runner
    )
    with pytest.raises(PluginTimeoutError):
        executor.run(_wf(path, timeout=1), wf_ctx, {})


def test_script_outside_the_project_folder_is_refused(ctx, setup) -> None:
    ds, recs = setup
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    with pytest.raises(PluginExecutionError, match="inside"):
        preview_step(wf_ctx, runner, StepRun(script="../x.py"), recs)


def test_response_may_only_name_records_it_was_given() -> None:
    req = {"records": [{"id": "a"}]}
    assert isinstance(parse_response({"set": {"a": {"x": 1}}}, req), StepChanges)
    for bad in (
        {"set": {"b": {}}},
        {"files": [{"record": "a", "field": "f", "path": "../x"}]},
        {"surprise": 1},
        {"create": [{"fields": {}}]},
    ):
        with pytest.raises(PluginContractError):
            parse_response(bad, req)


def test_format_requires_a_script_or_an_image() -> None:
    for bad in (
        {"id": "s"},
        {"id": "s", "plugin": "civex.set_fields@1", "run": {"script": "a.py"}},
        {"id": "s", "run": {"script": "a.py", "image": "x", "cmd": ["x"]}},
        {"id": "s", "run": {"script": "a.py", "cmd": ["x"]}},
    ):
        with pytest.raises(ValueError):
            WorkflowDef.model_validate({"name": "w", "steps": [bad]})
    wf = WorkflowDef.model_validate(
        yaml.safe_load(
            "name: w\nsteps:\n  - id: s\n    run: {image: 'sox@sha256:abc', cmd: [sox]}\n"
        )
    )
    assert wf.steps[0].plugin == "civex.step"


def test_sdk_handle_per_record_batch_params_and_create(tmp_path) -> None:
    req = {
        "contract": 1,
        "records": [
            {
                "id": "a",
                "schema": "doc",
                "fields": {"n": 1, "odd name": "x"},
                "files": {},
            },
            {"id": "b", "schema": "doc", "fields": {"n": 2}, "files": {}},
        ],
        "params": {"k": 10},
        "context": {"root": str(tmp_path), "workflow": "w", "step": "s"},
    }

    def per(rec, params):
        rec.n = rec.n * params["k"]
        rec["odd name"] = "y"

    ans = handle(per, req, batch=False)
    assert ans["set"] == {
        "a": {"n": 10, "odd name": "y"},
        "b": {"n": 20, "odd name": "y"},
    }

    def whole(records):
        assert len(records) == 2

    assert handle(whole, req, batch=True)["set"] == {}


def test_expand_cmd_maps_files_params_and_outputs() -> None:
    spec = StepRun(
        image="sox",
        cmd=["sox", "{in.audio}", "{out.low}", "rate", "{param.hz}"],
        outputs={"low": "wav"},
    )
    rec = {"id": "r1", "files": {"audio": "in/r1/a.wav"}}
    argv, outs = expand_cmd(spec, rec, {"hz": 16000})
    assert argv == ["sox", "/work/in/r1/a.wav", "/work/out/r1-low.wav", "rate", "16000"]
    assert outs == {"low": "r1-low.wav"}
    with pytest.raises(PluginExecutionError, match="no file"):
        expand_cmd(spec, {"id": "r2", "files": {}}, {"hz": 1})


def test_an_image_command_step_stores_the_output_file(ctx, setup, tmp_path) -> None:
    """A stand-in for `docker` that runs the command on the mounted folders."""
    ds, recs = setup
    ref = ctx.file_svc.store_bytes(b"AUDIO", "a.wav", str(ds.id))
    rec = ctx.record_svc.add("study", "doc", {"title": "t", "att": ref.to_dict()})
    ctx.commit()
    fake = tmp_path / "docker"
    fake.write_text(
        textwrap.dedent(
            f"""\
            #!{sys.executable}
            import subprocess, sys
            a = sys.argv
            vols = [a[i + 1] for i, x in enumerate(a) if x == "--volume"]
            i = a.index("fake-image")
            m = {{v.split(":")[1]: v.split(":")[0] for v in vols}}
            cmd = [x.replace("/work/in", m["/work/in"]).replace("/work/out", m["/work/out"]) for x in a[i + 1:]]
            sys.exit(subprocess.call(cmd))
            """
        )
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    runner = LocalStepRunner(ctx.config.civex_dir, docker_bin=str(fake))
    spec = StepRun(
        image="fake-image", cmd=["cp", "{in.att}", "{out.att}"], outputs={"att": "wav"}
    )
    wf_ctx = WorkflowContext(record=rec, dataset=ds, _app_ctx=ctx)
    changes, _ = preview_step(wf_ctx, runner, spec, [rec], network="none")
    assert (
        changes.files[0]["field"] == "att" and changes.files[0]["filename"] == "a.wav"
    )


def test_requests_and_responses_match_the_published_json_schemas(ctx, setup) -> None:
    from jsonschema import Draft202012Validator

    from civex.workflows.step_contract import (
        REQUEST_SCHEMA,
        RESPONSE_SCHEMA,
        StepContext,
        StepRecord,
        StepRequest,
        build_request,
    )

    ds, recs = setup
    wf_ctx = WorkflowContext(record=recs[0], dataset=ds, _app_ctx=ctx)
    work = Path(ctx.config.civex_dir) / "tmp-schema"
    work.mkdir(exist_ok=True)
    req = build_request(
        wf_ctx, recs, work, workflow="w", step="s", params={}, inputs={}
    )
    Draft202012Validator(REQUEST_SCHEMA).validate(req)
    typed = StepRequest(
        records=[StepRecord("a", "doc", {}, {})], context=StepContext("w", "s", "/w")
    ).to_dict()
    Draft202012Validator(REQUEST_SCHEMA).validate(typed)
    Draft202012Validator(RESPONSE_SCHEMA).validate(
        {
            "set": {"a": {"x": 1}},
            "files": [{"record": "a", "field": "f", "path": "p"}],
            "log": [],
        }
    )
    with pytest.raises(Exception):
        Draft202012Validator(RESPONSE_SCHEMA).validate({"bogus": 1})


def test_setup_hash_and_cache_key_change_only_with_what_they_name(tmp_path) -> None:
    from civex.workflows.step_runner import cache_key

    a = StepRun(
        image="x@sha256:1",
        setup=["pip install a"],
        cache={"dirs": ["/root/.cache"], "key": ["req.txt"]},
    )
    same = StepRun(
        image="x@sha256:1",
        setup=["pip install a"],
        cache={"dirs": ["/other"], "key": ["req.txt"]},
    )
    other = StepRun(image="x@sha256:1", setup=["pip install b"])
    assert a.setup_hash() == same.setup_hash() != other.setup_hash()
    assert StepRun(image="x").setup_hash() is None
    (tmp_path / "req.txt").write_text("numpy==1")
    k1 = cache_key(a, tmp_path)
    (tmp_path / "req.txt").write_text("numpy==2")
    assert cache_key(a, tmp_path) != k1
    with pytest.raises(ValueError):
        StepRun(script="a.py", setup=["x"])
    with pytest.raises(ValueError):
        StepRun(image="x", cache={"dirs": ["relative"]})


def test_a_run_over_its_scratch_limit_fails(ctx, setup) -> None:
    ds, recs = setup
    path = _script(
        ctx,
        "big.py",
        """
        from civex_plugin_sdk.step import step

        @step
        def run(rec, params=None):
            pass
        """,
    )
    # Staged input counts: give the record a file bigger than the limit.
    ref = ctx.file_svc.store_bytes(b"x" * 5000, "a.bin", str(ds.id))
    rec = ctx.record_svc.add("study", "doc", {"title": "t", "att": ref.to_dict()})
    ctx.commit()
    runner = LocalStepRunner(ctx.config.civex_dir, script_argv=_py)
    wf_ctx = WorkflowContext(record=rec, dataset=ds, _app_ctx=ctx, step_runner=runner)
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "needs": {"resources": {"scratch": "1k"}},
            "steps": [{"id": "s", "run": {"script": path}}],
        }
    )
    with pytest.raises(PluginExecutionError, match="scratch"):
        executor.run(wf, wf_ctx, {})
