"""What the connection is doing that a progress bar alone does not say: waiting
before trying again, a big file being finished on the server, or uploads held
back to leave room for the rest of the connection.

Kept in memory in this process, only for the app to read (`note`); nothing here
decides anything.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from civex.domain.rates import eta_seconds
from civex.services import upload_pacer

_lock = threading.Lock()
_waits: dict[int, tuple[float, str]] = {}  # thread -> (ends at, why)
_working: dict[int, str] = {}  # thread -> what the server is finishing
_clock = time.monotonic


def waiting(seconds: float, why: str) -> None:
    """Told by the wire: this thread waits `seconds` (0: it has stopped)."""
    me = threading.get_ident()
    with _lock:
        if seconds > 0:
            _waits[me] = (_clock() + seconds, why)
        else:
            _waits.pop(me, None)


@contextmanager
def working(what: str) -> Iterator[None]:
    """This thread is waiting for the server to finish something."""
    me = threading.get_ident()
    with _lock:
        _working[me] = what
    try:
        yield
    finally:
        with _lock:
            _working.pop(me, None)


def forget() -> None:
    with _lock:
        _waits.clear()
        _working.clear()


def _wait_words(seconds: float, why: str) -> str:
    return f"waiting {max(1, round(seconds))} s before trying again ({why})"


def note(
    sending: bool, rate: float, bytes_done: int, bytes_total: int | None
) -> str | None:
    """One plain sentence about what is slowing or holding the transfer, or
    None when nothing is. Waits come first (they stop everything), then a big
    file being finished, then the upload limit with the time left."""
    now = _clock()
    with _lock:
        live = [(end - now, why) for end, why in _waits.values() if end > now]
        busy = list(_working.values())
    if live:
        seconds, why = max(live)
        return _wait_words(seconds, why)
    if busy and sending:
        return f"{busy[0]}…"
    pacer = upload_pacer.shared()
    if sending and rate > 0 and pacer.holding():
        left = eta_seconds(rate, bytes_done, bytes_total)
        text = f"Your connection is sending about {_speed(rate)}"
        return f"{text}; about {_span(left)} left" if left else text
    return None


def _speed(rate: float) -> str:
    if rate >= 1024 * 1024:
        return f"{rate / (1024 * 1024):.1f} MB/s"
    return f"{max(rate / 1024, 0.1):.0f} KB/s"


def _span(seconds: float) -> str:
    minutes = round(seconds / 60)
    if seconds < 90:
        return f"{max(round(seconds), 1)} seconds"
    if minutes < 90:
        return f"{minutes} minutes"
    hours = seconds / 3600
    return f"{hours:.1f} hours"
