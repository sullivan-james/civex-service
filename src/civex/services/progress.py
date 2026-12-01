"""How far a long request has got, for a client that is waiting on it.

A big selection takes a while to work out and to build, and the request that asks
for it says nothing until it ends. So the client tags the request with an id and
asks, from the side, how far along it is; the work updates a `Progress` as it goes.
It lives in memory in the one server process (like the move worker's live
numbers), is never saved, and is forgotten shortly after it finishes.

An action made of several stages declares them up front (`Progress.plan`), each
with its share of the whole, so the client draws ONE bar that fills once from
start to end: `overall` is the stages done plus the share of the current one,
and it never goes back, whatever a stage's own count does.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from civex.domain.rates import RateWindow, eta_seconds

# A client-chosen id: short and plain, so it can't be used to smuggle anything.
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_KEEP_FINISHED_SECONDS = 120
_KEEP_UNTOUCHED_SECONDS = 3600
# Most progress entries held at once, whatever starts them: the oldest finished
# (then the least recently touched) go first.
_MAX_STATES = 2000


@dataclass
class _State:
    phase: str = ""
    done: int = 0
    total: int = 0
    finished: bool = False
    error: str | None = None
    touched: float = 0.0
    # For a stage that moves bytes (downloading): how many so far and of how
    # many (0 = not known), how fast, and how long the rest will take.
    bytes_done: int = 0
    bytes_total: int = 0
    rate: float = 0.0
    eta: float | None = None
    # The person asked for the work to stop (work done in chunks looks
    # between two; what it has done stays).
    cancelled: bool = False
    # The stages declared for the whole action (label, share of the whole,
    # shares adding up to 1), the one it is in (-1 = none yet), and how far the
    # whole is (0 to 1, only ever rising). Empty when none were declared.
    stages: list[tuple[str, float]] = field(default_factory=list)
    stage: int = -1
    overall: float = 0.0
    # The stage now reported is not one of the declared ones (a step inside
    # the current stage): it names what is going on but moves no bar.
    aside: bool = False

    def _start(self, index: int) -> float:
        return sum(w for _, w in self.stages[:index])

    def _rise(self) -> None:
        """Work `overall` out again from the stage and its count; never lower."""
        if not self.stages or self.stage < 0 or self.aside:
            return
        weight = self.stages[self.stage][1]
        if self.total > 0:
            part = min(self.done / self.total, 1.0)
        elif self.bytes_total > 0:
            part = min(self.bytes_done / self.bytes_total, 1.0)
        else:
            part = 0.0
        here = self._start(self.stage) + weight * max(part, 0.0)
        self.overall = min(1.0, max(self.overall, here))


class Progress:
    """What the work reports into. All methods are cheap and safe from any thread."""

    def __init__(self, state: _State, lock: threading.Lock) -> None:
        self._state = state
        self._lock = lock
        self._rate = RateWindow()

    def plan(self, *stages: tuple[str, float]) -> None:
        """The stages the whole action goes through, in order, each with its
        share of the work (any positive numbers: they are scaled to add up to
        one). Declared once, by the outermost caller: a later plan (from a
        helper it calls) is ignored. `phase` then moves only forward: a stage
        passed over counts as done, the stage it is in named again keeps the
        bar where it is, and a label that is not a stage names a step inside
        the current one."""
        whole = sum(max(w, 0.0) for _, w in stages)
        if whole <= 0:
            return
        with self._lock:
            if self._state.stages:
                return
            self._state.stages = [(label, max(w, 0.0) / whole) for label, w in stages]

    def phase(self, label: str, total: int = 0, total_bytes: int = 0) -> None:
        """A new stage of the work, with how many steps it has (0 = not known)
        and, for one that moves bytes, how many."""
        with self._lock:
            state = self._state
            if state.stages:
                labels = [name for name, _ in state.stages]
                ahead = [
                    i
                    for i in range(max(state.stage, 0), len(labels))
                    if labels[i] == label
                ]
                state.aside = not ahead
                if ahead:
                    state.stage = ahead[0]
                    # Everything before it is done, gone through or not.
                    state.overall = max(state.overall, state._start(state.stage))
            self._state.phase = label
            self._state.done = 0
            self._state.total = max(total, 0)
            self._state.bytes_done = 0
            self._state.bytes_total = max(total_bytes, 0)
            self._state.rate = 0.0
            self._state.eta = None
            self._state.touched = time.monotonic()
        self._rate = RateWindow()

    def add_bytes(self, n: int) -> None:
        """Bytes that have just arrived (or moved) in this stage."""
        with self._lock:
            now = time.monotonic()
            self._state.bytes_done += n
            self._state.rate = self._rate.add(now, self._state.bytes_done)
            self._state.eta = eta_seconds(
                self._state.rate, self._state.bytes_done, self._state.bytes_total
            )
            self._state.touched = now
            self._state._rise()

    def advance(self, done: int, total: int | None = None) -> None:
        """Steps done so far in this stage (and, if it has just become known, how many
        there are)."""
        with self._lock:
            self._state.done = done
            if total is not None:
                self._state.total = max(total, 0)
            self._state.touched = time.monotonic()
            self._state._rise()

    @property
    def cancelled(self) -> bool:
        """Whether the person watching asked for the work to stop."""
        with self._lock:
            return self._state.cancelled

    @property
    def unfinished(self) -> bool:
        """Whether the stage has steps left: it has a known total and has not
        reached it (a stop or a failure part way leaves it so)."""
        with self._lock:
            return self._state.total > 0 and self._state.done < self._state.total

    def finish(self, error: str | None = None) -> None:
        with self._lock:
            self._state.finished = True
            self._state.error = error
            # Done is the whole bar; a failure or a stop leaves it where it got.
            if error is None and not self._state.cancelled:
                self._state.overall = 1.0
            self._state.touched = time.monotonic()


def _stage_spans(state: _State) -> list[dict[str, Any]]:
    """Each declared stage as where it starts and ends on the bar (0 to 1)
    and whether it is done, the current one or still to come."""
    spans = []
    start = 0.0
    for index, (label, weight) in enumerate(state.stages):
        end = 1.0 if index == len(state.stages) - 1 else start + weight
        spans.append(
            {
                "label": label,
                "start": round(start, 6),
                "end": round(end, 6),
                "state": (
                    "done"
                    if index < state.stage or state.overall >= 1.0
                    else "current"
                    if index == state.stage
                    else "next"
                ),
            }
        )
        start = end
    return spans


class ProgressRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Keyed on who asked (project and person) and the id they chose, so one
        # caller can neither read nor stop another's.
        self._states: dict[tuple[str, str], _State] = {}

    @staticmethod
    def valid(progress_id: str | None) -> bool:
        return bool(progress_id and _ID_RE.match(progress_id))

    def start(self, progress_id: str, owner: str = "") -> Progress:
        """Begin reporting under `progress_id` (which must be `valid`) for
        `owner` (the project and person: `server.routers.file_access`)."""
        with self._lock:
            self._forget_old()
            state = self._states[(owner, progress_id)] = _State(
                touched=time.monotonic()
            )
            self._cap()
        return Progress(state, self._lock)

    def get(self, progress_id: str, owner: str = "") -> dict[str, Any] | None:
        with self._lock:
            self._forget_old()
            state = self._states.get((owner, progress_id))
            if state is None:
                return None
            return {
                "phase": state.phase,
                "done": state.done,
                "total": state.total,
                "finished": state.finished,
                "error": state.error,
                "bytes_done": state.bytes_done,
                "bytes_total": state.bytes_total,
                "rate": state.rate,
                "eta": state.eta,
                # One bar for the whole action, when its stages were declared.
                "overall": state.overall if state.stages else None,
                "stages": _stage_spans(state),
            }

    def cancel(self, progress_id: str, owner: str = "") -> bool:
        """Ask the work reporting under this id to stop. False when nothing
        is (it hasn't begun, or ended a while ago)."""
        with self._lock:
            state = self._states.get((owner, progress_id))
            if state is None or state.finished:
                return False
            state.cancelled = True
            return True

    def _cap(self) -> None:
        """Keep at most `_MAX_STATES`: finished ones first, then the least
        recently touched."""
        extra = len(self._states) - _MAX_STATES
        if extra <= 0:
            return
        order = sorted(
            self._states.items(), key=lambda kv: (not kv[1].finished, kv[1].touched)
        )
        for key, _ in order[:extra]:
            del self._states[key]

    def _forget_old(self) -> None:
        now = time.monotonic()
        for pid, state in list(self._states.items()):
            age = now - state.touched
            if (state.finished and age > _KEEP_FINISHED_SECONDS) or (
                age > _KEEP_UNTOUCHED_SECONDS
            ):
                del self._states[pid]
        self._cap()


registry = ProgressRegistry()
