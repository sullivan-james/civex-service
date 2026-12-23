"""A terminal in a commands step is the step's own sandbox, staged as a run is."""

from __future__ import annotations

import subprocess

import pytest

from civex.domain import features as f
from civex.domain.exceptions import ValidationError
from civex.workflows import terminal
from civex.workflows.definition import parse_workflow
from civex.workflows.trial import try_workflow

YAML = """
format: 2
name: w
triggers: {record_created: {schema: doc}}
inputs: {cut: {type: value}}
steps:
  - {id: a, run: "printf 42 > out/n.txt", gives: {n: {kind: value}}}
  - {id: b, run: touch ran, gets: {n: n}}
  - {id: c, run: "true", gets: {cut: cut}}
"""


@pytest.fixture
def world(ctx):
    ctx.schema_svc.create("doc")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {})
    ctx.commit()
    return ctx, rec


def test_the_shell_is_where_the_step_would_run(world) -> None:
    ctx, rec = world
    with pytest.raises(ValidationError, match="Try it first: this step gets 'n'"):
        terminal.prepare(ctx, YAML, "b", str(rec.id), {})
    assert try_workflow(ctx, parse_workflow(YAML), str(rec.id), only_step="a").ok
    opened = terminal.prepare(ctx, YAML, "b", str(rec.id), {})
    try:
        said = subprocess.run(
            opened.argv,
            input="cat in/n.txt; ls -d in out ran; env | grep ^CIVEX\nexit\n",
            env=opened.env,
            cwd=opened.cwd,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
    finally:
        opened.cleanup()
    assert said.split() == ["42", "in", "out"]  # nothing was run for it


def test_a_host_takes_the_task_and_its_files(world) -> None:
    ctx, rec = world
    staged = terminal.stage(ctx, YAML, "a", str(rec.id), {})
    assert staged.doc["command"] == "printf 42 > out/n.txt"
    assert all(staged.desk.file(i["sha256"]).is_file() for i in staged.doc["inputs"])
    root = staged.desk.root.parent
    staged.cleanup()
    assert not root.exists()


def test_what_a_terminal_cannot_open_says_why(world) -> None:
    ctx, rec = world
    with pytest.raises(ValidationError, match="commands"):
        terminal.prepare(ctx, YAML, "nope", None, {})
    with pytest.raises(ValidationError, match="Give a value for 'cut' first"):
        terminal.stage(ctx, YAML, "c", None, {})
    terminal.stage(ctx, YAML, "c", None, {}, {"cut": 3}).cleanup()


def test_the_hosted_feature_is_named_and_not_local() -> None:
    assert f.HOSTED_TERMINAL in f.FEATURES and f.HOSTED_TERMINAL not in f.LOCAL_FEATURES
