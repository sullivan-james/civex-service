"""How many bytes a transfer has moved, how fast, and how long the rest takes:
the one place that works it out, for everything a person watches (files going
up or down, a copy, a sync, a move between drives).

A `Meter` is told of bytes as they cross the line, never as they are copied
about on this computer afterwards. The speed is over the last `RATE_WINDOW`
seconds, not since the start, so it follows the real pace, and it is worked out
when it is asked for, so it falls to nothing when nothing moves.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

RATE_WINDOW = 15.0  # seconds of history the speed is averaged over
MIN_SPAN = 0.5  # less than this says nothing about a speed yet


class _Window:
    def __init__(self) -> None:
        self._points: deque[tuple[float, int]] = deque()

    def add(self, now: float, moved: int) -> float:
        """Record `moved` bytes so far at `now`; returns bytes per second (0
        when it can't be said yet)."""
        points = self._points
        points.append((now, moved))
        # The last point from before the window stays, so a gap with nothing
        # in it counts as time gone by.
        while len(points) > 2 and now - points[1][0] >= RATE_WINDOW:
            points.popleft()
        t0, b0 = points[0]
        return max((moved - b0) / (now - t0), 0.0) if now - t0 >= MIN_SPAN else 0.0


class Meter:
    """Safe from any thread. `done` is what a bar shows: files settled, at
    their real size, and what has arrived of those under way. The speed is of
    the bytes that moved, whatever a file found part-way adds to `done`."""

    def __init__(
        self,
        source: Callable[[], int] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._window = _Window()
        self._moved = self._settled = self._flight = 0
        self._seen = 0
        self._source: Callable[[], int] | None = None
        self.follow(source)

    def follow(self, source: Callable[[], int] | None) -> None:
        """Read the bytes off a running count (a connection's), from where it
        stands now; None stops."""
        with self._lock:
            self._read()
            self._source = source
            self._seen = source() if source else 0

    def _read(self) -> None:
        if self._source is not None:
            total = self._source()
            self._add(total - self._seen)
            self._seen = total

    def _add(self, n: int) -> None:
        self._moved += n
        self._flight += n

    def moved(self, n: int) -> None:
        """`n` more bytes crossed."""
        with self._lock:
            self._add(n)

    def reached(self, total: int) -> None:
        """`total` bytes have crossed so far, by the caller's own count."""
        with self._lock:
            self._add(total - self._settled - self._flight)

    def skipped(self, n: int) -> None:
        """`n` bytes needn't cross (they did on an earlier try), or, below
        zero, are to cross again: it moves the bar, not the speed."""
        with self._lock:
            self._flight += n

    def settle(self, size: int | None = None) -> None:
        """A file of `size` is in (None: all that was under way)."""
        with self._lock:
            self._read()
            self._settled += self._flight if size is None else size
            self._flight = 0 if size is None else max(0, self._flight - size)

    def drop(self, size: int | None = None) -> None:
        """A file of `size` is no longer under way (None: nothing is)."""
        with self._lock:
            self._read()
            self._flight = 0 if size is None else max(0, self._flight - size)

    def restart(self) -> None:
        """Count from nothing again, keeping the speed (the next pass)."""
        with self._lock:
            self._settled = self._flight = 0

    @property
    def settled(self) -> int:
        with self._lock:
            return self._settled

    @property
    def done(self) -> int:
        with self._lock:
            self._read()
            return self._settled + max(0, self._flight)

    @property
    def rate(self) -> float:
        """Bytes per second as of now; 0 when it can't be said."""
        with self._lock:
            self._read()
            return self._window.add(self._clock(), self._moved)


def eta_seconds(rate: float, done: int, total: int | None) -> float | None:
    """Seconds left at this rate; None when it can't be said."""
    remaining = max((total or 0) - done, 0)
    return remaining / rate if rate > 0 and remaining else None
