"""The server's hosts for upkeep of the change history.

`HistoryJobs` converts old history to deltas: one thread, started when the
server starts, that converts a batch, commits, pauses so the project stays
responsive, and stops when nothing is left. How far it has got is kept in
memory for the app to show (what is left is in the database, so a restart just
carries on).

`ThinningJobs` drops the values of record changes older than the retention
setting (`values_days`, a year by default): a minute after the server starts
and then once a day, a chunk per transaction with a pause between."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from civex.context import ContextFactory, local_context

log = logging.getLogger(__name__)

# Between batches: a write holds SQLite for its length, so short batches with a
# breath between them keep edits made meanwhile from waiting.
PAUSE_SECONDS = 0.2


@dataclass
class CompactionProgress:
    done: int  # entries looked at since it started
    total: int  # what was left when it started
    converted: int
    kept: int


class HistoryJobs:
    def __init__(self, make_context: ContextFactory = local_context) -> None:
        # Opens a context on the project this host serves: the one in the
        # current directory for `civex serve`, whichever project a host that
        # serves many hands it.
        self._make_context = make_context
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.progress: CompactionProgress | None = None
        self.error: str | None = None

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def ensure_running(self) -> None:
        with self._lock:
            if self.running:
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="history-compaction"
            )
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(2.0)

    def _run(self) -> None:
        try:
            ctx = self._make_context()
        except Exception as e:  # noqa: BLE001 - no project to convert: nothing to do
            log.debug("history conversion not started: %s", e)
            return
        try:
            total = ctx.compaction_svc.remaining()
            if total == 0:
                return
            log.info("converting %d history entries to deltas", total)
            self.progress = CompactionProgress(0, total, 0, 0)
            while not self._stop.is_set():
                step = ctx.compaction_svc.step()
                ctx.commit()
                p = self.progress
                p.converted += step.converted
                p.kept += step.kept
                p.done = p.total - step.remaining
                if step.remaining == 0 or step.converted + step.kept == 0:
                    break
                self._stop.wait(PAUSE_SECONDS)
            log.info(
                "history conversion: %d converted, %d kept whole",
                self.progress.converted,
                self.progress.kept,
            )
        except Exception as e:  # noqa: BLE001 - said in the app; tried again next start
            log.warning("history conversion stopped: %s", e)
            self.error = str(e)
        finally:
            ctx.close()
            self.progress = None


history_jobs = HistoryJobs()


# After the server starts (so starting stays quick), then between passes.
THIN_FIRST_DELAY_SECONDS = 60.0
THIN_EVERY_SECONDS = 24 * 3600.0


class ThinningJobs:
    def __init__(self, make_context: ContextFactory = local_context) -> None:
        self._make_context = make_context
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_thinned: int | None = None  # entries, in the last pass
        self.error: str | None = None

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def ensure_running(self) -> None:
        with self._lock:
            if self.running:
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, daemon=True, name="history-thinning"
            )
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(2.0)

    def _loop(self) -> None:
        wait = THIN_FIRST_DELAY_SECONDS
        while not self._stop.wait(wait):
            self.run_once()
            wait = THIN_EVERY_SECONDS

    def run_once(self) -> int:
        """One pass: every chunk the settings call for, each committed."""
        try:
            ctx = self._make_context()
        except Exception as e:  # noqa: BLE001 - no project: nothing to do
            log.debug("history thinning not started: %s", e)
            return 0
        total = 0
        try:
            for done in ctx.retention_svc.thin_values():
                ctx.commit()
                total += done
                if self._stop.wait(PAUSE_SECONDS):
                    break
            if total:
                log.info("history: values of %d old changes dropped", total)
            self.last_thinned, self.error = total, None
        except Exception as e:  # noqa: BLE001 - tried again at the next pass
            log.warning("history thinning stopped: %s", e)
            self.error = str(e)
        finally:
            ctx.close()
        return total


thinning_jobs = ThinningJobs()
