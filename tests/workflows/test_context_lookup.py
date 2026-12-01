"""`context:` (fields from records above) and `lookup:` (files from another
collection), `group_by`, and what the dry run shows."""

from __future__ import annotations

import sys
import textwrap

import pytest

from civex.domain import permissions as p
from civex.domain.exceptions import PluginExecutionError
from civex.domain.permissions import Permissions
from civex.plugins.base import WorkflowContext
from civex.workflows import executor
from civex.workflows.definition import StepRun, WorkflowDef
from civex.workflows.step_contract import preview_step
from civex.workflows.step_runner import LocalStepRunner

_SCRIPT = """
from civex_plugin_sdk.step import step

@step(batch=True)
def run(records):
    for rec in records:
        model = rec.lookup["model"].read_text()
        rec.label = f"{model}@{rec.context['location']}"
"""


def _py(path):
    return [sys.executable, str(path)]


@pytest.fixture()
def tree(ctx, make_schema, make_collection):
    make_schema("encounter", fields=[("location", "string")])
    ctx.schema_svc.create("recording", parent="encounter")
    ctx.schema_svc.create("selection", parent="recording")
    ctx.schema_svc.add_field("selection", "label", "string")
    make_schema("classifier", fields=[("location", "string"), ("model_file", "file")])
    study = make_collection("study")
    classifiers = make_collection("classifiers")
    for loc in ("north", "south"):
        ref = ctx.file_svc.store_bytes(
            f"model-{loc}".encode(), "m.bin", str(classifiers.id)
        )
        ctx.record_svc.add(
            "classifiers", "classifier", {"location": loc, "model_file": ref.to_dict()}
        )
    sels = []
    for loc, n in (("north", 3), ("south", 2), ("east", 1)):
        enc = ctx.record_svc.add("study", "encounter", {"location": loc})
        rec = ctx.record_svc.add("study", "recording", {}, parent_record_id=str(enc.id))
        for _ in range(n):
            sels.append(
                ctx.record_svc.add(
                    "study", "selection", {}, parent_record_id=str(rec.id)
                )
            )
    ctx.commit()
    return study, sels


def _spec(**extra) -> StepRun:
    return StepRun.model_validate(
        {
            "script": "steps/c.py",
            "context": {"location": "encounter.location"},
            "lookup": {
                "model": {
                    "from": "classifiers",
                    "where": {"location": "{context.location}"},
                    "file": "model_file",
                    **extra.pop("lk", {}),
                }
            },
            **extra,
        }
    )


def _runner(ctx):
    d = ctx.config.civex_dir / "steps"
    d.mkdir(parents=True, exist_ok=True)
    (d / "c.py").write_text(textwrap.dedent(_SCRIPT))
    return LocalStepRunner(ctx.config.civex_dir, script_argv=_py)


def test_context_resolves_in_one_query_per_level(ctx, tree, monkeypatch) -> None:
    from civex.workflows.step_context import resolve_context

    _, sels = tree
    calls = []
    real = ctx.record_svc.get_many
    monkeypatch.setattr(
        ctx.record_svc,
        "get_many",
        lambda ids, **kw: calls.append(len(ids)) or real(ids, **kw),
    )
    study, _ = tree
    got = resolve_context(
        WorkflowContext(record=sels[0], dataset=study, _app_ctx=ctx), sels, _spec()
    )
    assert len(calls) == 2  # recordings, then encounters: not per record
    assert sorted({v["location"] for v in got.values()}) == ["east", "north", "south"]


def test_missing_fails_the_record_or_skips_it(ctx, tree) -> None:
    study, sels = tree
    runner = _runner(ctx)
    wf_ctx = WorkflowContext(record=sels[0], dataset=study, _app_ctx=ctx)
    with pytest.raises(
        PluginExecutionError, match="no classifiers record where location = east"
    ):
        preview_step(wf_ctx, runner, _spec(), sels)
    changes, requests = preview_step(
        wf_ctx, runner, _spec(lk={"missing": "skip"}), sels
    )
    assert len(changes.set) == 5  # the east selection was left out
    east = [r for r in changes.resolved.values() if r.get("skipped")]
    assert len(east) == 1 and "location = east" in east[0]["skipped"]
    ok = next(r for r in changes.resolved.values() if "lookup" in r)
    assert ok["context"]["location"] in ("north", "south") and "model" in ok["lookup"]


def test_group_by_runs_once_per_value_and_the_step_reads_its_model(ctx, tree) -> None:
    study, sels = tree
    runner = _runner(ctx)
    wf_ctx = WorkflowContext(record=sels[0], dataset=study, _app_ctx=ctx)
    spec = _spec(group_by="context.location", lk={"missing": "skip"})
    changes, requests = preview_step(wf_ctx, runner, spec, sels)
    assert len(requests) == 2  # north and south; east skipped
    labels = sorted(v["label"] for v in changes.set.values())
    assert labels == ["model-north@north"] * 3 + ["model-south@south"] * 2


def test_lookup_fetches_each_distinct_key_once(ctx, tree, monkeypatch) -> None:
    study, sels = tree
    runner = _runner(ctx)
    copies = []
    wf_ctx = WorkflowContext(record=sels[0], dataset=study, _app_ctx=ctx)
    real = wf_ctx.copy_file
    monkeypatch.setattr(
        WorkflowContext,
        "copy_file",
        lambda self, sha, dest: copies.append(sha) or real(sha, dest),
    )
    preview_step(wf_ctx, runner, _spec(lk={"missing": "skip"}), sels)
    assert len(copies) == 2  # one model per location, not per selection


def test_format_checks_context_and_group_by() -> None:
    for bad in (
        {"script": "a.py", "context": {"x": "nofield"}},
        {
            "script": "a.py",
            "lookup": {"m": {"from": "c", "where": {"a": "{context.zz}"}, "file": "f"}},
        },
        {"script": "a.py", "group_by": "context.nope"},
    ):
        with pytest.raises(ValueError):
            StepRun.model_validate(bad)


def test_saving_refuses_a_lookup_the_actor_cannot_read(tree, ctx) -> None:
    from civex.config import FileConfigStore, load_config_at
    from civex.context import build_context
    from civex.domain.exceptions import WorkflowValidationError
    from civex.project import Project

    yaml_text = textwrap.dedent(
        """
        name: w
        steps:
          - id: s
            run:
              script: steps/c.py
              context: {location: encounter.location}
              lookup: {model: {from: %s, where: {location: "{context.location}"}, file: model_file}}
        """
    )
    ctx.workflow_svc.check(yaml_text % "classifiers")
    with pytest.raises(WorkflowValidationError, match="no collection"):
        ctx.workflow_svc.check(yaml_text % "nowhere")
    classifiers = ctx.dataset_svc.get("classifiers")
    root = ctx.config.project_root
    limited = build_context(
        Project(
            config=load_config_at(root),
            config_store=FileConfigStore(root),
            permissions=Permissions.of(
                p.READ, read_collections=[ctx.dataset_svc.get("study").id]
            ),
        )
    )
    try:
        assert classifiers.id
        with pytest.raises(WorkflowValidationError, match="no collection"):
            limited.workflow_svc.check(yaml_text % "classifiers")
    finally:
        limited.close()
