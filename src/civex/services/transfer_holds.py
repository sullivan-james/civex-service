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
project's `_civex/` folder. Every change is a read, a change and a write under
one lock that holds across threads (one per file, whatever object asks) and
across processes (a lock file, `fcntl` or `msvcrt`); the write goes to a
temporary file of its own and is renamed into place, so a reader sees the old
list or the new one, never half of one. A missing file is no holds; one that
cannot be read is no holds too, and is kept aside (`.broken`) rather than
written over (one that cannot be opened at all is not written over: the
change fails). What was read is kept for the process, read again only when the
file changed (its modification time and size): asking at every part costs a
`stat`.

`TransferGate` is the one place that honours them (`cancelled`)."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

UP = "up"
DOWN = "down"
DIRECTIONS = (UP, DOWN)
FILE_NAME = "cancelled_transfers.json"


def _empty() -> dict[str, frozenset[str]]:
    return {d: frozenset() for d in DIRECTIONS}


@dataclass
class _Shared:
    """One file's holds, as this process last read them, and its lock."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    seen: tuple[int, int] | None = None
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
        """The files cancelled that way, as the file says now."""
        _check(direction)
        with self._state.lock:
            self._reload()
            return self._state.held[direction]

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
        if not (
            self.held(direction) if listed is None else listed & self.held(direction)
        ):
            return 0  # nothing to lift: no lock, no write
        with self._changing() as held:
            before = held[direction]
            held[direction] = frozenset() if listed is None else before - listed
            return len(before) - len(held[direction])

    # -- the file ----------------------------------------------------------------

    @contextlib.contextmanager
    def _changing(self) -> Iterator[dict[str, frozenset[str]]]:
        """The holds as the file says now, to change; written back (whole,
        atomically) if they changed. Under the thread and the process lock."""
        with self._state.lock, _file_lock(self._path):
            self._state.seen = None  # another process may have written
            self._reload(keep_broken=True)
            held = dict(self._state.held)
            yield held
            if held != self._state.held:
                self._write(held)

    def _reload(self, keep_broken: bool = False) -> None:
        state = self._state
        try:
            st = self._path.stat()
        except OSError:
            state.seen, state.held = None, _empty()
            return
        seen = (st.st_mtime_ns, st.st_size)
        if seen == state.seen:
            return
        try:
            text = self._path.read_text("utf-8")
        except OSError as e:
            if keep_broken:
                raise  # not read: not written over either
            log.warning("Cancelled transfers could not be read (%s): none held", e)
            state.seen, state.held = None, _empty()
            return
        try:
            data = json.loads(text)
            state.held = {
                d: frozenset(str(s) for s in data.get(d, []) if isinstance(s, str))
                for d in DIRECTIONS
            }
        except (ValueError, AttributeError) as e:
            log.warning("Cancelled transfers could not be read (%s): none held", e)
            state.held = _empty()
            if keep_broken:  # about to be written: what was there is kept aside
                with contextlib.suppress(OSError):
                    os.replace(self._path, self._path.with_suffix(".broken"))
                state.seen = None
                return
        state.seen = seen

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
            os.replace(tmp, self._path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        self._state.held = dict(held)
        try:
            st = self._path.stat()
            self._state.seen = (st.st_mtime_ns, st.st_size)
        except OSError:
            self._state.seen = None


@contextlib.contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """Hold the lock file beside `path` (blocking) for the whole change."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "a+b") as f:
        if os.name == "nt":  # pragma: no cover - Windows only
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # type: ignore[attr-defined]
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _check(direction: str) -> None:
    if direction not in DIRECTIONS:
        raise ValueError(f"A transfer goes up or down (got '{direction}')")
