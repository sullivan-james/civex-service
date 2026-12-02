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


#: The engine's own line about a step: "[s] ✓ 0.690s", "[s] ✗ ...", "[s]
#: skipped: ...", "✓ done (...)", what a step proposed and what the save did. The log, not what a
#: record's run said.
_STEP_MARK = re.compile(
    r"^(\[[^\]]*\] ?)?(✓|✗|skipped: its condition|Saved from |Nothing to save$"
    r"|Proposed: |Saved \d|Would save \d|Not allowed: \d|Unchanged: \d)"
)


def is_step_mark(line: str) -> bool:
    """Whether `line` is the engine's own line about how a step went."""
    return _STEP_MARK.match(line.strip()) is not None


def in_step_order(lines: list[str], order: list[str]) -> list[str]:
    """A host's whole log, each step's lines together in the order of the
    run's steps (`order`), each step's own lines in the order written. A line
    names its step as "[step] text"; a line that names none goes with the line
    before it ("[] text" is the text alone); lines before any step come first.
    A step that is not in `order` keeps its place after those that are."""
    groups: dict[str, list[str]] = {}
    first: list[str] = []
    current: list[str] | None = None
    for line in lines:
        if line.lstrip().startswith("["):
            line = line.lstrip()  # the engine indents its own "  [step] ..."
        m = re.match(r"\[([^\]]*)\] ?(.*)$", line)
        if m is not None and m[1] == "" and m[2].lstrip().startswith("["):
            line = m[2].strip()  # the engine's own "[step] ..." line, as a host kept it
            m = re.match(r"\[([^\]]*)\] ?(.*)$", line)
        if m is None or m[1] == "":
            text = line if m is None else m[2]
            (current if current is not None else first).append(text)
            continue
        current = groups.setdefault(m[1], [])
        current.append(line)
    rank = {name: i for i, name in enumerate(order)}
    names = sorted(groups, key=lambda n: rank.get(n, len(rank)))
    return collapse(first + [line for n in names for line in groups[n]])


def step_lines(lines: list[str], step: str) -> list[str]:
    """What a host's whole log says under "[step]", without the prefix."""
    lead = f"[{step}]"
    return [
        line.lstrip()[len(lead) :].lstrip()
        for line in lines
        if line.lstrip().startswith(lead)
    ]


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
