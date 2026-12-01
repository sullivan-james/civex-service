"""Where a failed run stopped: the step, and the file and line its error names.

A step's code is a file of the workflow's folder, and what it prints when it
fails (a Python traceback, a compiler's `main.c:12`, a stack's `at x (a.js:3:9)`)
names the file and line. The run page links to that place.
"""

from __future__ import annotations

import re
from typing import Any

_PYTHON = re.compile(r'File "([^"]+)", line (\d+)')
_COLON = re.compile(r"([\w./-]+\.[A-Za-z0-9]+):(\d+)(?::\d+)?")


def places_in(text: str) -> list[tuple[str, int]]:
    """`(file, line)` for each place `text` names: tracebacks first, then
    `path:line` mentions, each in the order written."""
    found = [(m[1], int(m[2])) for m in _PYTHON.finditer(text)]
    found += [(m[1], int(m[2])) for m in _COLON.finditer(text)]
    return [(f.removeprefix("./"), n) for f, n in found]


def failed_at(
    error: str | None, log: str | None, steps: list[dict[str, Any]] | None
) -> dict[str, Any] | None:
    """`{step_id, file, line}` for a failed run: the first failed step, and the
    last place the error and log name (where it stopped); each None when not
    known. None when nothing failed."""
    step = next(
        (x.get("step_id") for x in steps or [] if x.get("status") == "failed"), None
    )
    if step is None and not error:
        return None
    places = places_in(f"{error or ''}\n{log or ''}")
    file, line = places[-1] if places else (None, None)
    return {"step_id": step, "file": file, "line": line}
