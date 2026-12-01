"""Uploading a file into a workflow's folder: text or not is decided by what the file
holds, and the bytes are streamed (never held whole).

One upload is a stream of chunks. The first `MAX_BYTES` are held (so a small text file
can be saved as an editable script); past that, or once the file is not text, it is a
file that is not editable text: streamed to wherever the folder keeps it. Limits are
checked against what is declared first (`Content-Length`) and again as the bytes arrive,
so a body longer than it said is refused as well.
"""

from __future__ import annotations

from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass, field

from civex.domain.exceptions import ValidationError
from civex.domain.library import (
    MAX_BYTES,
    Sniffer,
    file_size_problem,
    files_total_problem,
)


class TooLarge(ValidationError):
    """A file over a limit (said in MB); a host answers it 413."""


@dataclass
class Limits:
    """What one upload may be: `file` bytes, and `room` (what the workflow's other
    files leave of the total)."""

    file: int
    room: int
    total: int  # the whole workflow's limit (`room` is what its other files leave)

    def problem(self, size: int) -> str | None:
        if size > self.room and size <= self.file:
            return files_total_problem(self.total + 1, self.total)
        return file_size_problem(size, self.file)

    def check(self, size: int) -> None:
        if why := self.problem(size):
            raise TooLarge(why)


@dataclass
class Opened:
    """The start of an upload: `head` is what was read first (all of it when
    `rest` is None), `binary` is known from the first `MAX_BYTES` or the whole."""

    head: bytes
    binary: bool
    sniffer: Sniffer
    rest: AsyncIterator[bytes] | None = None
    seen: list[int] = field(default_factory=lambda: [0])


async def open_upload(
    chunks: AsyncIterable[bytes], limits: Limits, declared: int | None
) -> Opened:
    """Read the first `MAX_BYTES` + 1 of the body and decide. Raises
    `ValidationError` (the limit, in MB) up front when `declared` is over, and as
    soon as more has arrived than may."""
    if declared is not None:
        limits.check(declared)
    sniffer = Sniffer()
    it = chunks.__aiter__()
    head = bytearray()
    ended = False
    while len(head) <= MAX_BYTES:
        try:
            chunk = await it.__anext__()
        except StopAsyncIteration:
            ended = True
            break
        if declared is not None and sniffer.size + len(chunk) > declared:
            raise TooLarge("The file is longer than its Content-Length said.")
        limits.check(sniffer.size + len(chunk))
        sniffer.feed(chunk)
        head += chunk
    opened = Opened(bytes(head), sniffer.binary, sniffer, None if ended else it)
    opened.seen[0] = sniffer.size
    return opened


async def whole(
    opened: Opened, limits: Limits, declared: int | None
) -> AsyncIterator[bytes]:
    """All of an upload, from its first byte: what was held, then the rest, each chunk
    counted against the limits (and the declared length: a body longer than it said
    is refused)."""
    if opened.head:
        yield opened.head
    if opened.rest is None:
        return
    async for chunk in opened.rest:
        opened.seen[0] += len(chunk)
        if declared is not None and opened.seen[0] > declared:
            raise TooLarge("The file is longer than its Content-Length said.")
        limits.check(opened.seen[0])
        opened.sniffer.feed(chunk)
        yield chunk
