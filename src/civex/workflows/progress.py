"""How far each running workflow run has got, held in memory.

The executor says which step a run is on (`step_started`), and a plugin says
how far that step has got (`report`, from `WorkflowContext.progress` or a
subprocess plugin's `progress` frame). `GET /automation` reads it for the
status bar. Nothing here is saved: it describes a run while it lasts, in the
process running it, and is gone when the run ends (`finished`).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any


@dataclass(frozen=True)
class StepProgress:
    job_id: str
    workflow: str
    step: str
    plugin: str
    done: float | None = None
    total: float | None = None
    message: str = ""
    updated: float = 0.0
    # When the step began (epoch seconds).
    started: float = 0.0
    # While the run saves what its steps proposed: `SaveProgress.report()`.
    saving: dict[str, Any] | None = None


class RunProgress:
    def __init__(self) -> None:
        self._runs: dict[str, StepProgress] = {}
        self._lock = threading.Lock()

    def step_started(self, job_id: str, workflow: str, step: str, plugin: str) -> None:
        with self._lock:
            now = time.time()
            self._runs[job_id] = StepProgress(
                job_id, workflow, step, plugin, updated=now, started=now
            )

    def report(
        self,
        job_id: str,
        done: float | None,
        total: float | None = None,
        message: str = "",
    ) -> None:
        """How far the step `job_id` is on has got. Ignored for a run not
        started here (a step with no run, as in a test)."""
        with self._lock:
            current = self._runs.get(job_id)
            if current is None:
                return
            self._runs[job_id] = replace(
                current, done=done, total=total, message=message, updated=time.time()
            )

    def saving(self, job_id: str, report: dict[str, Any]) -> None:
        """How far the run `job_id` has got saving (`SaveProgress`)."""
        with self._lock:
            current = self._runs.get(job_id)
            if current is not None:
                self._runs[job_id] = replace(
                    current, saving=report, updated=time.time()
                )

    def finished(self, job_id: str) -> None:
        with self._lock:
            self._runs.pop(job_id, None)

    def of(self, job_ids: list[str]) -> list[StepProgress]:
        """The progress of those of `job_ids` running here."""
        with self._lock:
            return [self._runs[j] for j in job_ids if j in self._runs]


RUNS = RunProgress()


# How often a save says how far it has got, and the most rows it says.
SAVE_EVERY = 1.0
SAVE_ROWS = 50


class SaveProgress:
    """How far a run's save has got: `done` of `total` record changes (a field
    set on a record, a record made, a record deleted), and the save stage so
    far (`ChangeGate.save_stage`, at most `SAVE_ROWS` rows). Told to `sink` at
    the start, about once every `SAVE_EVERY` seconds, and at the end. Only
    says: nothing here touches what is being saved, and a sink that fails is
    ignored."""

    def __init__(
        self,
        total: int,
        sink: Callable[[dict[str, Any]], None],
        gate: Any = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.total = total
        self.done = 0
        self._sink = sink
        self._gate = gate
        self._clock = clock
        self._last = clock()
        self._say()

    def tick(self) -> None:
        self.done += 1
        if self._clock() - self._last >= SAVE_EVERY:
            self._say()

    def end(self) -> None:
        self.done = max(self.done, self.total)
        self._say()

    def report(self) -> dict[str, Any]:
        save = None
        if self._gate is not None:
            save = self._gate.save_stage()
            rows = save["rows"]
            save["more_rows"] += max(0, len(rows) - SAVE_ROWS)
            save["rows"] = rows[:SAVE_ROWS]
        return {"done": min(self.done, self.total), "total": self.total, "save": save}

    def _say(self) -> None:
        self._last = self._clock()
        try:
            self._sink(self.report())
        except Exception:  # noqa: BLE001 - saying how far it got never fails the save
            pass
