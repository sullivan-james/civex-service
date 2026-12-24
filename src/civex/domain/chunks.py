"""A list a piece at a time, for statements that take only so many values."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any


def chunks[T](items: Sequence[T], size: int) -> Iterator[Any]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
