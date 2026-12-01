"""What a staged "restore all" found, kept briefly so the restore that follows
does not search again.

Staging works out which collections, schemas, fields and records a filter
matches and hands back a key. Restoring with that key reuses the answer, as long
as history has not moved since (same head) and the key is presented for the same
filter, project and person. Anything else searches again: correctness first.

It lives in memory in one server process, is never saved, holds only ids, and is
bounded: a few entries, each forgotten after a short while. Another worker
process will not have it, and just searches again.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass

_MAX_ENTRIES = 4
_TTL_SECONDS = 600.0
# Ids held across all entries; a bigger find is not kept (it searches again).
_MAX_IDS = 2_000_000

Found = tuple[
    list[str], list[str], list[tuple[str, uuid.UUID]], list[str]
]  # collections, schemas, fields, records


@dataclass
class _Entry:
    scope: str
    fingerprint: str
    head: int
    found: Found
    at: float
    size: int


class RestorePlanCache:
    def __init__(self, clock=time.monotonic) -> None:
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, _Entry] = OrderedDict()
        self._clock = clock

    def put(self, scope: str, fingerprint: str, head: int, found: Found) -> str | None:
        """Keep `found`; the key to ask for it with, or None if it is too big."""
        size = sum(len(part) for part in found)
        if size > _MAX_IDS:
            return None
        key = secrets.token_urlsafe(16)
        with self._lock:
            self._forget_old()
            self._entries[key] = _Entry(
                scope, fingerprint, head, found, self._clock(), size
            )
            while len(self._entries) > _MAX_ENTRIES or (
                sum(e.size for e in self._entries.values()) > _MAX_IDS
                and len(self._entries) > 1
            ):
                self._entries.popitem(last=False)
        return key

    def get(self, key: str, scope: str, fingerprint: str, head: int) -> Found | None:
        """What was found under `key`, if it is for this project, person and
        filter and history has not moved; else None."""
        with self._lock:
            self._forget_old()
            entry = self._entries.get(key)
            if (
                entry is None
                or entry.scope != scope
                or entry.fingerprint != fingerprint
                or entry.head != head
            ):
                return None
            return entry.found

    def forget(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def _forget_old(self) -> None:
        now = self._clock()
        for key in [k for k, e in self._entries.items() if now - e.at > _TTL_SECONDS]:
            del self._entries[key]


restore_plans = RestorePlanCache()
