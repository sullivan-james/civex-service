"""One thread of the server's, for work that goes on beside requests."""

from __future__ import annotations

import threading

from civex.context import ContextFactory, local_context


class BackgroundThread:
    """A host's thread: started when first needed (`ensure_running`, safe to
    call any time), stopped with the server. `_run` is what it does: it ends
    soon after `_stop` is set, and `_wake` cuts a wait short."""

    name: str

    def __init__(self, make_context: ContextFactory = local_context) -> None:
        # Opens a context on the project this host serves, afresh each time:
        # the one in the current directory for `civex serve`, whichever project
        # a host that serves many hands it.
        self._make_context = make_context
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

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
                target=self._run, daemon=True, name=self.name
            )
            self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None:
            thread.join(2.0)

    def _run(self) -> None:
        raise NotImplementedError
