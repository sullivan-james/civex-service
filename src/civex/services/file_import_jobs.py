"""Running file imports in the background, for the HTTP API.

A scan, a check or a run can take minutes to days, so the server does each
on a thread with a context of its own (`ContextFactory`) and the app polls
for progress. The CLI doesn't use this: it calls `FileImportService` in the
foreground. Both share the service, and a run's durable state is its run
folder (`file_import_runs`), so a run started by one is seen and carried on by
the other.

Each job's stop is a `TransferGate` made on its own thread, the one answer
every transfer gives to "is this still wanted?": `stop(job_id)` stops it at
the next chunk. Jobs live in memory; a run whose server stopped is "stopped"
in its run folder the next time it is looked at, and carries on from there.
Only one run (or decision) at a time, so two never write the same records.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from civex.context import AppContext, ContextFactory
from civex.domain.exceptions import ValidationError
from civex.services.transfer_gate import TransferGate

log = logging.getLogger(__name__)

#: Finished jobs kept so a page that polls late still sees the outcome.
KEEP = 20

SCAN, CHECK, RUN, DECIDE = "scan", "check", "run", "decide"
PREVIEW = "preview"  # only one a project: another stops it
# A tracked drive looked over, picked by hand, or a folder stopped being
# tracked (`tracked_drives` router): each writes what Civex knows of the drive.
CHECK_DRIVE, PICK_DRIVE, UNTRACK = "check_drive", "pick_drive", "untrack"
ACCEPT = "accept_changes"
WRITES = (RUN, DECIDE, CHECK_DRIVE, PICK_DRIVE, UNTRACK, ACCEPT)
BUSY = "Files are being brought in already. Wait for that, or stop it."


@dataclass
class ImportJob:
    id: str
    kind: str
    project: str  # the project's folder: jobs of another project are not its
    run_id: str | None = None
    status: str = "running"  # running | done | failed | stopped
    progress: Any = None
    result: Any = None
    error: str | None = None
    stop_asked: threading.Event = field(default_factory=threading.Event)
    gate: TransferGate | None = None


Work = Callable[[AppContext, Callable[[], bool], Callable[[Any], None]], Any]


class FileImportJobs:
    def __init__(self) -> None:
        self._jobs: dict[str, ImportJob] = {}
        self._lock = threading.Lock()

    def start(
        self,
        kind: str,
        project: str,
        make_context: ContextFactory,
        work: Work,
        run_id: str | None = None,
    ) -> ImportJob:
        """Do `work(ctx, should_stop, progress)` on a thread."""
        job = ImportJob(
            id=uuid.uuid4().hex[:12], kind=kind, project=project, run_id=run_id
        )
        with self._lock:
            if kind in WRITES and any(
                j.status == "running" and j.kind in WRITES and j.project == project
                for j in self._jobs.values()
            ):
                raise ValidationError(BUSY)
            self._jobs[job.id] = job
            done = [k for k, j in self._jobs.items() if j.status != "running"]
            for old in done[:-KEEP]:
                del self._jobs[old]
        threading.Thread(
            target=self._run,
            args=(job, make_context, work),
            daemon=True,
            name=f"file-import-{kind}-{job.id}",
        ).start()
        return job

    def _run(self, job: ImportJob, make_context: ContextFactory, work: Work) -> None:
        job.gate = TransferGate()  # made on the thread that asks it

        def should_stop() -> bool:
            if job.stop_asked.is_set():
                assert job.gate is not None
                job.gate.stop()
            assert job.gate is not None
            return job.gate.stopping()

        def progress(value: Any) -> None:
            job.progress = value

        ctx: AppContext | None = None
        try:
            ctx = make_context()
            job.result = work(ctx, should_stop, progress)
            status = getattr(job.result, "status", None)
            job.status = "stopped" if job.stop_asked.is_set() else "done"
            if status in ("stopped", "failed"):
                job.status = status
                job.error = getattr(job.result, "error", None)
        except Exception as e:  # anything: said to the page, not raised
            job.status = "failed"
            job.error = str(e).splitlines()[0] if str(e) else type(e).__name__
            if not isinstance(e, ValidationError):
                log.exception("file import job %s failed", job.id)
        finally:
            if ctx is not None:
                ctx.close()

    def get(self, job_id: str, project: str) -> ImportJob | None:
        job = self._jobs.get(job_id)
        return job if job is not None and job.project == project else None

    def running(self, project: str) -> list[ImportJob]:
        return [
            j
            for j in list(self._jobs.values())
            if j.project == project and j.status == "running"
        ]

    def stop(self, job_id: str, project: str) -> bool:
        job = self.get(job_id, project)
        if job is None or job.status != "running":
            return False
        job.stop_asked.set()
        return True


jobs = FileImportJobs()
