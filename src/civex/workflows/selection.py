"""Which records a run is for, when the ask is a filter and not a list of ids.

"Run it on all 3,412 matching" must not load 3,412 records (or a million) at
once: the matching records are read a page at a time by keyset, and only their
ids are passed on. civex's run-many route uses this, and a host that takes a
filter on its own routes can use the same functions to resolve it.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from civex.domain.exceptions import ValidationError
from civex.workflows.definition import MAX_RUN_RECORDS

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.domain.query import RecordQuery

__all__ = [
    "MAX_RUN_MANY_RECORDS",
    "PAGE_RECORDS",
    "count_matching",
    "matching_record_ids",
    "regroup",
]

#: Most records one "run on everything matching" may reach; more is refused
#: (narrow the filter), before anything is queued.
MAX_RUN_MANY_RECORDS = 100_000

#: Records read, and runs queued and committed, at a time.
PAGE_RECORDS = 500


def count_matching(ctx: AppContext, query: RecordQuery) -> int:
    """How many records `query` lists, refusing (`ValidationError`) more than
    `MAX_RUN_MANY_RECORDS`."""
    n = ctx.record_svc.count_records(query)
    if n > MAX_RUN_MANY_RECORDS:
        raise ValidationError(
            f"That matches {n:,} records; at most {MAX_RUN_MANY_RECORDS:,} can "
            "be run at once. Narrow the filter."
        )
    return n


def matching_record_ids(
    ctx: AppContext, query: RecordQuery, page: int = PAGE_RECORDS
) -> Iterator[list[str]]:
    """The ids of every live record `query` lists, `page` at a time (memory is
    one page, however many match)."""
    for records in ctx.record_svc.stream_records(query, page_size=page, as_stored=True):
        yield [str(r.id) for r in records if r.deleted_at is None]


def regroup(
    chunks: Iterator[list[str]], size: int | None = None
) -> Iterator[list[str]]:
    """`chunks` re-cut into lists of `size` (the last may be shorter): the
    records of one run, for a batch workflow or a host that is handed whole
    runs. Holds at most `size` ids."""
    size = size or MAX_RUN_RECORDS
    block: list[str] = []
    for chunk in chunks:
        block.extend(chunk)
        while len(block) >= size:
            yield block[:size]
            block = block[size:]
    if block:
        yield block
