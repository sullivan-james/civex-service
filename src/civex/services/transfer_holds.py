"""File transfers a person cancelled, kept on this computer until they ask
again.

A cancel holds a file where it is: an upload stops and the file stays here, a
download stops and the file stays on the server. It lasts until the person
sends or fetches that file again (its own Send now or Fetch, opening it,
`civex sync send <hash>`, or sending or fetching the cancelled files as a
whole), which lifts it; a hold on a file that has gone up or come down anyway
is dropped. Stop all holds what is queued at that moment; a file added later
moves as usual.

The holds are this computer's alone (never synced): a small JSON file in the
project's `_civex/` folder.

Reading never waits on a change: `held` is asked at every part of every
transfer, so it takes no file lock and only a short in-memory one. It keeps
what it last read and reads again when the file changed (its modification
time, size, change time and file id, which a rename into place always gives
anew) or was changed so lately that a second change within the same clock
tick could look the same (then it reads every time until the file is a
moment old). A file that cannot be opened right now keeps the last answer;
a missing one is no holds; a broken one is no holds too.

A change is a read, a change and a write under one lock per file within the
process and a lock file across processes (`fcntl`, or `msvcrt` on Windows),
tried without blocking, a little at a time, for a few seconds at most
(`TransferHoldsBusyError` after that: nothing changed, ask again). The write
goes to a temporary file of its own and is renamed into place (tried again
briefly: Windows refuses while a reader has the file open), so a reader sees
the old list or the new one, never half of one. A broken file is kept aside
(`.broken`) rather than written over; one that cannot be read at all is not
written over (the change fails).

`TransferGate` is the one place that honours them (`cancelled`)."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from civex.domain.exceptions import TransferHoldsBusyError

log = logging.getLogger(__name__)

UP = "up"
DOWN = "down"
DIRECTIONS = (UP, DOWN)
FILE_NAME = "cancelled_transfers.json"


def _empty() -> dict[str, frozenset[str]]:
    return {d: frozenset() for d in DIRECTIONS}


LOCK_WAIT_SECONDS = 5.0  # a change waits this long for another to finish
REPLACE_TRIES = 10  # a rename into place refused (Windows): tried again
RECENT_NS = 2_000_000_000  # changed this lately: not told apart by its stat
_WINDOWS = os.name == "nt"


@dataclass
class _Shared:
    """One file's holds, as this process last read them, and its locks: a
    short one for what was read, one held by a change for all of it."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    changing: threading.Lock = field(default_factory=threading.Lock)
    seen: tuple[int, ...] | None = None
    held: dict[str, frozenset[str]] = field(default_factory=_empty)


_registry_lock = threading.Lock()
_registry: dict[Path, _Shared] = {}


def _shared(path: Path) -> _Shared:
    key = path.resolve()
    with _registry_lock:
        if key not in _registry:
            _registry[key] = _Shared()
        return _registry[key]


class TransferHolds:
    """The cancelled uploads (`up`) and downloads (`down`) of one project.
    Cheap to make: every one for the same folder shares what was read."""

    def __init__(self, civex_dir: Path) -> None:
        self._path = Path(civex_dir) / FILE_NAME
        self._state = _shared(self._path)

    def held(self, direction: str) -> frozenset[str]:
        """The files cancelled that way, as the file says now. Never waits
        for a change made elsewhere."""
        _check(direction)
        return self._current()[direction]

    def hold(self, direction: str, shas: Iterable[str]) -> int:
        """Cancel these files' transfers that way; how many were new."""
        _check(direction)
        new = {s for s in shas if s}
        if not new:
            return 0
        with self._changing() as held:
            before = held[direction]
            held[direction] = before | new
            return len(held[direction]) - len(before)

    def release(self, direction: str, shas: Iterable[str] | None = None) -> int:
        """Lift these holds (every one that way, with None); how many."""
        _check(direction)
        listed = None if shas is None else set(shas)
        now = self.held(direction)
        if not (now if listed is None else listed & now):
            return 0  # nothing to lift: no lock, no write
        with self._changing() as held:
            before = held[direction]
            held[direction] = frozenset() if listed is None else before - listed
            return len(before) - len(held[direction])

    # -- reading -----------------------------------------------------------------

    def _current(self) -> dict[str, frozenset[str]]:
        state = self._state
        try:
            st = os.stat(self._path)
        except FileNotFoundError:
            with state.lock:
                state.seen, state.held = None, _empty()
                return state.held
        except OSError:
            with state.lock:
                return state.held  # not to be looked at now: the last answer
        key = (st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_ino)
        recent = time.time_ns() - max(st.st_mtime_ns, st.st_ctime_ns) < RECENT_NS
        with state.lock:
            if key == state.seen and not recent:
                return state.held
        try:
            text = self._path.read_text("utf-8")  # opened, read and closed
        except FileNotFoundError:
            text = None
        except OSError as e:  # being renamed into place (Windows), say
            log.debug("Cancelled transfers not read just now (%s)", e)
            with state.lock:
                return state.held
        held = _empty() if text is None else _parse(text)
        if held is None:
            log.warning("Cancelled transfers could not be read: none held")
            held = _empty()
        with state.lock:
            state.seen, state.held = key, held
            return held

    # -- changing ----------------------------------------------------------------

    @contextlib.contextmanager
    def _changing(self) -> Iterator[dict[str, frozenset[str]]]:
        """The holds as the file says now, to change; written back (whole,
        atomically) if they changed. Under this process's lock for the file
        and the lock file; readers are not held up."""
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        if not self._state.changing.acquire(timeout=LOCK_WAIT_SECONDS):
            raise TransferHoldsBusyError(_BUSY)
        try:
            with _file_lock(self._path, deadline):
                before = self._read_to_change()
                held = dict(before)
                yield held
                if held != before:
                    self._write(held)
        finally:
            self._state.changing.release()

    def _read_to_change(self) -> dict[str, frozenset[str]]:
        try:
            text = self._path.read_text("utf-8")
        except FileNotFoundError:
            return _empty()
        # Any other failure to read is raised: not read, not written over.
        held = _parse(text)
        if held is None:  # broken: kept aside, not written over
            log.warning("Cancelled transfers could not be read: kept aside")
            with contextlib.suppress(OSError):
                _replace(self._path, self._path.with_suffix(".broken"))
            return _empty()
        return held

    def _write(self, held: dict[str, frozenset[str]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            prefix=f".{FILE_NAME}.", suffix=".tmp", dir=self._path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({d: sorted(held[d]) for d in DIRECTIONS}, f)
                f.flush()
                os.fsync(f.fileno())
            _replace(tmp, self._path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        with self._state.lock:
            self._state.seen, self._state.held = None, dict(held)


_BUSY = "The cancelled transfers are being changed elsewhere; try again."


def _parse(text: str) -> dict[str, frozenset[str]] | None:
    try:
        data = json.loads(text)
        return {
            d: frozenset(str(s) for s in data.get(d, []) if isinstance(s, str))
            for d in DIRECTIONS
        }
    except (ValueError, AttributeError):
        return None


def _replace(src: str | Path, dst: Path) -> None:
    """Rename into place, tried again briefly while it is refused (on
    Windows, while another process has the file open)."""
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise TransferHoldsBusyError(_BUSY) from None
            time.sleep(0.01 * (attempt + 1))


@contextlib.contextmanager
def _file_lock(path: Path, deadline: float) -> Iterator[None]:
    """Hold the lock file beside `path` for the whole change: tried without
    blocking, a little at a time, until `deadline`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "a+b") as f:
        while not _try_lock(f):
            if time.monotonic() >= deadline:
                raise TransferHoldsBusyError(_BUSY)
            time.sleep(0.01)
        try:
            yield
        finally:
            _unlock(f)


def _try_lock(f: Any) -> bool:
    if _WINDOWS:
        import msvcrt

        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined,unused-ignore]
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock(f: Any) -> None:
    if _WINDOWS:
        import msvcrt

        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined,unused-ignore]
        return
    import fcntl

    fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _check(direction: str) -> None:
    if direction not in DIRECTIONS:
        raise ValueError(f"A transfer goes up or down (got '{direction}')")
