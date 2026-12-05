"""A release's records, read from its bundle (`FrozenRecords`)."""

from __future__ import annotations

import io
import json
import time
import uuid
import zipfile
from types import SimpleNamespace

from civex.domain import bundle as spec
from civex.services.release_records import FrozenRecords


def _bundle(n: int) -> io.BytesIO:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(
            spec.MANIFEST,
            json.dumps(
                {
                    "schemas": [
                        {"name": "sample", "fields": [{"name": "scan", "type": "file"}]}
                    ]
                }
            ),
        )
        zf.writestr(
            spec.RECORDS,
            "".join(
                json.dumps(
                    {
                        "id": str(uuid.uuid4()),
                        "schema": "sample",
                        "collection": "c",
                        "created_at": "2026-12-01T00:00:00+00:00",
                        "data": {
                            "scan": {
                                "sha256": f"{k:064x}",
                                "filename": f"s{k}.png",
                                "size": 1,
                            }
                        },
                    }
                )
                + "\n"
                for k in range(n)
            ),
        )
    out.seek(0)
    return out


def _frozen(n: int) -> FrozenRecords:
    return FrozenRecords(_bundle(n), lambda cited: lambda sha: {})


def test_held_files_keeps_only_the_picked_records() -> None:
    frozen = _frozen(5)
    picked = SimpleNamespace(kinds=None, ids=[str(i) for i in frozen.ids[:2]])
    held = frozen.held_files(picked)
    assert [h.record_id for h in held] == [str(i) for i in frozen.ids[:2]]


def test_held_files_takes_time_in_step_with_the_release_size() -> None:
    # Picking every record of a large release once took time in the square of
    # its size (hours at 200,000 records).
    frozen = _frozen(20_000)
    picked = SimpleNamespace(kinds=None, ids=frozen.ids)
    started = time.monotonic()
    assert len(frozen.held_files(picked)) == 20_000
    assert time.monotonic() - started < 5
