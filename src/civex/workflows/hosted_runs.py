"""Runs that a host makes itself.

A project whose host offers `features.HOSTED_RUNS` and supplies
`Project.hosted_runs` does not run a workflow in the request that asked for it:
civex hands the ask to the host and shows what the host answers. civex still
owns which records are picked and the Run buttons; the host owns who may run,
where and under what limits, and says no by raising a `ValidationError` (or
`NotAllowedError`) with the reason, which civex shows as it does any refusal.

Pure data in and out, in civex's own terms: a workflow, records, inputs, who
asked, and a run with its status and an optional address to see it at.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

__all__ = ["HostArtifact", "HostRun", "HostRunDetail", "HostedRuns", "RunRequest"]


@dataclass(frozen=True)
class RunRequest:
    """One ask to run a workflow on records."""

    workflow: str
    record_ids: tuple[str, ...]
    inputs: dict[str, Any] = field(default_factory=dict)
    # Who asked, as the project names them (`Project.actor`).
    actor: str | None = None


@dataclass(frozen=True)
class HostRun:
    """A run the host made, as civex shows it."""

    id: str
    workflow: str
    # pending, running, completed, failed or cancelled.
    status: str
    trigger: str = "manual"
    record_count: int = 0
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    # Where to see the run (the host's own page for it), when it has one.
    url: str | None = None
    # Progress, all optional: a host that cannot tell leaves them None and the
    # page shows the status alone. `step` is the id of the step it is on;
    # `done` and `total` count records; `steps_done` and `steps_total` count steps.
    step: str | None = None
    done: int | None = None
    total: int | None = None
    steps_done: int | None = None
    steps_total: int | None = None


@dataclass(frozen=True)
class HostArtifact:
    """A file set a run's jobs kept (`workflows.artifacts`), where the host
    serves it."""

    name: str
    size: int
    # Where to download it (an address the signed-in person's browser can fetch,
    # as the host serves it), as one zip.
    url: str


@dataclass(frozen=True)
class HostRunDetail:
    run: HostRun
    log: list[str] = field(default_factory=list)
    # The run's artifacts, when the host keeps them; None: it has none to show.
    artifacts: list[HostArtifact] | None = None


@runtime_checkable
class HostedRuns(Protocol):
    """What a host supplies as `Project.hosted_runs`."""

    def submit(self, request: RunRequest) -> HostRun:
        """Start the run. Raise `ValidationError`/`NotAllowedError` to refuse."""
        ...

    def list_runs(self, workflow: str | None, limit: int) -> list[HostRun]:
        """The project's runs, newest first."""
        ...

    def get_run(self, run_id: str) -> HostRunDetail | None:
        """One run with its log lines; None when there is no such run."""
        ...
