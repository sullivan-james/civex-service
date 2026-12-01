"""What a step's code file (`file: clean.py`) is run with, by its extension:
the program that runs it and the image it runs in when neither the step nor
the workflow names one.

Each default image is pinned by digest, so a host can run it as it is. When a
digest here is updated, a workflow a host has saved keeps the digest written
into it at save (`WorkflowService.pin_images`); one on this computer takes the
new default at its next run. The builder lists the same images
(`frontend/src/utils/workflowEnvironments.ts`); `frontend/scripts/
refresh-environment-digests.py` refreshes both, and a test checks they agree.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    label: str
    runner: str
    # None: no image of its own (a shell script runs wherever the workflow
    # says, or on this computer).
    image: str | None


PYTHON_IMAGE = "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
R_IMAGE = "rocker/r-ver:4.4@sha256:3dae5d2eeddf74f10e0a81fb6b7ae350295e288000304f438b844b2c1e00fe2c"
NODE_IMAGE = "node:22-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb"
JULIA_IMAGE = (
    "julia:1.11@sha256:d5ee107d21db337c1d5b32c1c1abb4d5711fc13d8339bee35d48d1512efe0917"
)

#: By extension, as written (`.R` and `.r` are both R).
LANGUAGES: dict[str, Language] = {
    ".py": Language("Python", "python", PYTHON_IMAGE),
    ".R": Language("R", "Rscript", R_IMAGE),
    ".r": Language("R", "Rscript", R_IMAGE),
    ".js": Language("Node", "node", NODE_IMAGE),
    ".jl": Language("Julia", "julia", JULIA_IMAGE),
    ".sh": Language("Shell", "sh", None),
}

#: A path inside the workflow's folder: letters, digits and `_ . - /`, no
#: leading `/`, no `..`, no empty part. It is put on a shell line, so nothing
#: else is allowed.
_FILE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$")


def extension(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name[name.rfind(".") :] if "." in name else ""


def file_problem(path: str) -> str | None:
    """Why `path` can't be a step's `file:`, or None."""
    if not isinstance(path, str) or not _FILE.match(path) or ".." in path.split("/"):
        return (
            f"`file: {path}` should be a file in the workflow's folder: letters, "
            "digits, '_', '-', '.', folders split by '/', no '..'"
        )
    ext = extension(path)
    if ext == ".java":
        return (
            "run Java from a .sh file (`file: run.sh` holding `java Main.java`), "
            "in a Java environment"
        )
    if ext not in LANGUAGES:
        known = ", ".join(sorted({e for e in LANGUAGES if e != ".r"}))
        return f"civex can't tell how to run '{path}': a step's file ends in {known}"
    return None


def language_of(path: str) -> Language:
    return LANGUAGES[extension(path)]


def command_for(path: str) -> str:
    """The line that runs the file: `python clean.py`."""
    return f"{language_of(path).runner} {shlex.quote(path)}"
