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
CONVERGENCE: dict[int, str] = {
    12: MOVE_INTO_PURGED,
    62: MOVE_INTO_PURGED,
}
INVARIANTS: dict[int, str] = {}
# With a PostgreSQL authority.
INVARIANTS_POSTGRES: dict[int, str] = dict(INVARIANTS)
