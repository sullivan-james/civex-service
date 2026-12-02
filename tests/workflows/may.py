"""`may_change` for tests whose workflow writes: everything, in a collection."""

from __future__ import annotations

from typing import Any

from civex.workflows.may_change import OPS


def anything_in(*collections: str) -> list[dict[str, Any]]:
    return [{"collection": c, "can": list(OPS)} for c in collections]


def python_line(code: str) -> str:
    """One `run:` line that runs a Python program (a `run` is a single line)."""
    import base64
    import sys

    blob = base64.b64encode(code.encode()).decode()
    return f"{sys.executable} -c \"import base64;exec(base64.b64decode('{blob}'))\""


def on_this_machine(runner):
    """Run a host test's steps here, not in the (absent) image."""
    runner._can_use_containers = lambda: False
    return runner


def bash_line(script: str) -> str:
    """A (possibly many-line) shell script as one `run:` line."""
    import base64

    blob = base64.b64encode(script.encode()).decode()
    return f'bash -c "$(echo {blob} | base64 -d)"'


def one_line_runs(steps):
    """The steps with every multi-line `run` made one line."""
    return [
        {**s, "run": bash_line(s["run"])}
        if isinstance(s.get("run"), str) and "\n" in s["run"].strip()
        else s
        for s in steps
    ]
