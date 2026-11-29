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


def sdk_files() -> dict[str, bytes]:
    """`{path: bytes}` of the SDK's step module as a package, paths relative to
    the folder that goes on `PYTHONPATH` (`civex_plugin_sdk/step.py`, ...)."""
    import civex_plugin_sdk.step as step_module

    source = Path(step_module.__file__ or "").read_bytes()
    return {
        f"{SDK_FOLDER}/__init__.py": _INIT.encode(),
        f"{SDK_FOLDER}/step.py": source,
    }
