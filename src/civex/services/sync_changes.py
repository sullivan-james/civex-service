"""What changed after a number, each thing once and as it is now: how a device
copies a project, catches up after a long time away, and takes a collection it
has been given.

One stream, read in parts one after the other, each in an order that something
changed or removed meanwhile can't shift. A page ends anywhere in it, and its
cursor says which part and where. What is there now comes in the order one
thing can hold another (`ENTITY_ORDER`); what is gone comes after it, the other
way round.

The caller may not be let read every collection (`ReadScope`). The states come
through a session limited to what they may read; the version tables hold every
thing there ever was, so what those say is judged here:

- a record that is gone, or moved out of sight, is named (an id, nothing else)
  only to a caller who may read a collection it was in;
- one moved into sight comes whole, with its notes, which did not change;
- a note that is gone is not named: it goes with its record.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from typing import Any

from civex.domain.permissions import ReadScope
from civex.domain.sync import (
    ENTITY_ORDER,
    RESET_FLOOR,
    ChangedThing,
    ChangesPage,
    snapshot_cursor,
)
from civex.repositories.protocols import SyncRepository
from civex.domain.sync_page import json_size

# How many rows one read asks for, and how many a request looks at: a caller
# who may see little of what changed gets a short page, not a slow one.
CHUNK = 500
LOOKED_AT = 5000

# A place in one part, and what is there (nothing, when it may not be told).
Step = tuple[str, list[ChangedThing]]
Part = Callable[[str | None, int], list[Step]]


class Changes:
    def __init__(self, repo: SyncRepository, scope: ReadScope, head: int) -> None:
        self._repo = repo
        self._scope = scope
        self._head = head

    def page(
        self,
        after: int,
        start: str | None,
        limit: int,
        budget: int,
        collection: uuid.UUID | None = None,
    ) -> ChangesPage:
        """At most `limit` things and `budget` bytes, from the cursor `start`
        (more only where one place has more: a record's notes).
        `collection`: all that one holds now, whenever it changed, and the
        records that have left it after `after` for where the caller can read
        them (a device given it would otherwise never hold those)."""
        known_from = self._repo.versions()
        if after and after < known_from and collection is None:
            return ChangesPage([], self._head, reset=RESET_FLOOR)
        if collection is not None:
            parts = self._of_collection(collection, max(after, known_from))
        elif after:
            parts = self._since(after)
        else:
            parts = [self._now(kind) for kind in ENTITY_ORDER]
        at, place = _parse(start, len(parts))
        items: list[ChangedThing] = []
        used = 0
        for looked, (part, spot, things) in enumerate(_walk(parts, at, place)):
            size = sum(json_size(t.to_dict()) for t in things)
            full = len(items) + len(things) > limit or used + size > budget
            if (items and full) or looked >= max(limit, LOOKED_AT):
                return ChangesPage(items, self._head, f"{at}~{place or ''}")
            items += things
            used += size
            at, place = part, spot
        return ChangesPage(items, self._head)

    # -- the parts ---------------------------------------------------------

    def _now(self, kind: str, collection: uuid.UUID | None = None) -> Part:
        """Every thing of a kind, in the order they were made."""

        def read(place: str | None, n: int) -> list[Step]:
            found = self._repo.snapshots_page(kind, place, n, collection)
            seqs = self._repo.latest_seqs({uuid.UUID(s["id"]) for s in found})
            return [
                (
                    snapshot_cursor(s),
                    [ChangedThing(kind, s["id"], seqs.get(s["id"], self._head), s)],
                )
                for s in found
            ]

        return read

    def _of_collection(self, collection: uuid.UUID, after: int) -> list[Part]:
        return [
            *(self._now(kind, collection) for kind in ("dataset", "record", "note")),
            self._left(collection, after),
        ]

    def _left(self, collection: uuid.UUID, after: int) -> Part:
        """The records that left a collection for where the caller reads them,
        each after what it sits under (it can't be written without) and with
        its notes."""

        def read(place: str | None, n: int) -> list[Step]:
            rows = self._repo.moved_since(after, _place(place), n, collection)
            found: dict[uuid.UUID, dict[str, Any]] = {}
            level = self._repo.states("record", [record for record, _, _ in rows])
            while level:
                found |= level
                above = {s["parent_record_id"] for s in level.values()} - {None}
                ask = {uuid.UUID(str(a)) for a in above} - found.keys()
                level = self._repo.states("record", list(ask)) if ask else {}
            return [
                (f"{seq}:{i}", self._whole(i, found, seq) if i in found else [])
                for i, _, seq in rows
            ]

        return read

    def _whole(
        self, record: uuid.UUID, found: dict[uuid.UUID, dict[str, Any]], seq: int
    ) -> list[ChangedThing]:
        line: list[ChangedThing] = []
        at: uuid.UUID | None = record
        while at in found:
            line.insert(0, ChangedThing("record", str(at), seq, found[at]))
            above = found[at].get("parent_record_id")
            at = uuid.UUID(above) if above else None
        return line + self._notes(record, seq)

    def _notes(self, record: uuid.UUID, seq: int) -> list[ChangedThing]:
        notes = self._repo.note_snapshots(record)
        seqs = self._repo.latest_seqs({uuid.UUID(str(n["id"])) for n in notes})
        return [
            ChangedThing("note", str(n["id"]), seqs.get(str(n["id"]), seq), n)
            for n in notes
        ]

    def _since(self, after: int) -> list[Part]:
        parts = [self._changed(kind, after) for kind in ENTITY_ORDER]
        parts += [self._gone(kind, after) for kind in reversed(ENTITY_ORDER)]
        return parts if self._scope.unrestricted else [*parts, self._moved(after)]

    def _changed(self, kind: str, after: int) -> Part:
        def read(place: str | None, n: int) -> list[Step]:
            rows = self._repo.latest_after(kind, False, after, _place(place), n)
            states = self._repo.states(kind, [i for i, _, _ in rows])
            return [
                (
                    f"{seq}:{i}",
                    [ChangedThing(kind, str(i), seq, states[i])] if i in states else [],
                )
                for i, seq, _ in rows
            ]

        return read

    def _gone(self, kind: str, after: int) -> Part:
        def told(thing: uuid.UUID, was_in: uuid.UUID | None) -> bool:
            if self._scope.unrestricted or kind not in ("dataset", "record", "note"):
                return True
            where = thing if kind == "dataset" else was_in
            return where is not None and self._scope.sees(where)

        def read(place: str | None, n: int) -> list[Step]:
            return [
                (
                    f"{seq}:{i}",
                    [ChangedThing(kind, str(i), seq)] if told(i, was_in) else [],
                )
                for i, seq, was_in in self._repo.latest_after(
                    kind, True, after, _place(place), n
                )
            ]

        return read

    def _moved(self, after: int) -> Part:
        """The records that left a collection, for a caller who may not read
        them all: out of their sight, or into it."""

        def one(
            record: uuid.UUID, left: uuid.UUID, seq: int, here: bool
        ) -> list[ChangedThing]:
            saw = self._scope.sees(left)
            if not here:
                return [ChangedThing("record", str(record), seq)] if saw else []
            if saw:
                return []
            return self._notes(record, seq)

        def read(place: str | None, n: int) -> list[Step]:
            rows = self._repo.moved_since(after, _place(place), n)
            here = self._repo.states("record", [i for i, _, _ in rows])
            return [
                (f"{seq}:{i}", one(i, left, seq, i in here)) for i, left, seq in rows
            ]

        return read


def _walk(
    parts: list[Part], at: int, place: str | None
) -> Iterator[tuple[int, str, list[ChangedThing]]]:
    for k in range(at, len(parts)):
        while True:
            steps = parts[k](place, CHUNK)
            for spot, things in steps:
                yield k, spot, things
            if len(steps) < CHUNK:
                break
            place = steps[-1][0]
        place = None


def _parse(cursor: str | None, parts: int) -> tuple[int, str | None]:
    if not cursor:
        return 0, None
    part, sep, place = cursor.partition("~")
    if not sep or not part.isdecimal() or int(part) >= parts:
        raise ValueError(cursor)
    return int(part), place or None


def _place(place: str | None) -> tuple[int, uuid.UUID] | None:
    if place is None:
        return None
    seq, _, thing = place.partition(":")
    return int(seq), uuid.UUID(thing)
