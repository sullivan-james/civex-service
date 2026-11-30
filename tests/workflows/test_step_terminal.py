"""A terminal in a commands step is the step's own sandbox, staged as a run is."""

from __future__ import annotations

import subprocess

import pytest

from civex.domain.exceptions import ValidationError
from civex.workflows import terminal
from civex.workflows.definition import parse_workflow
from civex.workflows.trial import try_workflow

YAML = """
name: w
record_schema: doc
steps:
  - id: a
    outputs: [n]
    run: printf 42 > "$CIVEX_OUT/n"
  - id: b
    inputs: {n: a.n}
    run: echo not run
"""


@pytest.fixture
def world(ctx):
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.dataset_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {"title": "t"})
    ctx.commit()
    return ctx, rec


def _shell(opened, line: str) -> str:
    done = subprocess.run(
        opened.argv,
        input=f"{line}\nexit\n",
        env=opened.env,
        cwd=opened.cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return done.stdout


def test_the_shell_has_what_the_step_gets_from_the_last_try(world) -> None:
    ctx, rec = world
    assert try_workflow(ctx, parse_workflow(YAML), str(rec.id)).ok
    opened = terminal.prepare(ctx, YAML, "b", None, {})
    try:
        out = _shell(opened, 'echo "in=$CIVEX_IN_N file=$(cat "$CIVEX_IN/n")"')
    finally:
        opened.cleanup()
    assert "in=42 file=42" in out


def test_without_a_try_a_step_that_gets_something_says_so(world) -> None:
    ctx, _ = world
    with pytest.raises(ValidationError, match="Try it first"):
        terminal.prepare(ctx, YAML.replace("name: w", "name: fresh"), "b", None, {})


def test_only_a_commands_step_has_a_terminal(world) -> None:
    ctx, _ = world
    with pytest.raises(ValidationError, match="commands"):
        terminal.prepare(ctx, YAML, "nope", None, {})
