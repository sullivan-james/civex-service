"""civex's own steps: each a folder with its `step.yaml` (what it gets, gives
and takes as `config`: the one place that is said) and a function here.

They are run like any step, by `run_tasks` with a task document
(`workflows.contract`), but in this process (`InProcess`) and never by a host's
runner: Records reads the project live, and Save queues what the run saves when
it ends (`workflows.pending`).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from civex.domain.crosswalk.frictionless import Port
from civex.domain.exceptions import CivexError
from civex.workflows import ports
from civex.workflows.contract import CONFIG, FAILED, SUCCESS, Desk, TaskResult, stage
from civex.workflows.interface import BUILTIN_PREFIX, builtin

if TYPE_CHECKING:
    from civex.workflows.workflow_context import WorkflowContext


@dataclass
class Call:
    """One built-in step being run: `config` with its defaults filled in, and
    the ports it gets by slot. Files are named, not copied: `path(sha256)` is
    one's bytes."""

    step: str
    config: dict[str, Any]
    ctx: WorkflowContext
    work: Path
    path: Callable[[str], Path]
    slots: set[str]  # those it was given a port for, even an empty one
    _inputs: list[dict[str, Any]]
    said: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def files(self, slot: str) -> dict[str, str] | None:
        """The files of a folder it gets, path in the folder -> sha256."""
        prefix = f"in/{slot}/"
        found = {
            i["path"][len(prefix) :]: i["sha256"]
            for i in self._inputs
            if i["path"].startswith(prefix)
        }
        return found or None

    def table(self, slot: str) -> Path | None:
        """The csv of a table it gets, kept until the run ends."""
        rel = f"in/{slot}.csv"
        sha = next((i["sha256"] for i in self._inputs if i["path"] == rel), None)
        return None if sha is None else self.path(sha)

    def types(self, slot: str) -> dict[str, str]:
        """That table's columns and their types."""
        return ports.read_types(self.work / "in" / f"{slot}.csv")

    def value(self, slot: str) -> str | None:
        path = self.work / "in" / f"{slot}.txt"
        return ports.read_value(path) if path.is_file() else None

    @property
    def out(self) -> Path:
        return self.work / "out"


def with_defaults(name: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """`config` of the built-in `name`, each setting left out as its default
    (None when it has none)."""
    known = (builtin(name).config or {}).get("properties") or {}
    return {**{k: v.get("default") for k, v in known.items()}, **config}


def _steps() -> dict[str, Callable[[Call], dict[str, Port]]]:
    from civex.workflows.builtins import records, save, table, value_from_filename

    return {
        "records": records.step,
        "save": save.step,
        "table": table.step,
        "value_from_filename": value_from_filename.step,
    }


class InProcess:
    """The `StepRunner` of civex's own steps, for the run of `ctx`."""

    def __init__(self, ctx: WorkflowContext) -> None:
        self._ctx = ctx

    def run_tasks(self, docs: list[dict[str, Any]], desk: Desk) -> list[TaskResult]:
        return [self._run(doc, desk) for doc in docs]

    def _run(self, doc: dict[str, Any], desk: Desk) -> TaskResult:
        work, name = desk.folder(doc), doc["uses"][len(BUILTIN_PREFIX) :]
        started = time.monotonic()
        # A table, a value and the config are read where any step finds them;
        # a folder's files stay where they are kept.
        near = [i for i in doc["inputs"] if i["path"].count("/") == 1]
        stage({**doc, "inputs": near}, desk.file, work)
        result = TaskResult(id=doc["id"], status=SUCCESS)
        given = work / CONFIG
        config = json.loads(given.read_text("utf-8")) if given.is_file() else {}
        call = Call(
            doc["step"],
            with_defaults(name, config),
            self._ctx,
            work,
            desk.file,
            set(doc["gets"]),
            doc["inputs"],
        )
        try:
            result.ports = _steps()[name](call)
        except (CivexError, ValueError, ImportError) as e:
            result.status, result.error = FAILED, str(e) or type(e).__name__
            kind = getattr(e, "kind", None)
            result.kind = kind if isinstance(kind, str) else None
        result.log, result.warnings = call.said, call.warnings
        result.seconds = time.monotonic() - started
        return result
