"""Run one step of a Try: the earlier steps' outputs come from the last Try."""

from __future__ import annotations

import dataclasses
import json

import pytest

from civex.context import build_context
from civex.domain import features as f
from civex.domain.exceptions import ValidationError
from civex.project import Project
from civex.workflows.definition import parse_workflow
from civex.workflows.trial import try_workflow

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


_WF = """
name: w
setup: {hub: {image: img:1}}
record_schema: doc
steps:
  - id: a
    run: first
  - id: b
    run: second
"""


@pytest.fixture
def world(ctx):
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {"title": "t"})
    ctx.commit()
    ran: list[str] = []

    class Runner:
        def run(self, spec, request, work, timeout):
            ran.append(request["context"]["step"])
            (work / request["context"]["out"] / "out").write_text("v")
            return {"contract": 1, "set": {}}

    project = dataclasses.replace(
        Project.local(ctx.config),
        features=frozenset({f.WORKFLOW_RUNS}),
        step_runner=Runner(),
    )
    return build_context(project), rec, ran


def test_one_step_uses_what_the_last_try_gave(world) -> None:
    ctx, rec, ran = world
    wf = parse_workflow(_WF)
    assert try_workflow(ctx, wf, str(rec.id)).ok
    assert ran == ["a", "b"]
    ran.clear()
    result = try_workflow(ctx, wf, str(rec.id), only_step="b")
    assert result.ok and ran == ["b"]
    assert [s["step_id"] for s in result.steps] == ["b"]


def test_a_step_that_is_not_there_is_refused(world) -> None:
    ctx, rec, _ = world
    with pytest.raises(ValidationError, match="no step|There is no step"):
        try_workflow(ctx, parse_workflow(_WF), str(rec.id), only_step="zzz")


def test_a_host_trial_keeps_more_changes_and_passes_only_step(ctx, monkeypatch) -> None:
    from civex.workflows import host, trial

    ctx.schema_svc.create("doc")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {})
    ctx.commit()
    seen: list[str | None] = []

    def fake(
        ctx_,
        wf,
        record_id,
        inputs,
        scripts,
        should_stop,
        only_step=None,
        wrote=False,
        live=None,
    ):
        seen.append(only_step)
        return trial.TrialResult(
            ok=True, steps=[], changes=[], would_start={}, more_changes=7
        )

    monkeypatch.setattr(trial, "try_workflow", fake)
    (row,) = host.try_for_host(
        Project.local(ctx.config),
        "name: w\nrecord_schema: doc\nsteps:\n  - id: a\n    run: ls\n",
        [str(rec.id)],
        only_step="a",
    )
    assert row.more_changes == 7 and seen == ["a"]


def test_a_set_of_files_from_the_last_try_is_there_for_one_step_and_is_freed(
    ctx, tmp_path
) -> None:
    import os

    from civex.workflows import trial_cache
    from civex.workflows.step_contract import stage_gets

    sub = tmp_path / "run" / "sets" / "a" / "parts"
    sub.mkdir(parents=True)
    (sub / "0-x.txt").write_text("hello")
    steps = [
        {
            "step_id": "a",
            "status": "success",
            "outputs": {"parts": [{"name": "x.txt", "path": str(sub / "0-x.txt")}]},
        }
    ]

    class S:  # the parts of a workflow `remember` and `seed` read
        def __init__(self, i):
            self.id = i

    wf = type("W", (), {"steps": [S("a"), S("b")]})()
    key = ("kept", "r1")
    trial_cache.remember(key, ["fa", "fb"], wf, steps)
    (tmp_path / "run" / "sets" / "a" / "parts" / "0-x.txt").unlink()  # the run is over
    seeded = trial_cache.seed(key, wf, ["fa", "fb"], "b")
    path = seeded["a"]["parts"][0]["path"]
    assert os.path.isfile(path) and path.startswith(str(trial_cache.kept_roots()[0]))

    work = tmp_path / "work"
    work.mkdir()
    manifest = stage_gets(None, {"parts": seeded["a"]["parts"]}, work, None)
    assert manifest["parts"]["kind"] == "files"
    assert (work / "gets" / "parts" / "x.txt").read_text() == "hello"

    trial_cache.remember(key, ["fa", "fb"], wf, [])  # a Try that gave none
    assert not os.path.exists(path)  # replaced: its files went with it


def test_what_the_workflow_asks_for_at_start_is_offered() -> None:
    from civex.workflows import sources

    wf = parse_workflow(
        _WF
        + """inputs:
  scans: {type: files}
  cutoff: {type: value, default: 0.7}
"""
    )
    groups = sources.sources_for(wf, 1, record=None, schema=None, plugins={}, kept={})
    start = next(g for g in groups if g["origin"] == "start")
    assert start["label"] == "Given at start"
    (cutoff,) = start["entries"]
    assert cutoff["ref"] == "__input__.cutoff" and cutoff["kind"] == "value"
    assert cutoff["preview"] == "0.7"
    # files asked for at start are their own Files step, said the same way
    scans = next(g for g in groups if g.get("id") == "scans")
    assert scans["label"] == "Given at start"
    # none asked for: no group
    plain = sources.sources_for(
        parse_workflow(_WF), 1, record=None, schema=None, plugins={}, kept={}
    )
    assert not any(g["origin"] == "start" for g in plain)


def test_a_step_is_out_of_date_when_something_before_it_changed(world) -> None:
    from civex.workflows import trial_cache

    ctx, rec, _ = world
    wf = parse_workflow(_WF)
    try_workflow(ctx, wf, str(rec.id))
    key = (wf.name, str(rec.id))
    assert (
        trial_cache.status(key, wf, trial_cache.fingerprints(wf, rec, {}))["b"]["state"]
        == "ran"
    )
    edited = parse_workflow(_WF.replace("first", "first --changed"))
    states = trial_cache.status(key, edited, trial_cache.fingerprints(edited, rec, {}))
    assert states["a"]["state"] == "stale" and states["b"]["state"] == "stale"


def test_a_shared_folder_keeps_a_try_for_another_process(world, tmp_path) -> None:
    """With `Project.trial_cache_dir`, what a Try gave is read back from the folder
    even by a process that has none in memory (a fresh module state stands in)."""
    from civex.workflows import trial_cache

    ctx, rec, ran = world
    shared = tmp_path / "shared"
    ctx.project = dataclasses.replace(ctx.project, trial_cache_dir=shared)
    wf = parse_workflow(_WF)
    assert try_workflow(ctx, wf, str(rec.id)).ok and ran == ["a", "b"]
    assert (shared).is_dir() and any(shared.iterdir())
    trial_cache._entries.clear()  # another process: nothing in memory
    ran.clear()
    result = try_workflow(ctx, wf, str(rec.id), only_step="b")
    assert result.ok and ran == ["b"]  # `a` came from the folder
    assert (
        trial_cache.seed(("w", str(rec.id)), wf, ["x", "y"], "b", shared) == {}
    )  # other fingerprints: not served
    for n in range(trial_cache.MAX_ENTRIES + 3):  # bounded: the oldest entries go
        trial_cache.remember(("w", f"r{n}"), ["x"], wf, [], keep=False, store=shared)
        trial_cache._save(shared, ("w", f"r{n}"), {"a": ("x", {})}, set())
    assert (
        len([d for d in shared.iterdir() if (d / "data.json").is_file()])
        <= trial_cache.MAX_ENTRIES
    )


def test_a_try_shows_what_a_code_step_would_change(ctx) -> None:
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {"title": "t"})
    ctx.commit()

    class Runner:
        def run(self, spec, request, work, timeout):
            if request["context"]["step"] == "b":
                line = {"op": "update", "record": str(rec.id), "set": {"title": "new"}}
                (work / request["context"]["out"] / "changes.json").write_text(
                    json.dumps(line)
                )
            return {"contract": 1, "set": {}}

    project = dataclasses.replace(
        Project.local(ctx.config),
        features=frozenset({f.WORKFLOW_RUNS}),
        step_runner=Runner(),
    )
    here = build_context(project)
    wf = parse_workflow(
        _WF.replace("w\n", "pending\n", 1).replace(
            "steps:", "permissions: {data: [{kind: doc, can: [update]}]}\nsteps:"
        )
    )
    whole = try_workflow(here, wf, str(rec.id))
    assert whole.ok and not whole.unapplied
    assert [(f.field, f.after) for c in whole.changes for f in c.fields] == [
        ("title", "new")
    ]
    assert here.record_svc.get(str(rec.id)).data["title"] == "t"
