"""
HTTP error boundary and request-context middleware.

Split of responsibilities:
  * 4xx from a CivexError carry an intentional, user-facing message — surfaced as-is.
  * RequestValidationError → clean 422 with `input` values stripped (they may contain
    secrets, e.g. an API key in a PATCH body).
  * Anything else is unexpected: logged with a full traceback + request id server-side,
    and returned to the client as a generic 500 carrying only the request id.
"""

from __future__ import annotations

from typing import Any

import json
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from civex.domain.exceptions import (
    BucketBusyError,
    AllVolumesFull,
    CivexError,
    ConfigError,
    ConflictError,
    ConflictMovedError,
    DatabaseTooNewError,
    DatabaseUnavailableError,
    FeatureUnavailableError,
    NotAllowedError,
    NotFoundError,
    ProjectMovingError,
    ValidationError,
    VolumeFullError,
)
from civex.observability import get_logger, request_id_var

log = get_logger("civex.server")


# SQLSTATEs of a lock wait or statement that ran out of time, or was chosen as
# the victim of a deadlock: nothing was done, the same call can be repeated.
_BUSY_SQLSTATES = frozenset({"55P03", "57014", "40P01", "40001"})


def is_busy_error(error: BaseException) -> bool:
    """Whether a database error is a wait that ran out (a lock, a statement
    deadline, a deadlock, SQLite's busy lock) rather than a fault: the
    database is fine, the call is simply to be repeated."""
    from sqlalchemy.exc import DBAPIError

    if not isinstance(error, DBAPIError):
        return False
    orig = error.orig
    state = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if state is not None:
        return str(state) in _BUSY_SQLSTATES
    message = str(orig).lower()
    return "database is locked" in message or "database table is locked" in message


class BusyError(CivexError):
    """The database could not answer in time (a lock or a statement ran past
    its deadline): nothing was done, try again. Answered 503 with
    `Retry-After` (`retry_after` seconds)."""

    kind = "busy"
    retryable = True

    def __init__(self, message: str, retry_after: int = 2) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class TooLargeError(CivexError):
    """A request body, once decompressed, is over the cap: answered 413 with
    `code: "too_large"`."""

    kind = "too_large"

    def __init__(self, message: str, limit: int) -> None:
        super().__init__(message)
        self.limit = limit


_REQUEST_ID_HEADER = "x-request-id"


class RequestContextMiddleware:
    """Pure-ASGI: assign/propagate a request id, bind it into the log context, and
    act as the final catch-all for unhandled exceptions.

    The catch-all lives here rather than in an ``exception_handler(Exception)``
    because FastAPI routes that to Starlette's outermost ServerErrorMiddleware —
    which runs *after* this middleware unbinds the request id, so the id would be
    lost. Catching here keeps the id (and header) attached to the 500 response.

    Body-transparent, so it doesn't interfere with SSE/streaming responses.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        import structlog

        headers = dict(scope.get("headers", []))
        incoming = headers.get(_REQUEST_ID_HEADER.encode())
        rid = incoming.decode("latin-1")[:64] if incoming else uuid.uuid4().hex

        token = request_id_var.set(rid)
        structlog.contextvars.bind_contextvars(request_id=rid)

        response_started = False

        async def send_with_header(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                message.setdefault("headers", [])
                message["headers"].append(
                    (_REQUEST_ID_HEADER.encode(), rid.encode("latin-1"))
                )
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        except Exception as exc:
            # Full traceback to logs/telemetry only — never to the client.
            log.exception(
                "unhandled_exception",
                path=scope.get("path"),
                method=scope.get("method"),
                error_type=type(exc).__name__,
            )
            if response_started:
                raise  # Too late to send a clean response — let the server abort.
            body = json.dumps(
                {"detail": "Internal server error", "request_id": rid}
            ).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (_REQUEST_ID_HEADER.encode(), rid.encode("latin-1")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
        finally:
            structlog.contextvars.unbind_contextvars("request_id")
            request_id_var.reset(token)


def volume_unavailable(error: CivexError) -> HTTPException:
    """A volume or bucket that cannot be used, as a route says it: 507, or for a
    bucket that is only busy (SlowDown, a 5xx, a timeout) 503 with
    `Retry-After`, which a device waits out before it asks again."""
    if isinstance(error, BucketBusyError):
        return HTTPException(
            503,
            detail=str(error),
            headers={"Retry-After": str(error.retry_after)},
        )
    return HTTPException(507, detail=str(error))


def unprocessable(error: CivexError) -> Exception:
    """For a route whose every refusal is about what it was asked for: 422 with
    its words, whatever kind it is; what isn't there stays a 404."""
    if isinstance(error, NotFoundError):
        return error
    return HTTPException(422, detail=str(error))


def _status_for(exc: CivexError) -> int:
    if isinstance(exc, NotFoundError):
        return 404
    if isinstance(exc, TooLargeError):
        return 413
    if isinstance(exc, ConflictError):
        return 409
    if isinstance(exc, ValidationError):
        return 422
    if isinstance(exc, ConfigError):
        return 400
    if isinstance(exc, FeatureUnavailableError):
        return 501
    if isinstance(exc, NotAllowedError):
        return 403
    if isinstance(exc, (AllVolumesFull, VolumeFullError)):
        return 507
    if isinstance(exc, (DatabaseUnavailableError, DatabaseTooNewError)):
        return 503
    # Any other CivexError that declares itself retryable (VolumeUnavailableError,
    # StepTimeoutError, ...) is a transient/environmental failure rather than a
    # client mistake -- 503 lets a caller distinguish "retry me" from "you did
    # something wrong" (4xx) or "we have a bug" (an unclassified 500).
    if exc.retryable:
        return 503
    return 500


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(CivexError)
    async def _civex_error(request: Request, exc: CivexError) -> JSONResponse:
        status = _status_for(exc)
        # Domain errors are expected control flow — log at info, not as an error.
        log.info(
            "domain_error",
            error_type=type(exc).__name__,
            status=status,
            path=request.url.path,
        )
        content: dict[str, Any] = {"detail": str(exc)}
        if isinstance(exc, ConflictMovedError):
            content.update(code="conflict_moved", current=exc.current)
        if isinstance(exc, DatabaseTooNewError):
            content.update(
                code="database_too_new",
                database=exc.database,
                revisions=exc.revisions,
                civex_version=exc.civex_version,
                known_head=exc.known_head,
            )
        headers: dict[str, str] = {}
        if isinstance(exc, (BusyError, ProjectMovingError)):
            content.update(code="busy", retry_after=exc.retry_after)
            headers["Retry-After"] = str(exc.retry_after)
        if isinstance(exc, BucketBusyError):
            content.update(code="busy", retry_after=exc.retry_after)
            headers["Retry-After"] = str(exc.retry_after)
        if isinstance(exc, TooLargeError):
            content.update(code="too_large", limit=exc.limit)
        return JSONResponse(status_code=status, content=content, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Strip `input` (may contain submitted secrets) and the unstable `url` field.
        clean = [
            {"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": "Request validation failed", "errors": clean},
        )

    # NOTE: the catch-all for unhandled (non-CivexError) exceptions lives in
    # RequestContextMiddleware, not here — see that class's docstring for why.
