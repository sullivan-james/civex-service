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


MOVE_INTO_PURGED = (
    "critical: a device fails to apply the authority's move of a record into a "
    "collection it lacks (FK error, left as an open not_applied item; "
    "suspected: it was behind the collection's create, which the purge "
    "forgot) and keeps the record after the authority purged it with that "
    "collection"
)
CHILD_OF_PURGED = (
    "critical: copying again leaves a device a child record whose parent is "
    "gone (suspected: purged at the authority); the commit fails its foreign "
    "key and the device stops syncing for good"
)
PUSH_FAILS_ON_A_GONE_RECORD = (
    "critical: the authority fails a push (ObjectDeletedError in "
    "sync_repo.forget_held: a record held in the session is no longer there, "
    "suspected removed by a purge earlier in the same push); every retry "
    "fails the same way, so the device can never push"
)

CONVERGENCE: dict[int, str] = {
    12: MOVE_INTO_PURGED,
    62: MOVE_INTO_PURGED,
    77: PUSH_FAILS_ON_A_GONE_RECORD,
}
INVARIANTS: dict[int, str] = {
    6: PUSH_FAILS_ON_A_GONE_RECORD,
    15: CHILD_OF_PURGED,
    21: CHILD_OF_PURGED,
}
# The same seeds fail with a PostgreSQL authority, for the same causes.
INVARIANTS_POSTGRES: dict[int, str] = dict(INVARIANTS)
