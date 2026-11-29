"""The step SDK as a folder of files a host can put in a sandbox.

`civex_plugin_sdk.step` is standard library only, so a script step runs in a
bare Python image once this folder is on its `PYTHONPATH`. `sdk_files()` gives
the files of that folder: a package `civex_plugin_sdk` that holds just the step
module (the plugin classes, which need pydantic, are not part of it).
"""

from __future__ import annotations

from pathlib import Path

#: The folder name a host stages `sdk_files()` under; on `PYTHONPATH` it makes
#: `from civex_plugin_sdk.step import step` work.
SDK_FOLDER = "civex_plugin_sdk"

_INIT = '"""civex step SDK (the standard-library part: `civex_plugin_sdk.step`)."""\n'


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
    """`{path: bytes}` of the SDK's step module as a package, paths relative to
    the folder that goes on `PYTHONPATH` (`civex_plugin_sdk/step.py`, ...), and
    the `civex` step command (`bin/civex`, which goes on `PATH`)."""
    import civex_plugin_sdk.step as step_module

    source = Path(step_module.__file__ or "").read_bytes()
    return {
        f"{SDK_FOLDER}/__init__.py": _INIT.encode(),
        f"{SDK_FOLDER}/step.py": source,
        CLI_PATH: cli_source(),
    }
