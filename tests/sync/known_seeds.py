"""Seeds of the random sync scenarios that fail on today's sync, pinned as
strict xfails: the suite stays green, and a fix shows (an xpass fails, so its
pin goes). Each says why, and how bad: critical (data lost, or copies left
differing) or minor."""

from __future__ import annotations

import os

import pytest


def seeds(
    known: dict[int, str],
    count: str = "CIVEX_SYNC_SEEDS",
    default: int = 25,
    also: tuple[int, ...] = (),
):
    """The seeds to run (more, and a different start, on demand:
    CIVEX_SYNC_SEEDS=300 CIVEX_SYNC_FIRST_SEED=1000 pytest ...), the known
    ones marked. `also`: seeds past the usual run that found a bug once."""
    first = int(os.environ.get("CIVEX_SYNC_FIRST_SEED", "0"))
    run = range(first, first + int(os.environ.get(count, str(default))))
    return [
        pytest.param(s, marks=pytest.mark.xfail(strict=True, reason=known[s]))
        if s in known
        else s
        for s in (*run, *(s for s in also if s not in run))
    ]


CONVERGENCE: dict[int, str] = {}
INVARIANTS: dict[int, str] = {}
# With a PostgreSQL authority.
INVARIANTS_POSTGRES: dict[int, str] = {}
