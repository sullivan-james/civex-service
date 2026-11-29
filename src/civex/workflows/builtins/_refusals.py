"""When a built-in skips a row instead of failing the run.

A write the services refuse raises a `CivexError` carrying the refusal's kind
(`civex.domain.exceptions`). A row whose values a field doesn't allow,
or that would duplicate a unique key, is skipped and reported; anything else
(a broken connection, a capability not granted) fails the run.
"""

from __future__ import annotations

from civex.domain.exceptions import CivexError

#: A ValidationError of any sort, DuplicateRecordError included.
REFUSED = frozenset({"validation_error", "duplicate_record"})
#: The record asked for is gone (deleted meanwhile).
GONE = "not_found"


def refused(e: CivexError, *also: str) -> bool:
    """Whether `e` is the services refusing this one write (or one of `also`)."""
    return e.kind in REFUSED or e.kind in also
