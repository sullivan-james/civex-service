"""Two writers recording overlapping files never deadlock: `upsert_copies`
takes its rows in key order whatever order it is given. On PostgreSQL, where
one INSERT ... ON CONFLICT takes the rows of its VALUES in turn.

Requires CIVEX_TEST_POSTGRES_URL (see test_postgres_held_files.py)."""

from __future__ import annotations

import os
import threading
import time
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from civex.db.migrate import ensure_schema_current
from civex.repositories.local import inventory

_PG_URL = os.environ.get("CIVEX_TEST_POSTGRES_URL")

pytestmark = [
    pytest.mark.xdist_group("postgres_scratch"),
    pytest.mark.skipif(not _PG_URL, reason="set CIVEX_TEST_POSTGRES_URL"),
]


@pytest.fixture()
def engine():
    engine = create_engine(_PG_URL)
    ensure_schema_current(engine)
    yield engine
    engine.dispose()


def _waiting(engine, pid: int) -> bool:
    with engine.connect() as conn:
        return bool(
            conn.execute(
                text(
                    "SELECT 1 FROM pg_stat_activity "
                    "WHERE pid = :p AND wait_event_type = 'Lock'"
                ),
                {"p": pid},
            ).first()
        )


def test_overlapping_upserts_in_opposite_orders_do_not_deadlock(engine):
    tag = uuid.uuid4().hex[:8]
    a, b = f"{tag}a".ljust(64, "0"), f"{tag}b".ljust(64, "0")
    volume = "v" + tag
    first, second = Session(engine), Session(engine)
    problem: list[BaseException] = []
    done = threading.Event()
    pids: list[int] = []

    try:
        # One writer holds `a` ...
        inventory.upsert_copies(first, [(a, volume, 1)], verified=True)

        def other() -> None:
            # ... the other names `b` first, then `a`: in the order it was
            # given, it would hold `b` and wait for `a`.
            try:
                pids.append(
                    second.execute(text("SELECT pg_backend_pid()")).scalar_one()
                )
                second.execute(text("SET LOCAL lock_timeout = '15s'"))
                inventory.upsert_copies(
                    second, [(b, volume, 2), (a, volume, 2)], verified=True
                )
                second.commit()
            except BaseException as e:  # noqa: BLE001 - reported below
                problem.append(e)
            finally:
                done.set()

        thread = threading.Thread(target=other)
        thread.start()
        deadline = time.monotonic() + 10
        while not (pids and _waiting(engine, pids[0])) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert pids and _waiting(engine, pids[0]), "the second writer never waited"
        # The first writer now takes `b` as well: with the other holding it,
        # that is a deadlock; in key order the other holds nothing yet.
        inventory.upsert_copies(first, [(b, volume, 1)], verified=True)
        first.commit()
        assert done.wait(15), "the second writer is stuck"
        thread.join()
        assert problem == [], problem
    finally:
        first.rollback()
        second.rollback()
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM stored_objects WHERE volume = :v"), {"v": volume}
            )
        first.close()
        second.close()
