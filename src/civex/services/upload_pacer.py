"""Fair use of a slow link: background file uploads leave room for the rest.

A background upload that fills the uplink queues everything else behind it (page
loads, live updates, record pushes: a round trip of 75 ms became 200 ms). So the
bytes of files sent in the background go through a token bucket, and nothing
else does: a record push, a sign-in or a download never asks the pacer.

The limit is `sync.upload_limit`:

- "auto" (the default): about 85% of what the link carries, measured from the
  uploads' own throughput over the last minute, no speed test. Sending starts
  unlimited, learns the rate from the first few seconds, and holds to 85% of
  it. When the uploads keep up with the limit the link may be faster than
  measured, so it is raised a notch; when they cannot, the link (or the disk)
  is the limit and the best rate of the last minute sets it. The limit
  therefore follows the link up and down.
- "off": no limit.
- a number: megabytes per second.

One pacer per process, shared by every upload thread.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

# Auto: the share of the measured rate that uploads may take.
SHARE = 0.85
WINDOW_SECONDS = 5.0
HISTORY_SECONDS = 60.0
# Window the uploads reached this much of the limit: they are not held back by
# the link, so the limit is raised.
KEEPING_UP = 0.92
RAISE_BY = 1.10
# A window with fewer bytes than this was not busy: it says nothing of the link.
IDLE_BYTES = 32 * 1024
# The least an automatic limit falls to, and the least a set one may be: a
# request still has to finish inside its deadline (`http_wire`).
FLOOR = 48 * 1024
# How much a bucket holds, in seconds of the limit (the burst that goes at once).
BURST_SECONDS = 0.25


def parse_limit(text: str | None) -> tuple[str, float | None]:
    """The setting as ("auto" | "off" | "fixed", bytes per second). Anything
    that is not a positive number of MB/s, or off, is auto."""
    word = (text or "auto").strip().lower()
    if word in ("off", "none", "unlimited", "0"):
        return "off", None
    if word == "auto" or not word:
        return "auto", None
    try:
        mb = float(word)
    except ValueError:
        return "auto", None
    if mb <= 0:
        return "off", None
    return "fixed", max(mb * 1024 * 1024, float(FLOOR))


class UploadPacer:
    def __init__(
        self,
        setting: str | None = "auto",
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._mode = "auto"
        self._fixed: float | None = None
        self._cap: float | None = None  # bytes per second now (None: unlimited)
        self._tokens = 0.0
        self._stamp = clock()
        self._window_start = self._stamp
        self._window_bytes = 0
        self._history: deque[tuple[float, float]] = deque()  # (end, rate)
        self._waited = 0.0  # seconds spent waiting in this window
        self._held = False  # the last window spent most of its time waiting
        self._rate = 0.0
        self.configure(setting)

    # -- setting ---------------------------------------------------------

    def configure(self, setting: str | None) -> None:
        mode, fixed = parse_limit(setting)
        with self._lock:
            if (mode, fixed) == (self._mode, self._fixed):
                return
            self._mode, self._fixed = mode, fixed
            self._cap = fixed if mode == "fixed" else None
            self._history.clear()
            self._tokens = (self._cap or 0.0) * BURST_SECONDS

    # -- what to say -----------------------------------------------------

    def limit(self) -> float | None:
        """The limit now, in bytes per second; None when sending is not held."""
        with self._lock:
            return self._cap

    def rate(self) -> float:
        """Bytes per second sent over the last window that was busy."""
        with self._lock:
            return self._rate

    def holding(self) -> bool:
        """Whether the limit is what slows the uploads right now."""
        with self._lock:
            return self._cap is not None and self._held

    # -- the bucket ------------------------------------------------------

    def take(self, n: int) -> None:
        """Wait until `n` bytes may be sent. Called for each block of a
        background upload; returns at once when sending is not limited."""
        if n <= 0:
            return
        while True:
            with self._lock:
                now = self._clock()
                self._count(now, n)
                cap = self._cap
                if cap is None or self._mode == "off":
                    return
                burst = cap * BURST_SECONDS
                self._tokens = min(burst, self._tokens + (now - self._stamp) * cap)
                self._stamp = now
                if self._tokens >= n or self._tokens >= burst:
                    self._tokens -= n  # (a block bigger than the bucket goes alone)
                    return
                wait = min((min(n, burst) - self._tokens) / cap, 1.0)
                self._waited += wait
            self._sleep(max(wait, 0.001))

    def _count(self, now: float, n: int) -> None:
        """Count bytes sent into the current window; close it when it is over."""
        self._window_bytes += n
        span = now - self._window_start
        if span < WINDOW_SECONDS:
            return
        rate = self._window_bytes / span
        busy = self._window_bytes >= IDLE_BYTES
        self._held = busy and self._waited >= span * 0.3
        self._window_start, self._window_bytes, self._waited = now, 0, 0.0
        if not busy:
            return
        self._rate = rate
        self._history.append((now, rate))
        while self._history and now - self._history[0][0] > HISTORY_SECONDS:
            self._history.popleft()
        if self._mode != "auto":
            return
        if self._cap is None:
            self._cap = max(rate * SHARE, FLOOR)
        elif rate >= self._cap * KEEPING_UP:
            self._cap *= RAISE_BY
        else:
            best = max(r for _, r in self._history)
            self._cap = max(best * SHARE, FLOOR)
        self._tokens = min(self._tokens, self._cap * BURST_SECONDS)


_shared: UploadPacer | None = None
_shared_lock = threading.Lock()


def shared(setting: str | None = None) -> UploadPacer:
    """The process's pacer, set to `setting` (None leaves it as it is)."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = UploadPacer(setting or "auto")
        elif setting is not None:
            _shared.configure(setting)
        return _shared


def forget() -> None:
    """For tests: a new pacer next time."""
    global _shared
    with _shared_lock:
        _shared = None
