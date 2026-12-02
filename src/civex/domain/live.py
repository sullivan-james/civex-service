"""Live updates: what changed in a project, told to the pages showing it.

A page opens one stream (`GET /api/live`) and is told *what* changed, never the
data: it then reads again what it shows. The events, as they travel between
processes (`Event`), are small dicts:

* ``{"type": "records", "groups": {collection id or "": {"kinds": [schema
  ids], "ids": [record ids] or None}}}``: records changed; ``ids`` is None when
  there were too many to list, and the group ``"*"`` holds records whose
  collection is not known (too many collections in one change).
* ``{"type": "structure", "kinds": ["schema", "field", ...]}``: anything else
  that is recorded in history changed (kinds, fields, collections, views,
  notes, ...), by kind of thing.
* ``{"type": "run", "id": ...}``: a run or a trial changed state or progress
  (a run on this machine, or one a host makes: the host says so).
* ``{"type": "transfer"}``: a move of files between drives changed.
* ``{"type": "reset"}``: some were lost; read everything again.
* ``{"type": "end"}``: the stream is to close (`Fanout.end_all`).

`visible` turns them into what one reader is told (`ReadScope`): records in a
collection they cannot see are left out, and so are those that cannot be
placed in a collection, unless they see every collection.

Who carries them is the host's: `Project.live` (`LiveChannel`). A machine has
one `Fanout` per project in its process (`local_channel`).
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from collections.abc import Iterable
from typing import Any, Protocol

from civex.domain.permissions import ReadScope

Event = dict[str, Any]

# Record ids listed in one change at most; past it a group says only "some".
MAX_IDS = 50
# Collections named in one change at most; past it they are all "*".
MAX_GROUPS = 20
# Events kept for a subscriber that has not read them; past it they are
# replaced by one "reset".
MAX_BACKLOG = 200

UNKNOWN_COLLECTION = "*"


class Subscription(Protocol):
    async def next(self, timeout: float) -> list[Event] | None:
        """What happened since the last call, waiting up to `timeout` seconds
        for something; None when nothing did."""
        ...

    def close(self) -> None: ...


class LiveChannel(Protocol):
    """What a host hands civex per project (`Project.live`).

    `publish` is called after a commit, from any thread, and must never raise
    or block for long. `subscribe` is called on the server's event loop and
    returns None while the host cannot deliver (the page then polls).
    `max_seconds` ends each stream after that long (None: never), so a host
    that checks who may read only when a stream opens re-checks that often.

    A channel may also have `publish_in(connection, events)`: then civex calls
    it instead, just before each commit, with the session's database
    connection, so a host can send them in the same transaction (Postgres
    `NOTIFY`: told exactly when the change is committed, and never when it is
    rolled back)."""

    max_seconds: float | None

    def publish(self, events: list[Event]) -> None: ...

    def subscribe(self) -> Subscription | None: ...


class _Queue:
    """One subscriber: events kept until read, woken on its own loop."""

    def __init__(self, owner: Fanout, loop: asyncio.AbstractEventLoop) -> None:
        self._owner = owner
        self._loop = loop
        self._lock = threading.Lock()
        self._events: deque[Event] = deque()
        self._lost = False
        self._ended = False
        self._ready = asyncio.Event()

    def put(self, events: list[Event]) -> None:
        with self._lock:
            if len(self._events) + len(events) > MAX_BACKLOG:
                self._events.clear()
                self._lost = True
            else:
                self._events.extend(events)
        try:
            self._loop.call_soon_threadsafe(self._ready.set)
        except RuntimeError:  # its loop has closed: nobody is reading
            self.close()

    def end(self) -> None:
        with self._lock:
            self._ended = True
        try:
            self._loop.call_soon_threadsafe(self._ready.set)
        except RuntimeError:
            pass

    async def next(self, timeout: float) -> list[Event] | None:
        if not self._pending():
            try:
                await asyncio.wait_for(self._ready.wait(), timeout)
            except (asyncio.TimeoutError, TimeoutError):
                return None
        self._ready.clear()
        with self._lock:
            if self._ended:
                return [{"type": "end"}]
            out: list[Event] = [{"type": "reset"}] if self._lost else list(self._events)
            self._events.clear()
            self._lost = False
        return out or None

    def _pending(self) -> bool:
        with self._lock:
            return self._ended or self._lost or bool(self._events)

    def close(self) -> None:
        self._owner._drop(self)


class Fanout:
    """Subscribers in this process, each told every event published here.
    `publish` may be called from any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[_Queue] = set()

    def subscribe(self) -> _Queue:
        """On the event loop that will read it."""
        q = _Queue(self, asyncio.get_running_loop())
        with self._lock:
            self._subscribers.add(q)
        return q

    def publish(self, events: list[Event]) -> None:
        if not events:
            return
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            q.put(events)

    def lost(self) -> None:
        """Tell every subscriber some events may have been missed."""
        self.publish([{"type": "reset"}])

    def end_all(self) -> None:
        """End every stream reading from here (the server is stopping)."""
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            q.end()

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def _drop(self, q: _Queue) -> None:
        with self._lock:
            self._subscribers.discard(q)


_LOCAL: dict[str, LocalChannel] = {}
_LOCAL_LOCK = threading.Lock()


class LocalChannel(Fanout):
    """A machine's channel: what is changed in this process is told to the
    pages this process serves."""

    max_seconds: float | None = 600


def local_channel(key: str) -> LocalChannel:
    """The channel of the project known by `key` (its database) in this
    process."""
    with _LOCAL_LOCK:
        channel = _LOCAL.get(key)
        if channel is None:
            channel = _LOCAL[key] = LocalChannel()
        return channel


def _flat_records(groups: dict[str, Any], scope: ReadScope) -> Event | None:
    kinds: set[str] = set()
    ids: list[str] | None = []
    some = False
    for collection, group in groups.items():
        if not scope.unrestricted and (
            collection == UNKNOWN_COLLECTION or not scope.sees(collection or None)
        ):
            continue
        some = True
        kinds.update(group.get("kinds") or ())
        if ids is not None:
            listed = group.get("ids")
            ids = None if listed is None else ids + list(listed)
    if not some:
        return None
    out: Event = {"type": "records", "kinds": sorted(kinds)}
    if ids is not None:
        out["ids"] = ids
    return out


def visible(events: Iterable[Event], scope: ReadScope) -> list[Event]:
    """What a reader who sees `scope` is told of `events`, in the page's form:
    records as ``{"type": "records", "kinds": [...], "ids": [...]}`` (no
    ``ids`` when there were too many), the rest as they are."""
    out: list[Event] = []
    for event in events:
        kind = event.get("type")
        if kind == "records":
            flat = _flat_records(event.get("groups") or {}, scope)
            if flat is not None:
                out.append(flat)
        elif kind in ("structure", "run", "transfer", "reset"):
            out.append(event)
    return out
