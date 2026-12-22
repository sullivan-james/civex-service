"""The workflow file format check.

Every workflow file says which format it is written in (`format: 2`). There is
no upgrade: a file written in an older format is refused with
`OldWorkflowFormat`, saying to rewrite it, and a file in a format this civex
doesn't know yet (written by a newer civex) with `NeedsNewerCivex`, since
guessing what it means could write the wrong data.
"""

from __future__ import annotations

from typing import Any

#: The format this civex reads and writes.
FORMAT = 2

FORMAT_GUIDE = "https://civexdata.github.io/civex-docs/guides/workflows/#format-2"

FORMAT_ONE_MESSAGE = (
    f"This is a format 1 workflow: rewrite it for format 2 (see {FORMAT_GUIDE})"
)


class OldWorkflowFormat(ValueError):
    """A workflow written in a format this civex no longer reads."""


class NeedsNewerCivex(ValueError):
    """A workflow written in a format newer than this civex's."""


def check_format(raw: Any) -> None:
    """Raises `OldWorkflowFormat` or `NeedsNewerCivex` unless `raw` (a
    workflow's parsed YAML) is written in this civex's format. A file with no
    `format:` is format 1: every file was, before the key existed. Anything
    that isn't a mapping is left to the model to refuse."""
    if not isinstance(raw, dict):
        return
    fmt = raw.get("format", 1)
    if fmt == FORMAT:
        return
    if isinstance(fmt, bool) or not isinstance(fmt, int):
        raise OldWorkflowFormat(f"`format` is a number: write `format: {FORMAT}`")
    if fmt > FORMAT:
        raise NeedsNewerCivex(
            f"This workflow is written in format {fmt}, and this civex reads "
            f"format {FORMAT}: update civex to use it"
        )
    raise OldWorkflowFormat(FORMAT_ONE_MESSAGE)
