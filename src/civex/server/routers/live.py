"""`GET /live`: one stream per open page saying what changed in the project.

Server-sent events (`text/event-stream`), each ``data:`` a JSON list of events
(`domain.live.visible`): never the data itself, so the page reads again what
it shows. A comment line every `HEARTBEAT_SECONDS` keeps proxies from closing
it; it ends after the channel's `max_seconds` with a ``bye``, and the page
opens it again.
503 when the host cannot carry live updates now: the page then polls.
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.responses import JSONResponse, Response

from civex.domain.live import visible
from civex.domain.permissions import READ
from civex.project import Project, live_channel
from civex.server.deps import current_project

router = APIRouter(tags=["live"])

HEARTBEAT_SECONDS = 20.0
# How long the page waits before opening it again after it ends (ms).
RETRY_MS = 1000


def _frame(events: list[dict]) -> bytes:
    return f"data: {json.dumps(events, separators=(',', ':'))}\n\n".encode()


@router.get(
    "/live",
    summary="What changes in the project, as it happens",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}, 503: {}},
)
async def live(
    request: Request, project: Project = Depends(current_project)
) -> Response:
    """Server-sent events: each `data:` line is a JSON list of what changed
    (records, by kind and id; other things by kind; runs and transfers), only
    as far as the caller may read. No data: read it again to see it."""
    project.permissions.require_somewhere(READ)
    scope = project.permissions.read_scope()
    channel = live_channel(project)
    subscription = channel.subscribe()
    if subscription is None:
        return JSONResponse(
            {"detail": "Live updates are not available right now."},
            status_code=503,
            headers={"Retry-After": "30"},
        )
    limit = channel.max_seconds

    async def stream() -> AsyncIterator[bytes]:
        loop_time = time.monotonic()
        # Spread the ends so pages opened together don't reopen together.
        end = None if limit is None else loop_time + limit * random.uniform(0.85, 1.0)
        try:
            yield f"retry: {RETRY_MS}\n".encode() + _frame([{"type": "hello"}])
            while True:
                wait = HEARTBEAT_SECONDS
                if end is not None:
                    wait = min(wait, max(0.0, end - time.monotonic()))
                    if wait <= 0:
                        # Said so the page knows nothing was missed.
                        yield _frame([{"type": "bye"}])
                        return
                events = await subscription.next(wait)
                if events is None:
                    if await request.is_disconnected():
                        return
                    yield b": .\n\n"
                    continue
                if any(e.get("type") == "end" for e in events):
                    return
                shown = visible(events, scope)
                if shown:
                    yield _frame(shown)
        finally:
            subscription.close()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
