"""Seeds of the random sync scenarios that fail on today's sync, pinned as
strict xfails: the suite stays green, and a fix shows (an xpass fails, so its
pin goes). Each says why, and how bad: critical (data lost, or copies left
differing) or minor."""

from __future__ import annotations

import os

import pytest


def seeds(known: dict[int, str], count: str = "CIVEX_SYNC_SEEDS", default: int = 25):
    """The seeds to run (more, and a different start, on demand:
    CIVEX_SYNC_SEEDS=300 CIVEX_SYNC_FIRST_SEED=1000 pytest ...), the known
    ones marked."""
    first = int(os.environ.get("CIVEX_SYNC_FIRST_SEED", "0"))
    return [
        pytest.param(s, marks=pytest.mark.xfail(strict=True, reason=known[s]))
        if s in known
        else s
        for s in range(first, first + int(os.environ.get(count, str(default))))
    ]


NAME_CLASH = (
    "critical: two copies add a field of the same name; the authority refuses "
    "one with a raw UNIQUE error and the other device can't apply the "
    "authority's field (not_applied), so it never gets it"
)
NAME_CLASH_RECOPY = (
    "critical: as NAME_CLASH, met while copying again (behind the feed floor): the "
    "copy hits the UNIQUE constraint and sync stops for good"
)
MOVE_INTO_PURGED = (
    "critical: a device can't apply a move into a collection it lacks (FK, "
    "not_applied), then keeps the record the authority purged with that "
    "collection"
)
CHILD_OF_PURGED = (
    "critical: copying again keeps a child record whose parent is no longer on "
    "the authority; the commit fails its foreign key and sync stops for good"
)
PUSH_AFTER_BULK_DELETE = (
    "critical: the authority's push fails (ObjectDeletedError in forget_held) "
    "on a record a bulk delete earlier in the same push removed; the device can "
    "never push"
)

CONVERGENCE: dict[int, str] = {
    3: NAME_CLASH,
    10: NAME_CLASH,
    12: MOVE_INTO_PURGED,
    13: NAME_CLASH_RECOPY,
    23: NAME_CLASH_RECOPY,
}
INVARIANTS: dict[int, str] = {
    6: PUSH_AFTER_BULK_DELETE,
    15: CHILD_OF_PURGED,
    21: CHILD_OF_PURGED,
}
# The same seeds fail with a PostgreSQL authority, for the same causes.
INVARIANTS_POSTGRES: dict[int, str] = dict(INVARIANTS)
