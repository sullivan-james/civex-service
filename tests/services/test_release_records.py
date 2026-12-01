"""A release's records, read from its bundle (`FrozenRecords`)."""

from __future__ import annotations

import time
import uuid
from types import SimpleNamespace

from civex.services.release_records import FrozenRecords


def _frozen(n: int) -> FrozenRecords:
    frozen = object.__new__(FrozenRecords)
    frozen._fields = {"sample": [{"name": "scan", "type": "file"}]}
    frozen._by_id = {}
    frozen._order = []
    for k in range(n):
        rid = uuid.uuid4()
        frozen._by_id[rid] = SimpleNamespace(
            id=rid,
            dataset_id=uuid.uuid4(),
            created_at="2026-12-01",
            schema_name="sample",
            data={"scan": {"sha256": f"{k:064x}", "filename": f"s{k}.png", "size": 1}},
        )
        frozen._order.append(rid)
    return frozen


def test_held_files_keeps_only_the_picked_records() -> None:
    frozen = _frozen(5)
    picked = SimpleNamespace(kinds=None, ids=[str(i) for i in frozen._order[:2]])
    held = frozen.held_files(picked)
    assert [h.record_id for h in held] == [str(i) for i in frozen._order[:2]]


def test_held_files_takes_time_in_step_with_the_release_size() -> None:
    # Picking every record of a large release once took time in the square of
    # its size (hours at 200,000 records).
    frozen = _frozen(20_000)
    picked = SimpleNamespace(kinds=None, ids=list(frozen._order))
    started = time.monotonic()
    assert len(frozen.held_files(picked)) == 20_000
    assert time.monotonic() - started < 5
