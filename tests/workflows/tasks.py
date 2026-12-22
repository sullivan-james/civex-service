"""A step runner for tests: what a host's looks like, with no process."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from civex.workflows.contract import Desk, TaskResult, stage


class FakeRunner:
    """Stages each task as any runner does and lets `play(doc, work)` be the
    step: it may write `work/out`, and answer a `TaskResult` of its own."""

    def __init__(self, play: Callable[[dict[str, Any], Path], Any] | None = None):
        self.play = play
        self.docs: list[dict[str, Any]] = []

    @property
    def ran(self) -> list[str]:
        return [d["step"] for d in self.docs]

    def run_tasks(self, docs: list[dict[str, Any]], desk: Desk) -> list[TaskResult]:
        out = []
        for doc in docs:
            self.docs.append(doc)
            work = desk.folder(doc)
            stage(doc, desk.file, work)
            said = self.play(doc, work) if self.play else None
            out.append(said or TaskResult(id=doc["id"], status="success"))
        return out
