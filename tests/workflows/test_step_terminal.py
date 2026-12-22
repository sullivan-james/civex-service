"""A terminal in a commands step is the step's own sandbox, staged as a run is."""

from __future__ import annotations

import subprocess

import pytest

from civex.domain.exceptions import ValidationError
from civex.workflows import terminal

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


YAML = """
name: w
record_schema: doc
steps:
  - id: a
    run: printf 42 > "$CIVEX_OUT/n"
  - id: b
    run: echo not run
"""


@pytest.fixture
def world(ctx):
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.collection_svc.create("c")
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


def test_only_a_commands_step_has_a_terminal(world) -> None:
    ctx, _ = world
    with pytest.raises(ValidationError, match="commands"):
        terminal.prepare(ctx, YAML, "nope", None, {})
