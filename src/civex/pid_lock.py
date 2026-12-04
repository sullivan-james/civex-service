"""A lock across processes and threads that a crash can never leave stuck.

It is an operating-system lock on a file (`flock` on Linux and macOS,
`msvcrt.locking` on Windows), taken on a descriptor opened for each holder: the
kernel releases it the moment the holder's process ends, however it ends, and
two threads of one process exclude each other as two processes do. The file
stays where it is (removing it would let two holders lock different files); it
carries the holder's process id only to say who has it (`owner`)."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# How long a holder keeps trying before it calls the lock busy: someone asking
# `held` takes the lock for an instant, and must not make a holder fail.
_PROBE_GRACE_SECONDS = 0.05
# Windows locks a byte range, and a locked range can't be read by others: the
# lock sits far past the process id written at the start.
_WIN_LOCK_OFFSET = 1 << 20


class LockBusy(RuntimeError):
    """Another holder (a process, or a thread of this one) has the lock."""


if sys.platform == "win32":  # pragma: no cover - exercised on Windows only
    import msvcrt

    def _try_lock(fd: int) -> bool:
        os.lseek(fd, _WIN_LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(fd: int) -> None:
        os.lseek(fd, _WIN_LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass

else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _open(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    return os.open(path, os.O_RDWR | os.O_CREAT, 0o644)


def owner(path: Path) -> int | None:
    """The process id the current (or last) holder wrote, to name it."""
    try:
        return int(path.read_text().strip() or "x")
    except (OSError, ValueError):
        return None


def held(path: Path) -> bool:
    """Whether someone holds the lock at `path` now."""
    if not path.exists():
        return False
    fd = _open(path)
    try:
        if not _try_lock(fd):
            return True
        _unlock(fd)
        return False
    finally:
        os.close(fd)


@contextmanager
def pid_lock(path: Path) -> Iterator[None]:
    """Hold the lock at `path`, or raise `LockBusy`."""
    fd = _open(path)
    try:
        deadline = time.monotonic() + _PROBE_GRACE_SECONDS
        while not _try_lock(fd):
            if time.monotonic() >= deadline:
                raise LockBusy(str(path))
            time.sleep(0.005)
        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, str(os.getpid()).encode())
        except OSError:  # only a name for messages: the lock is what counts
            pass
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)
