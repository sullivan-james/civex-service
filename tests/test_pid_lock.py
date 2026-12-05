"""The project lock is the operating system's: a holder that is killed frees it
at once, and two holders in one process exclude each other."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from civex.pid_lock import LockBusy, held, owner, pid_lock

_HOLD = """
import os, sys, time
from pathlib import Path
from civex.pid_lock import pid_lock

with pid_lock(Path(sys.argv[1])):
    Path(sys.argv[2]).write_text(str(os.getpid()))  # not the launcher's
    time.sleep(120)
"""


def test_a_killed_holders_lock_is_free(tmp_path: Path) -> None:
    lock, ready = tmp_path / "sync.lock", tmp_path / "ready"
    child = subprocess.Popen([sys.executable, "-c", _HOLD, str(lock), str(ready)])
    try:
        deadline = time.monotonic() + 30
        while not (ready.exists() and ready.read_text()):
            assert child.poll() is None, "the holder did not start"
            assert time.monotonic() < deadline, "the holder never took the lock"
            time.sleep(0.05)
        assert held(lock)
        assert owner(lock) == int(ready.read_text())
        with pytest.raises(LockBusy):
            with pid_lock(lock):
                pass
    finally:
        child.kill()  # SIGKILL: nothing of its own runs to let go
        child.wait()
    assert lock.exists()  # the file stays; only the lock went
    deadline = time.monotonic() + 5  # (Windows lets go a moment after the end)
    while held(lock) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not held(lock)
    with pid_lock(lock):
        assert held(lock)
        assert owner(lock) is not None
    assert not held(lock)


def test_two_holders_in_one_process_exclude_each_other(tmp_path: Path) -> None:
    lock = tmp_path / "sync.lock"
    with pid_lock(lock):
        with pytest.raises(LockBusy):
            with pid_lock(lock):
                pass
        assert held(lock)  # asking does not take it from the holder
    with pid_lock(lock):  # and it is free once let go
        pass


def test_an_old_lock_file_with_a_live_process_id_is_not_held(tmp_path: Path) -> None:
    # What the lock before this one left: a file naming a process. Only the
    # operating system's lock counts now.
    lock = tmp_path / "sync.lock"
    lock.write_text("1")
    assert not held(lock)
    with pid_lock(lock):
        pass
