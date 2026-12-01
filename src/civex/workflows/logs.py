"""What a workflow run prints, kept for its record: stdout, stderr and log
lines, without the web server's and database's own chatter. Shared by the
background drain and a trial run, so both keep the same log."""

from __future__ import annotations

import contextlib
import io
import logging
import re

_NOISY_PREFIXES = (
    "sqlalchemy",
    "uvicorn",
    "fastapi",
    "httpx",
    "asyncio",
    "urllib3",
    "watchfiles",
    "h11",
    # The schema being brought current ("Context impl PostgresqlImpl", ...):
    # not something the run did.
    "alembic",
)


class _WorkflowLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not any(record.name.startswith(p) for p in _NOISY_PREFIXES)


class _PlainFormatter(logging.Formatter):
    """A run's log in plain words: what the engine and its built-in steps say is
    the line itself ("Warning: ..." or "Error: ..." when it is one), with no
    level column or module name; another library's line keeps its name."""

    def format(self, record: logging.LogRecord) -> str:
        text = record.getMessage()
        if record.exc_info:
            text = f"{text}\n{self.formatException(record.exc_info)}"
        if not record.name.startswith("civex."):
            return f"{record.levelname} {record.name}: {text}"
        if record.levelno >= logging.ERROR:
            return text if text.lstrip().startswith("[") else f"Error: {text}"
        if record.levelno >= logging.WARNING:
            return f"Warning: {text}"
        return text


_RECORD_ID = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
)


def collapse(lines: list[str]) -> list[str]:
    """`lines` with each run of the same line written once, as "line ×N". Lines
    that differ only by the record they name (a record id) count as the same:
    "…: no contour file ×256". Blank lines are left alone."""
    out: list[str] = []
    key: str | None = None
    first = ""
    same = True
    n = 0

    def flush() -> None:
        if n == 1:
            out.append(first)
        elif n > 1:
            out.append(f"{first if same else key} ×{n}")

    for raw in lines:
        line = raw.rstrip()
        k = _RECORD_ID.sub("…", line)
        if key is not None and k == key and k.strip():
            n += 1
            same = same and line == first
            continue
        flush()
        key, first, same, n = k, line, True, 1
    flush()
    return out


def concise(text: str | None) -> str | None:
    """A log's text with its repeated lines collapsed (`collapse`)."""
    if not text:
        return text
    return "\n".join(collapse(text.splitlines()))


def rest_of_log(lines: list[str], shown: dict[str, list[str]]) -> list[str]:
    """A run's whole log without what its steps already show: a line written
    as "[step] text" is left out when `shown[step]` (that step's own lines and
    notes) has the text, so the page never prints the same line twice. A line
    a host wrote with an empty step ("[] text") is the text alone."""
    out: list[str] = []
    for line in lines:
        m = re.match(r"\[([^\]]*)\] ?(.*)$", line)
        if m is None:
            out.append(line)
        elif m[1] == "":
            out.append(m[2])
        elif m[2] not in shown.get(m[1], ()):
            out.append(line)
    return collapse(out)


@contextlib.contextmanager
def capture_output():
    """Capture stdout, stderr, and non-noisy log records into a single buffer."""
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setLevel(logging.INFO)
    handler.setFormatter(_PlainFormatter())
    handler.addFilter(_WorkflowLogFilter())
    root = logging.getLogger()
    prev_level = root.level
    root.addHandler(handler)
    root.setLevel(min(prev_level, logging.DEBUG))
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            yield buf
    finally:
        root.removeHandler(handler)
        root.setLevel(prev_level)
