"""The `civex` step command as a folder of files a host can put in a sandbox.

`sdk_files()` gives the files of that folder: the `civex` command (`bin/civex`,
which goes on the step's `PATH`; `workflows.step_cli`).
"""

from __future__ import annotations

from pathlib import Path

#: Where the `civex` step command is in the staged folder, to put on `PATH`
#: (`bin` is its folder). A host marks it executable (a tar from a host that
#: cannot keep modes needs the runner to do it): see `workflows.step_cli`.
CLI_PATH = "bin/civex"
CLI_FOLDER = "bin"


def cli_source(python: str | None = None) -> bytes:
    """The text of the `civex` step command (`workflows.step_cli`, one file of the
    standard library). `python`: the interpreter its first line names, for a
    machine where `/usr/bin/env python3` is not the one to use."""
    text = Path(__file__).with_name("step_cli.py").read_text("utf-8")
    if python:
        _, _, rest = text.partition("\n")
        text = f"#!{python}\n{rest}"
    return text.encode("utf-8")


def sdk_files() -> dict[str, bytes]:
    """`{path: bytes}` of the folder a step's sandbox gets: the `civex` step
    command (`bin/civex`, which goes on `PATH`)."""
    return {CLI_PATH: cli_source()}
