"""Reading a request body without stopping the event loop.

A file store writes and hashes what it is given, which can wait on a slow disk
or a busy CPU; done on the event loop it stops every other request of the
worker. `pump` collects the chunks of a body into batches and hands each batch
to a worker thread: one hop per batch (not per chunk), and the batches are
handled one at a time, in order, so a sink needs no locking."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterable, Callable
from typing import Any

import anyio.to_thread

# session.info flag set by `AppContext.outside_transaction`: a store ends the
# caller's open transaction before it waits on a bucket or a client's body.
RELEASE_BEFORE_BUCKET = "civex.release_before_bucket"


def release_connection(session: Any) -> None:
    """End the transaction `session` has open, when the request asked for that
    (`AppContext.outside_transaction`). Never from a bucket pool's thread: they
    do not touch the session."""
    if (
        session is not None
        and session.info.get(RELEASE_BEFORE_BUCKET)
        and session.in_transaction()
        and not threading.current_thread().name.startswith("civex-bucket")
    ):
        session.commit()


# Bytes gathered before a batch goes to a thread.
BATCH_BYTES = 1024 * 1024


async def pump(
    chunks: AsyncIterable[bytes],
    sink: Callable[[bytes | bytearray], None],
    limit: int | None = None,
) -> int:
    """Pass the body to `sink` in batches, each run in a worker thread, and
    return how many bytes arrived. With a `limit`, reading stops at the first
    chunk that takes the total past it (that chunk is not passed on); the
    returned total then exceeds the limit."""
    total = 0
    batch = bytearray()
    async for chunk in chunks:
        if not chunk:
            continue
        total += len(chunk)
        if limit is not None and total > limit:
            break
        batch += chunk
        if len(batch) >= BATCH_BYTES:
            full, batch = batch, bytearray()
            await anyio.to_thread.run_sync(sink, full)
    if batch:
        await anyio.to_thread.run_sync(sink, batch)
    return total
