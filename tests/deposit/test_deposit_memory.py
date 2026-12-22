"""Packaging a deposit takes memory that does not grow with the release.

A deposit of a release of millions of records and hundreds of thousands of
files once held every record and every file in memory (out of memory on a
host at 1.2 GB). The plan is now kept on disk; this measures the peak of
Python's allocations while a release is packaged at two sizes and fails if
the larger one costs more per record than a page of records would."""

from __future__ import annotations

import time
import tracemalloc

from civex.services import (
    file_access_service,
    file_plan_spill,
    release_package,
    release_records,
)
from civex.services.deposit_zenodo import ZenodoTarget

SMALL, LARGE = 300, 1500
# What packaging may take beyond the small release's peak for each record
# added. It took about 4.3 KB per record when everything was held, and about
# 330 B while each record read left a reference cycle for the garbage
# collector and files were hashed in 1 MiB reads; it takes about 15 B now.
MAX_BYTES_PER_RECORD = 100


def _release(ctx, n: int, name: str) -> None:
    for i in range(n):
        # Every record a file, as a release of photographs or recordings.
        f = ctx.file_svc.store_bytes(f"{name} {i}".encode(), f"p{i}.jpg")
        ctx.record_svc.add(
            name, "site", {"name": f"S{i}", "note": "x" * 200, "photo": f.to_dict()}
        )
    ctx.commit()
    ctx.release_svc.update_project_citation(
        {
            "creators": [{"given": "Ada", "family": "Lovelace"}],
            "licence": {"spdx_id": "CC-BY-4.0"},
        }
    )
    ctx.release_svc.create(name, "Lake cores")
    ctx.commit()


def _peak(ctx, name: str) -> int:
    # Its views made afresh each time, not taken from the cache.
    release_package.forget(ctx.release_svc.scratch, str(ctx.release_svc.get(name).id))
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        ctx.deposit_svc.plan(name, ZenodoTarget("x", "http://127.0.0.1:9"))
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_packaging_memory_does_not_grow_with_the_records(ctx, monkeypatch):
    # Pages smaller than both releases, so what is held per page is the same
    # at both sizes (at full size a page is a few hundred records).
    for module, name in (
        (file_access_service, "HOLDERS_PAGE"),
        (file_access_service, "TABLE_PAGE"),
        (file_plan_spill, "_ROWS"),
        (release_records, "_BATCH"),
    ):
        monkeypatch.setattr(module, name, 50)
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "name", "string")
    ctx.schema_svc.add_field("site", "note", "string")
    ctx.schema_svc.add_field("site", "photo", "file")
    for name, n in (("small", SMALL), ("large", LARGE)):
        ctx.collection_svc.create(name)
        _release(ctx, n, name)
    _peak(ctx, "small")  # imports and caches out of the way
    started = time.monotonic()
    small, large = _peak(ctx, "small"), _peak(ctx, "large")
    per_record = (large - small) / (LARGE - SMALL)
    assert per_record < MAX_BYTES_PER_RECORD, (small, large, per_record)
    assert time.monotonic() - started < 60
