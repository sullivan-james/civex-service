"""What a test of a workflow is doing now, step by step, while it runs.

The executor says when each step waits, starts and ends (`LiveSteps.state`);
a step run on this machine also says the last lines it printed (`tail`), and
building a step's prepared image is its own phase (`preparing`). Whoever runs
the test hands a `LiveSteps` in with `watching(...)`; with none, nothing here
is touched and a run goes exactly as before. Nothing is saved: it lasts as long
as the test, in the process running it.

The shape is the same wherever the test runs: `snapshot()` is a list of
`{id, state, started, seconds, log}`. `state` is one of `STATES`; `started` is
this process's clock (`time.time()`) when the step started, so whoever reads it
later on the same side can say how long it has been going; `seconds` is how
long it took once it ended; `log` is at most `MAX_LINES` lines of at most
`MAX_LINE` characters, the last ones it printed.
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator

# waiting: not started; queued: handed to a runner that hasn't taken it (a host);
# preparing: its environment is being made (a one-off build, or a host's sandbox);
# running; then done, failed or skipped.
STATES = ("waiting", "queued", "preparing", "running", "done", "failed", "skipped")
ENDED = ("done", "failed", "skipped")
MAX_LINES = 40
MAX_LINE = 500
TAIL_BYTES = 8192
MAX_STEPS = 200


def clamp_log(lines: list[str]) -> list[str]:
    return [str(x)[:MAX_LINE] for x in lines[-MAX_LINES:]]


def tail_of(fd: int) -> list[str]:
    """The last lines written to the open file `fd`, read without moving its
    position and never more than `TAIL_BYTES` of it."""
    size = os.fstat(fd).st_size
    start = max(0, size - TAIL_BYTES)
    text = os.pread(fd, size - start, start).decode("utf-8", "replace")
    lines = text.splitlines()
    if start > 0 and lines:
        lines = lines[1:]  # cut part way through a line
    return clamp_log(lines)


class LiveSteps:
    """The steps of one test as they go. Safe to read from another thread.
    `on_change` is told the snapshot each time a step's state changes (not
    for new log lines): a host keeps it where its pages read it."""

    def __init__(
        self, on_change: Callable[[list[dict[str, Any]]], None] | None = None
    ) -> None:
        self._steps: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._on_change = on_change
        self._t0: dict[str, float] = {}

    def plan(self, step_ids: list[str]) -> None:
        """A new run of these steps (in order): each waits."""
        with self._lock:
            self._steps = {
                sid: {
                    "id": sid,
                    "state": "waiting",
                    "started": None,
                    "seconds": None,
                    "log": [],
                }
                for sid in step_ids[:MAX_STEPS]
            }
            self._t0 = {}
        self._changed()

    def state(self, step_id: str, state: str, seconds: float | None = None) -> None:
        with self._lock:
            step = self._steps.get(step_id)
            if step is None:
                if len(self._steps) >= MAX_STEPS:
                    return
                step = self._steps[step_id] = {
                    "id": step_id,
                    "state": "waiting",
                    "started": None,
                    "seconds": None,
                    "log": [],
                }
            if step["state"] == state and state not in ENDED:
                return
            if step["state"] in ENDED and state not in ENDED:
                return  # said again after the fact (a job's steps): it ended
            if state in ("preparing", "running") and step["started"] is None:
                step["started"] = time.time()
                self._t0[step_id] = time.monotonic()
            if state in ENDED:
                if seconds is None and step_id in self._t0:
                    seconds = time.monotonic() - self._t0[step_id]
                step["seconds"] = round(seconds, 3) if seconds is not None else None
            step["state"] = state
        self._changed()

    def tail(self, step_id: str, lines: list[str]) -> None:
        with self._lock:
            step = self._steps.get(step_id)
            if step is not None:
                step["log"] = clamp_log(lines)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{**s, "log": list(s["log"])} for s in self._steps.values()]

    def _changed(self) -> None:
        if self._on_change is None:
            return
        try:
            self._on_change(self.snapshot())
        except Exception:  # noqa: BLE001 - looking on never fails the test
            pass


_CURRENT: ContextVar[LiveSteps | None] = ContextVar("civex_live_steps", default=None)


def current() -> LiveSteps | None:
    return _CURRENT.get()


@contextmanager
def watching(live: LiveSteps | None) -> Iterator[None]:
    token = _CURRENT.set(live)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def say(step_id: str, state: str, seconds: float | None = None) -> None:
    """Tell the test being watched (if any) that `step_id` is in `state`."""
    live = _CURRENT.get()
    if live is not None:
        live.state(step_id, state, seconds)


def answer(
    steps: list[dict[str, Any]], now: float | None = None
) -> list[dict[str, Any]]:
    """`snapshot()` as a page is told it: `seconds` so far for a step still
    going (from this side's clock), no clock reading of its own, held to the
    limits above whatever it came from."""
    now = time.time() if now is None else now
    out: list[dict[str, Any]] = []
    for s in steps[:MAX_STEPS]:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        state = s.get("state") if s.get("state") in STATES else "waiting"
        seconds = s.get("seconds")
        started = s.get("started")
        if state not in ENDED and isinstance(started, (int, float)):
            seconds = max(0.0, now - float(started))
        out.append(
            {
                "id": str(s["id"])[:200],
                "state": state,
                "seconds": round(float(seconds), 1)
                if isinstance(seconds, (int, float))
                else None,
                "log": clamp_log([str(x) for x in s.get("log") or []]),
            }
        )
    return out


class Watches:
    """The tests being watched in this process, by (project, token): the
    page names a token when it starts a test and asks for it while it waits.
    Bounded: the oldest is dropped past `limit`."""

    def __init__(self, limit: int = 64) -> None:
        self._held: OrderedDict[tuple[str, str], LiveSteps] = OrderedDict()
        self._lock = threading.Lock()
        self._limit = limit

    def open(self, project: str, token: str) -> LiveSteps:
        live = LiveSteps()
        with self._lock:
            self._held[(project, token)] = live
            while len(self._held) > self._limit:
                self._held.popitem(last=False)
        return live

    def get(self, project: str, token: str) -> LiveSteps | None:
        with self._lock:
            return self._held.get((project, token))

    def close(self, project: str, token: str) -> None:
        with self._lock:
            self._held.pop((project, token), None)


WATCHES = Watches()
