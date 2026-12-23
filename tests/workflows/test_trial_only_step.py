"""Run one step of a Try: the earlier steps' ports come from the last Try."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from civex.context import build_context
from civex.domain import features as f
from civex.domain.exceptions import ValidationError
from civex.project import Project
from civex.workflows import ports, trial_cache
from civex.workflows.definition import parse_workflow
from civex.workflows.trial import try_workflow
from workflows.tasks import FakeRunner

_WF = """
format: 2
name: w
environment: {image: "img:1"}
triggers: {record_created: {schema: doc}}
steps:
  - {id: a, run: first, gives: {parts: {kind: files}}}
  - {id: b, run: second, gets: {got: parts}}
"""


def play(doc, work) -> None:
    if doc["step"] == "a":
        (work / "out" / "parts").mkdir()
        (work / "out" / "parts" / "x.txt").write_text("hello")
    else:
        assert (work / "in" / "got" / "x.txt").read_text() == "hello"


@pytest.fixture
def world(ctx, tmp_path):
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {"title": "t"})
    ctx.commit()
    runner = FakeRunner(play)
    project = dataclasses.replace(
        Project.local(ctx.config),
        features=frozenset({f.WORKFLOW_RUNS}),
        step_runner=runner,
        trial_cache_dir=tmp_path / "shared",
    )
    here = build_context(project)
    yield here, rec, runner
    here.close()


@pytest.mark.parametrize("shared", [True, False])
def test_one_step_uses_what_the_last_try_gave(world, shared) -> None:
    ctx, rec, runner = world
    if not shared:
        ctx.project = dataclasses.replace(ctx.project, trial_cache_dir=None)
    wf = parse_workflow(_WF)
    result = try_workflow(ctx, wf, str(rec.id))
    assert result.ok, result.error
    assert runner.ran == ["a", "b"]
    runner.docs.clear()
    result = try_workflow(ctx, wf, str(rec.id), only_step="b")
    assert result.ok, result.error
    assert runner.ran == ["b"] and [s["step_id"] for s in result.steps] == ["b"]


def test_an_entry_half_gone_is_not_kept(world) -> None:
    ctx, rec, runner = world
    wf = parse_workflow(_WF)
    assert try_workflow(ctx, wf, str(rec.id)).ok
    for blob in ctx.project.trial_cache_dir.glob("*/files/*"):
        blob.unlink()
    runner.docs.clear()
    assert try_workflow(ctx, wf, str(rec.id), only_step="b").ok
    assert runner.ran == ["a", "b"]


def test_a_step_that_is_not_there_is_refused(world) -> None:
    ctx, rec, _ = world
    with pytest.raises(ValidationError, match="There is no step"):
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
        "format: 2\nname: w\ntriggers: {record_created: {schema: doc}}\nsteps:\n  - id: a\n    run: ls\n",
        [str(rec.id)],
        only_step="a",
    )
    assert row.more_changes == 7 and seen == ["a"]


def test_a_step_is_out_of_date_when_something_before_it_changed(world) -> None:
    ctx, rec, _ = world
    wf = parse_workflow(_WF)
    assert try_workflow(ctx, wf, str(rec.id)).ok
    root = ctx.project.trial_cache_dir

    def states(of) -> list[str]:
        fps = trial_cache.fingerprints(of, rec, {})
        found = trial_cache.status((wf.name, str(rec.id)), of, fps, root)
        return [found[s.id]["state"] for s in of.steps]

    assert states(wf) == ["ran", "ran"]
    assert states(parse_workflow(_WF.replace("first", "changed"))) == ["stale"] * 2
    assert states(parse_workflow(_WF.replace("second", "changed"))) == ["ran", "stale"]


def test_what_is_kept_is_bounded_and_freed(tmp_path, monkeypatch) -> None:
    wf = parse_workflow(_WF)
    root, store = tmp_path / "kept", ports.PortStore(tmp_path / "run")
    one = {"a": {"v": store.put_value("v", "x" * 100)}}
    for n in range(trial_cache.MAX_ENTRIES + 3):
        trial_cache.remember(("w", f"r{n}"), wf, ["1", "2"], store, one, root=root)
    assert len(list(root.iterdir())) == trial_cache.MAX_ENTRIES
    last = ("w", f"r{trial_cache.MAX_ENTRIES + 2}")
    assert trial_cache.seed(last, wf, ["1", "2"], store, "b", root) == one
    assert trial_cache.seed(last, wf, ["9", "9"], store, "b", root) == {}
    # A Try that gave nothing replaces it, files and all.
    trial_cache.remember(last, wf, ["1", "2"], store, {}, root=root)
    assert trial_cache.seed(last, wf, ["1", "2"], store, "b", root) == {}
    assert not list(trial_cache._entry(root, last).glob("files/*"))
    # Too big to keep: run again instead.
    monkeypatch.setattr(trial_cache, "MAX_ENTRY_BYTES", 50)
    trial_cache.remember(last, wf, ["1", "2"], store, one, root=root)
    assert trial_cache.seed(last, wf, ["1", "2"], store, "b", root) == {}


def test_what_a_test_kept_is_not_used_for_other_values() -> None:
    """A step tested with one value is out of date for another: the values given
    are part of what a kept result depends on (none given: as before)."""
    wf = parse_workflow(
        "format: 2\nname: w\ninputs:\n  n: {type: value, default: 1}\nsteps:\n"
        "  - {id: s, run: 'true'}\n"
    )
    rec = SimpleNamespace(id=uuid.uuid4(), updated_at=datetime(2026, 1, 1, tzinfo=UTC))
    plain = trial_cache.fingerprints(wf, rec, None)
    assert trial_cache.fingerprints(wf, rec, None, {}) == plain
    assert trial_cache.fingerprints(wf, rec, None, {"n": 2}) != plain
