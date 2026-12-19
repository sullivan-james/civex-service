"""Whether a file transfer is still wanted: the one check every transfer of a
file's bytes makes at each part boundary (each part of an upload, each chunk
or range of a download, each file of a copy or a move).

A transfer is no longer wanted when

- it is **halted**: something beside it failed, or the place it goes changed
  (asked every time, never remembered);
- it is **stopping**: the whole run ends (a shutdown, a pause, a person
  cancelling a move, the authority cleared); once yes, always yes; or
- **this file** is no longer to move: a person cancelled it (`cancelled`,
  the holds of `transfer_holds`), its fields are set to stay on the devices
  that have it, or its collection's files are now fetched only when opened
  (`judge`).

The answer is worked out from the state as it is now, not from an event: a
setting can arrive by sync from another device in the middle of an upload,
and the transfer still stops at its next part. Working it out costs a query,
so it is done at most every `every` seconds, and only on the thread that made
the gate (`judge` may read the database, whose session belongs to that
thread); every other thread reads the last answer, which the owning thread
refreshes while it waits (`refresh`). `should_stop` is asked on any thread.

Stopping a transfer never removes a stored file: what arrived of it stays
where it was (parts with the authority, ranges in the incoming folder) for the
next try, or until the clean-up that removes unfinished uploads.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Protocol

# The reasons a gate gives (a file's own reason comes from `judge`).
HALTED = "halted"
STOPPING = "stopping"
CANCELLED = "cancelled"

Judge = Callable[[list[str]], Mapping[str, str]]
log = logging.getLogger(__name__)


class Stop(Protocol):
    """What a download asks between chunks: a `threading.Event`, or one
    file's `FileStop`."""

    def is_set(self) -> bool: ...


class TransferGate:
    """The one answer to "is this file's transfer still wanted?" (`why_not`).

    `should_stop()`: the whole run ends (asked at most every `every` seconds,
    and once true, always true). `halted()`: an instant reason to end every
    transfer now that may be lifted (asked every time). `judge(shas)`: of
    these files, those no longer to move, each with why (asked on the owning
    thread only). `cancelled()`: the files a person cancelled, on any thread
    (cheap: `TransferHolds.held`). A gate with none of them always says yes, so a transfer
    with nothing that could stop it still asks, in the one place."""

    def __init__(
        self,
        *,
        should_stop: Callable[[], bool] | None = None,
        halted: Callable[[], bool] | None = None,
        judge: Judge | None = None,
        cancelled: Callable[[], Collection[str]] | None = None,
        every: float = 0.5,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._should_stop = should_stop
        self._halted = halted
        self._judge = judge
        self._cancelled = cancelled
        self._every = every
        self._clock = clock
        self._owner = threading.get_ident()
        self._lock = threading.Lock()
        self._stopped = False
        self._stop_asked = -float("inf")
        self._judged = -float("inf")
        # The files under way (asked about since they began), and the last
        # answer about them.
        self._watched: set[str] = set()
        self._known: set[str] = set()  # judged by the last answer
        # The last page judged before it began (`judge`): not asked about
        # again at its first part. Only the last, so it stays page-sized.
        self._page: set[str] = set()
        self._unwanted: dict[str, str] = {}

    # -- the check ----------------------------------------------------------

    def why_not(self, sha: str) -> str | None:
        """Why the transfer of `sha` is no longer wanted, or None to carry on.
        Asked at every part boundary, on any thread."""
        if self._halted is not None and self._halted():
            return HALTED
        if self.stopping():
            return STOPPING
        return self.unwanted(sha)

    def wanted(self, sha: str) -> bool:
        return self.why_not(sha) is None

    def unwanted(self, sha: str) -> str | None:
        """This file's own reason not to move (not the run's), from the last
        answer: refreshed first, on the owning thread, when it is stale or
        does not cover this file yet (another thread has to wait for the
        owning one to refresh). A cancel is read each time."""
        if self._cancelled is not None and sha in self._cancelled():
            return CANCELLED
        if self._judge is None:
            return None
        with self._lock:
            self._watched.add(sha)
            new = sha not in self._known and sha not in self._page
        if threading.get_ident() == self._owner:
            self.refresh(force=new)  # a file not judged yet is judged now
        with self._lock:
            return self._unwanted.get(sha)

    def stopping(self, fresh: bool = False) -> bool:
        """Whether the whole run ends: `should_stop`, asked at most every
        `every` seconds (unless `fresh`); once yes, always yes."""
        if self._should_stop is None or self._stopped:
            return self._stopped
        now = self._clock()
        with self._lock:
            due = fresh or now - self._stop_asked >= self._every
            if due:
                self._stop_asked = now
        if due:
            try:
                stop = bool(self._should_stop())
            except Exception:  # noqa: BLE001 - a check failing is no stop
                stop = False
            if stop:
                self._stopped = True
        return self._stopped

    def stop(self) -> None:
        """End the whole run (a caller stopping it itself)."""
        self._stopped = True

    # -- the files, judged ----------------------------------------------------

    def judge(self, shas: Iterable[str]) -> dict[str, str]:
        """Of these files (about to be queued), those no longer to move, each
        with why: worked out now. On the owning thread only."""
        listed = list(dict.fromkeys(shas))
        if not listed:
            return {}
        held = set(self._cancelled()) if self._cancelled is not None else set()
        out = {sha: CANCELLED for sha in listed if sha in held}
        rest = [sha for sha in listed if sha not in out]
        if self._judge is not None and rest:
            self._own()
            out.update(self._judge(rest))
            with self._lock:  # judged now: not asked again on first sight
                self._page = {sha for sha in rest if sha not in out}
        return out

    def refresh(self, force: bool = False) -> None:
        """Work out again which of the files under way are no longer to move,
        when the last answer is older than `every` (or `force`). Called by the
        owning thread while it waits for others; a no-op on any other."""
        if self._judge is None or threading.get_ident() != self._owner:
            return
        now = self._clock()
        if not force and now - self._judged < self._every:
            return
        self._judged = now
        with self._lock:
            watched = sorted(self._watched)
        if not watched:
            return
        try:
            answer = dict(self._judge(watched))
        except Exception:  # noqa: BLE001 - a failing look stops nothing
            log.warning(
                "Could not check whether %d transfer(s) are still wanted; "
                "they carry on and are checked again shortly",
                len(watched),
                exc_info=True,
            )
            with self._lock:
                self._known = set(watched)  # not asked again until it is due
            return
        with self._lock:
            self._unwanted = answer
            self._known = set(watched)

    def done(self, sha: str) -> None:
        """A transfer is over (arrived, failed, stopped): no longer watched."""
        with self._lock:
            self._watched.discard(sha)
            self._known.discard(sha)
            self._page.discard(sha)
            self._unwanted.pop(sha, None)

    def _own(self) -> None:
        if threading.get_ident() != self._owner:
            raise RuntimeError("A transfer gate judges on the thread that made it")

    # -- the shapes transfers ask in ----------------------------------------

    def checker(self, sha: str) -> Callable[[], bool]:
        """For a loop over parts: True when `sha` is to stop (and from then
        on, as `FileStop`)."""
        return FileStop(self, sha).is_set

    def stop_for(self, sha: str, also: Stop | None = None) -> FileStop:
        """For a download that asks `stop.is_set()` between chunks: set when
        `sha` is to stop, or when the run's own stop (`also`) is."""
        return FileStop(self, sha, also)


class FileStop:
    """One file's stop for one attempt, asked like a `threading.Event`. Once
    set it stays set: a cancel lifted while the attempt runs does not make
    what was cut short look whole (try again for the rest)."""

    def __init__(self, gate: TransferGate, sha: str, also: Stop | None = None) -> None:
        self._gate = gate
        self._sha = sha
        self._also = also
        self._set = False

    def is_set(self) -> bool:
        if not self._set and (
            (self._also is not None and self._also.is_set())
            or self._gate.why_not(self._sha) is not None
        ):
            self._set = True
        return self._set


def open_gate() -> TransferGate:
    """A gate that always says yes (nothing can stop what is behind it): the
    default of a transfer begun with no gate, so it still asks in the one
    place."""
    return TransferGate()
