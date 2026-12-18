"""File transfers a person cancelled, kept on this computer until they ask
again.

A cancel holds a file where it is: an upload stops and the file stays here, a
download stops and the file stays on the server. It lasts until the person
sends or fetches it again (Send now, opening the file, `civex sync send` /
`civex sync fetch`), which lifts it. Stop all holds what is queued at that
moment; a file added later moves as usual.

The holds are this computer's alone (never synced): a small JSON file in the
project's `_civex/` folder, written whole to a temporary file and renamed into
place, so a crash leaves either the old list or the new one. A missing or
unreadable file is no holds. Read again only when it changed (its modification
time and size), so asking at every part costs a `stat`.

`TransferGate` is the one place that honours them (`cancelled`)."""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Iterable
from pathlib import Path

log = logging.getLogger(__name__)

UP = "up"
DOWN = "down"
DIRECTIONS = (UP, DOWN)
FILE_NAME = "cancelled_transfers.json"
CANCELLED = "cancelled"  # the reason a gate gives


class TransferHolds:
    """The cancelled uploads (`up`) and downloads (`down`) of one project."""

    def __init__(self, civex_dir: Path) -> None:
        self._path = Path(civex_dir) / FILE_NAME
        self._lock = threading.Lock()
        self._seen: tuple[int, int] | None = None
        self._held: dict[str, frozenset[str]] = {d: frozenset() for d in DIRECTIONS}

    def held(self, direction: str) -> frozenset[str]:
        """The files cancelled that way, as the file says now."""
        _check(direction)
        with self._lock:
            self._reload()
            return self._held[direction]

    def hold(self, direction: str, shas: Iterable[str]) -> int:
        """Cancel these files' transfers that way; how many were new."""
        _check(direction)
        with self._lock:
            self._reload()
            before = self._held[direction]
            after = before | {s for s in shas if s}
            self._write({**self._held, direction: after})
            return len(after) - len(before)

    def release(self, direction: str, shas: Iterable[str] | None = None) -> int:
        """Lift these holds (every one that way, with None); how many."""
        _check(direction)
        with self._lock:
            self._reload()
            before = self._held[direction]
            after = frozenset() if shas is None else before - set(shas)
            if after == before:
                return 0
            self._write({**self._held, direction: after})
            return len(before) - len(after)

    # -- the file ----------------------------------------------------------------

    def _reload(self) -> None:
        try:
            st = self._path.stat()
        except OSError:
            self._seen = None
            self._held = {d: frozenset() for d in DIRECTIONS}
            return
        seen = (st.st_mtime_ns, st.st_size)
        if seen == self._seen:
            return
        self._seen = seen
        try:
            data = json.loads(self._path.read_text("utf-8"))
            self._held = {
                d: frozenset(str(s) for s in data.get(d, []) if isinstance(s, str))
                for d in DIRECTIONS
            }
        except (OSError, ValueError, AttributeError) as e:
            log.warning("Cancelled transfers could not be read (%s): none held", e)
            self._held = {d: frozenset() for d in DIRECTIONS}

    def _write(self, held: dict[str, frozenset[str]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(f".{FILE_NAME}.{os.getpid()}.tmp")
        body = json.dumps({d: sorted(held[d]) for d in DIRECTIONS})
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._path)
        finally:
            tmp.unlink(missing_ok=True)
        self._held = dict(held)
        self._seen = None  # read again next time (the stat is the new file's)


def _check(direction: str) -> None:
    if direction not in DIRECTIONS:
        raise ValueError(f"A transfer goes up or down (got '{direction}')")
