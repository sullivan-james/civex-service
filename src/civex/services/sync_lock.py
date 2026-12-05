"""One sync at a time per project, across processes.

The server's background sync, `civex sync` in a terminal and a second window
would otherwise push the same changes at once; connecting to another server
takes it too, so no pass against the old one writes after the switch. The lock
is an operating-system lock on a file (`civex/pid_lock.py`): the moment the
process holding it ends, however it ends, it is free.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

from civex.pid_lock import LockBusy, held, owner, pid_lock


class SyncBusy(RuntimeError):
    """Another sync is already running for this project."""


@contextmanager
def sync_lock(
    civex_dir: Path,
    wait: float | None = 0.0,
    *,
    on_wait: Callable[[], None] | None = None,
    stop: Callable[[], bool] | None = None,
) -> Iterator[None]:
    """Hold the project's sync lock, waiting up to `wait` seconds (`None`:
    for as long as it takes) for another sync to finish; `SyncBusy` when it is
    still running after that. `on_wait` is told once, when it has to wait;
    `stop` is asked while waiting, and gives up the wait with `SyncBusy`."""
    path = civex_dir / "sync.lock"
    deadline = None if wait is None else time.monotonic() + wait
    told = False
    with ExitStack() as stack:
        while True:
            try:
                stack.enter_context(pid_lock(path))
                break
            except LockBusy:
                if (deadline is not None and time.monotonic() >= deadline) or (
                    stop is not None and stop()
                ):
                    raise SyncBusy(
                        "Another sync is already running for this project; "
                        "this one was skipped."
                    ) from None
                if not told and on_wait is not None:
                    told = True
                    on_wait()
                time.sleep(0.25)
        yield


def sync_holder(civex_dir: Path) -> int | None:
    """The process id of whatever holds (or last held) the sync lock."""
    return owner(civex_dir / "sync.lock")


def sync_running(civex_dir: Path) -> bool:
    return held(civex_dir / "sync.lock")
