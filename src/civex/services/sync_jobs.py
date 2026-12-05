"""The server's host for background sync: one thread running a SyncWorker, the
handle the API uses to ask it to sync now, and connecting to an authority, which
can take a long time (copying a project), on a thread of its own.

How far a long step has got is kept here, in memory, for the app to show: it is
a notice about work going on in this process, not state anyone needs after a
restart (an interrupted copy is simply begun again)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from civex.config import Config, load_config
from civex.context import AppContext, build_local_context
from civex.domain.sync import LoginStarted, SyncError, SyncProgress, plain_failure
from civex.services.sync_worker import STOP_WAIT_SECONDS, SyncWorker

log = logging.getLogger(__name__)


class SyncJobs:
    def __init__(
        self,
        load_config: Callable[[], Config] = load_config,
        open_context: Callable[[Config], AppContext] = build_local_context,
    ) -> None:
        # The project this host syncs for, read afresh each time (the remote
        # may be set or cleared while the server runs), and how a context on
        # it is opened: the cwd project for `civex serve`.
        self._load_config = load_config
        self._open_context = open_context
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._connecting: threading.Thread | None = None
        # Set to stop the connect running now; a new one gets its own, so a
        # cancelled connect that is still ending knows it is not current.
        self._cancel = threading.Event()
        self._begin()

    def _begin(self) -> None:
        """A fresh start, for the project served from now on: a new worker and
        stop signal, and nothing shown that was about the one before. The
        desktop app serves one project after another in one process (the
        server stops and another starts), and everything here outlives a
        server: kept, the last project's progress, last result and errors
        were shown as the next one's. A thread still finishing for the one
        before (a page of history, a file, a copy) keeps its own stop signal,
        already set, and what it says afterwards is dropped (`_run`)."""
        run = object()
        self._run = run
        self._stop = threading.Event()
        # The copy started by `start_connect`, while it runs.
        self.copy_progress: SyncProgress | None = None
        # The history from before joining, while the worker fetches it.
        self.history_progress: SyncProgress | None = None
        # Files going up or coming down, beside syncing.
        self.files_progress: SyncProgress | None = None
        # Why the last connect that ran here failed, until another starts, in a
        # person's words, and the technical text behind it.
        self.connect_error: str | None = None
        self.connect_error_detail: str | None = None
        # What kind of failure, for the app to act on: `no_access` when the
        # authority refused this computer (or hides what it has from it).
        self.connect_error_kind: str | None = None
        # The request to join a person must approve, while the connect waits,
        # and the address it is joining.
        self.awaiting: LoginStarted | None = None
        self.connecting_to: str | None = None
        self.worker = SyncWorker(
            self._load_config,
            self._open_context,
            on_progress=lambda p: self._history(run, p),
            on_files=lambda p: self._files(run, p),
        )

    @property
    def progress(self) -> SyncProgress | None:
        """What to show for syncing: a copy going on first, else history
        arriving. Files moving are shown apart (`files_progress`). Never
        history while a copy runs: the app says the project is ready to use
        during history, and it is not until the copy is done."""
        if self.copy_progress is not None or self.connecting:
            return self.copy_progress
        return self.history_progress

    @property
    def connecting(self) -> bool:
        """A connect is running (a cancelled one too, until it has ended and
        cleared the remote it set: till then the project is not connected)."""
        thread = self._connecting
        return thread is not None and thread.is_alive()

    def _history(self, run: object, progress: SyncProgress | None) -> None:
        if run is self._run:
            self.history_progress = progress

    def _files(self, run: object, progress: SyncProgress | None) -> None:
        if run is self._run:
            self.files_progress = progress

    def ensure_worker(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self.worker.run,
                args=(self._stop,),
                daemon=True,
                name="sync-worker",
            )
            self._thread.start()

    def shutdown(self) -> None:
        """Stop syncing, and forget the project: the next `ensure_worker`
        starts afresh (in the desktop app, for another project). A copy under
        way carries on into its own project, untouched, until it ends; it is
        no longer shown, and a connect may start for the next project."""
        with self._lock:
            stop, worker, thread = self._stop, self.worker, self._thread
        # In this order: stop taking new work (the event, which every transfer
        # asks between its parts), wait for what is in flight to reach a part
        # boundary, and leave what is unfinished to the next start (the
        # worker logs what that is).
        stop.set()
        worker.wake()
        if thread is not None:
            thread.join(STOP_WAIT_SECONDS + 2.0)
        with self._lock:
            self._thread = None
            self._connecting = None
            self._begin()

    def fetch_now(self, total: int) -> None:
        """Start downloading what this computer keeps (a collection was just
        set to keep its files here): the progress is there at once, before the
        worker has started, so the status bar shows it on the next read."""
        self.ensure_worker()
        self.worker.request_files(total)

    def send_now(self) -> None:
        """Send the files the authority lacks now, beside any sync."""
        self.ensure_worker()
        self.worker.request_send()

    def sync_now(self) -> None:
        self.ensure_worker()
        self.worker.request()

    def start_connect(self, url: str, login: LoginStarted | None = None) -> None:
        """Connect to an authority on a thread of its own (already checked, and
        joined with any invite, by `SyncService.check_connect`), saying how far
        it has got as it goes, then start syncing in the background. With
        `login`, a request to join a person has yet to approve: it waits for
        that first (`GET /remote` shows the code meanwhile)."""
        with self._lock:
            if self.connecting and not self._cancel.is_set():
                return
            ending = self._connecting
        if ending is not None:
            # A cancelled connect still ending: it clears the remote it set, so
            # let it finish first.
            ending.join(30.0)
            if ending.is_alive():
                raise SyncError(
                    "The last connect is still stopping. Try again in a moment."
                )
        with self._lock:
            if self.connecting:
                return
            run = self._run
            cancel = self._cancel = threading.Event()
            self.connect_error = None
            self.connect_error_detail = None
            self.connect_error_kind = None
            self.copy_progress = None
            self.awaiting = login
            self.connecting_to = url
            self._connecting = threading.Thread(
                target=self._connect,
                args=(url, login, run, cancel),
                daemon=True,
                name="sync-connect",
            )
            self._connecting.start()

    def _connect(
        self,
        url: str,
        login: LoginStarted | None = None,
        run: object | None = None,
        cancel: threading.Event | None = None,
    ) -> None:
        # Which project's run this connect belongs to: what it says after a
        # switch is not shown, and it starts no other project's worker.
        run = self._run if run is None else run
        cancel = threading.Event() if cancel is None else cancel
        ctx = self._open_context(self._load_config())
        try:
            try:
                ctx.sync_svc.connect(
                    url,
                    None,
                    progress=lambda p: self._copied(run, p),
                    login=login,
                    cancel=cancel,
                )
                ctx.commit()
            except Exception as raw:  # noqa: BLE001 - said in the app, not lost
                if not cancel.is_set():
                    self._failed(run, url, raw)
                    return
            if cancel.is_set():
                # Stopped: not a failure, and no remote left half set. What a
                # copy had taken stays; connecting again resumes it.
                log.info("connecting to %s was cancelled", url)
                ctx.sync_svc.disconnect(forget=False)
                ctx.commit()
                return
        finally:
            ctx.close()
            if run is self._run and cancel is self._cancel:
                self.copy_progress = None
                self.awaiting = None
        if run is self._run:  # not another project's worker
            self.sync_now()

    def _failed(self, run: object, url: str, raw: Exception) -> None:
        e = plain_failure(raw)
        log.warning("connecting to %s failed: %s", url, e, exc_info=e is not raw)
        if run is self._run:
            self.connect_error = str(e) or type(raw).__name__
            self.connect_error_detail = e.detail or None
            self.connect_error_kind = (
                "no_access" if not e.retryable and e.status in (401, 403, 404) else None
            )

    def cancel_connect(self, wait: float = 10.0) -> None:
        """Stop the connect running now, if any: the wait for approval ends at
        once, a copy at its next step. Waits up to `wait` seconds for it to end
        (it clears the remote it set); nothing is shown as waiting meanwhile."""
        with self._lock:
            thread = self._connecting
            if thread is None or not thread.is_alive():
                return
            self._cancel.set()
            self.awaiting = None
            self.copy_progress = None
        thread.join(wait)

    def _copied(self, run: object, progress: SyncProgress) -> None:
        if run is self._run:
            self.copy_progress = progress


sync_jobs = SyncJobs()
