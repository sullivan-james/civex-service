"""Live, read-only record lookups for a step: the server side of
``civex records find``, of ``records get`` and ``file get`` for a record that
isn't one of the step's own (`workflows.step_cli` defines the protocol).

A host serves one unix socket for the duration of one step. civex's own runner
does it (`LocalStepRunner`); a host with a runner of its own calls
`serve_find(request, path, run)` around the process it starts, then puts the
socket where the step can reach it (a bind mount, a relay) and names it
``CIVEX_SOCKET``. It is offered only when the workflow's ``needs.capabilities``
lists ``find_records`` or ``read`` (`offered`); the answers are the run's own
context's, so the workflow account's permissions apply to every record, as to
the rest of the run. No network port is ever opened.

Threads: the database session belongs to the thread that calls `serve_find`, which
accepts and answers here while `run()` (the step's process) waits on another.
Memory: one request per connection, a page of at most `MAX_PAGE` records and
`MAX_RESPONSE_BYTES` bytes, written one record per line, or one piece of a file
of at most `FILE_CHUNK` bytes. A record is found only through the context's
record service, so one the account may not read is not there (the same answer
as a missing one), and a file only through the record that holds it.
"""

from __future__ import annotations

import json
import logging
import secrets
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

from civex.domain.exceptions import CivexError, StepExecutionError
from civex.workflows import step_cli
from civex.workflows.step_cli import (
    FIND_VERSION,
    MAX_PAGE,
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
)

log = logging.getLogger(__name__)
T = TypeVar("T")

MAX_WHERE = 20  # terms in one request
MAX_TERM = 1000  # characters of one term
MAX_CURSOR = 4096
IDLE_SECONDS = 10.0  # a client that connects and says nothing is dropped
SEND_SECONDS = 60.0  # a client that doesn't read is dropped

_OFFERED: dict[str, Any] = {}  # token -> the WorkflowContext it is for


def find_allowed(ctx: Any) -> bool:
    """Whether the run's workflow lets its steps find records live:
    `needs.capabilities` is declared and grants `find_records` (a listed `read`
    does, or the function's name). Not declared: no."""
    from civex.workflows.host_api import granted

    caps = getattr(ctx, "capabilities", None)
    return caps is not None and "find_records" in granted(caps)


@contextmanager
def offered(ctx: Any) -> Iterator[str | None]:
    """Around a step: a token naming `ctx` for the request
    (``context["find"]``), or None when the workflow doesn't allow finding.
    Only a runner in this process can use it, which is why it isn't a path."""
    if not find_allowed(ctx) or not hasattr(socket, "AF_UNIX"):
        yield None
        return
    token = secrets.token_hex(16)
    _OFFERED[token] = ctx
    try:
        yield token
    finally:
        _OFFERED.pop(token, None)


def wanted(request: dict[str, Any]) -> bool:
    """Whether this request's step is to be given a socket."""
    return request.get("context", {}).get("find") in _OFFERED


def serve_find(request: dict[str, Any], path: str | Path, run: Callable[[], T]) -> T:
    """Serve the step's socket at `path` while `run()` runs, and return what it
    returns (or raise what it raised). Without an offer in `request` it is
    just `run()`. `path`'s folder must exist and be private to the step's user;
    a unix socket path is short (about 100 bytes)."""
    ctx = _OFFERED.get(request.get("context", {}).get("find"))
    if ctx is None:
        return run()
    path = str(path)
    if len(path.encode()) > 100:
        raise StepExecutionError(
            f"the step's socket path is too long for a unix socket: {path}",
            kind="setup_failed",
        )
    done = threading.Event()
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["value"] = run()
        except BaseException as e:  # noqa: BLE001 - handed to the caller below
            box["error"] = e
        finally:
            done.set()

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(path)
        Path(path).chmod(0o600)
        server.listen(8)
        server.settimeout(0.1)
        thread = threading.Thread(target=work, name="civex-step", daemon=True)
        thread.start()
        while not done.is_set():
            try:
                conn, _ = server.accept()
            except (TimeoutError, BlockingIOError):
                continue
            with conn:
                _serve_one(ctx, conn)
        thread.join()
    finally:
        server.close()
        Path(path).unlink(missing_ok=True)
    if "error" in box:
        raise box["error"]
    return box["value"]  # type: ignore[no-any-return]


def _serve_one(ctx: Any, conn: socket.socket) -> None:
    """One request and its answer. Whatever goes wrong is an answer, never an
    error in the run."""
    try:
        conn.settimeout(IDLE_SECONDS)
        with conn.makefile("rb") as f:
            raw = f.readline(MAX_REQUEST_BYTES + 1)
        conn.settimeout(SEND_SECONDS)
        try:
            if len(raw) > MAX_REQUEST_BYTES:
                raise _Refused(f"the request is over {MAX_REQUEST_BYTES} bytes")
            answer = _answer(ctx, raw)
        except _Refused as e:
            answer = _reply([], {"ok": False, "error": str(e)})
        except CivexError as e:
            answer = _reply([], {"ok": False, "error": str(e)})
        except Exception:  # noqa: BLE001 - the step gets a message, the log the cause
            log.exception("step find failed")
            answer = _reply([], {"ok": False, "error": "the lookup failed"})
        conn.sendall(answer)
    except OSError:
        return  # the step went away; nothing to tell


class _Refused(Exception):
    pass


def _reply(lines: list[bytes], trailer: dict[str, Any]) -> bytes:
    """Record lines, then the trailer (the first line of a file's answer)."""
    head = json.dumps({"v": FIND_VERSION, **trailer}, separators=(",", ":"))
    return b"".join(lines) + head.encode() + b"\n"


def _request(raw: bytes) -> dict[str, Any]:
    try:
        req = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise _Refused("the request isn't JSON") from None
    if not isinstance(req, dict):
        raise _Refused("the request must be a JSON object")
    if req.get("v") != FIND_VERSION:
        raise _Refused(f"this host speaks protocol {FIND_VERSION}, not {req.get('v')}")
    if req.get("op") not in ("find", "get", "file"):
        raise _Refused(f"unknown request '{req.get('op')}'")
    return req


def _answer(ctx: Any, raw: bytes) -> bytes:
    req = _request(raw)
    if req["op"] == "get":
        return _get(ctx, req)
    if req["op"] == "file":
        return _file(ctx, req)
    return _find(ctx, req)


def _fields(fields: Any) -> list[str] | None:
    if fields is not None and (
        not isinstance(fields, list)
        or len(fields) > 200
        or not all(isinstance(x, str) for x in fields)
    ):
        raise _Refused("'fields' must be a list of field names")
    return fields


def _ids(ids: Any) -> list[str]:
    """Record ids as the client sent them, each a well-formed one."""
    import uuid

    if not isinstance(ids, list) or not ids or len(ids) > MAX_PAGE:
        raise _Refused(f"'ids' is a list of 1 to {MAX_PAGE} record ids")
    out = []
    for rid in ids:
        try:
            out.append(str(uuid.UUID(rid)))
        except (TypeError, ValueError, AttributeError):
            raise _Refused(f"'{str(rid)[:40]}' isn't a record id") from None
    return out


def _records(ctx: Any, ids: list[str], size: int) -> Any:
    """The records among `ids` the run's account may read: the record
    service applies its permissions, as for `find`."""
    from civex.domain.query import RecordQuery

    svc = ctx._app_ctx.record_svc
    return svc.query_records_page(RecordQuery(ids=ids), limit=size, as_stored=True)


def _get(ctx: Any, req: dict[str, Any]) -> bytes:
    ids, fields = _ids(req.get("ids")), _fields(req.get("fields"))
    lines = [_line(r, fields) for r in _records(ctx, ids, len(ids)).items]
    if sum(map(len, lines)) > MAX_RESPONSE_BYTES:
        raise _Refused(
            f"the records are over {MAX_RESPONSE_BYTES} bytes: ask for fewer"
        )
    return _reply(lines, {"ok": True, "count": len(lines), "next": None})


def _file(ctx: Any, req: dict[str, Any]) -> bytes:
    """One piece of the file a readable record holds in a field: the sha is
    the record's, never the client's, so nothing else is reachable."""
    (rid,) = _ids([req.get("record")])
    field, offset, length = req.get("field"), req.get("offset", 0), req.get("length")
    want = req.get("sha256")
    if not isinstance(field, str) or not field:
        raise _Refused("'field' is required")
    for name, n in (("offset", offset), ("length", length)):
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise _Refused(f"'{name}' must be a number of bytes")
    page = _records(ctx, [rid], 1)
    if not page.items:
        raise _Refused(f"no record {rid} (or the workflow's account can't read it)")
    value = page.items[0].data.get(field)
    refs = value if isinstance(value, list) else [value]
    if not refs or not all(
        isinstance(r, dict) and isinstance(r.get("sha256"), str) for r in refs
    ):
        raise _Refused(f"record {rid} has no file in '{field}'")
    if len(refs) > 1:
        raise _Refused(f"'{field}' of record {rid} holds {len(refs)} files, not one")
    ref = refs[0]
    sha = ref["sha256"]
    if want is not None and want != sha:
        raise _Refused(f"the file in '{field}' of record {rid} changed while it came")
    files = ctx._app_ctx.file_svc
    files.check_readable(sha)
    size = files.size_of(sha)
    if size is None:
        raise _Refused(
            f"the file in '{field}' of record {rid} isn't here: its bytes "
            "haven't reached this place"
        )
    if size > step_cli.MAX_FILE_BYTES:
        raise _Refused(
            f"the file in '{field}' of record {rid} is {size} bytes: the most a "
            f"step may fetch is {step_cli.MAX_FILE_BYTES}"
        )
    offset = min(offset, size)
    length = min(length, step_cli.FILE_CHUNK, size - offset)
    try:
        data = files.read_range(sha, offset, length) if length else b""
    except FileNotFoundError:
        raise _Refused(
            f"the file in '{field}' of record {rid} isn't here: its bytes "
            "haven't reached this place"
        ) from None
    head = {
        "ok": True,
        "size": size,
        "sha256": sha,
        "filename": str(ref.get("filename") or ""),
        "offset": offset,
        "length": len(data),
    }
    return _reply([], head) + data


def _find(ctx: Any, req: dict[str, Any]) -> bytes:
    from civex.domain.query import RecordQuery

    schema, where, fields = req.get("schema"), req.get("where") or [], req.get("fields")
    cursor, limit = req.get("cursor"), req.get("limit", MAX_PAGE)
    if not isinstance(schema, str) or not schema:
        raise _Refused("'schema' is required")
    if (
        not isinstance(where, list)
        or len(where) > MAX_WHERE
        or not all(
            isinstance(t, str) and "=" in t and len(t) <= MAX_TERM for t in where
        )
    ):
        raise _Refused(f"'where' is at most {MAX_WHERE} field=value terms")
    fields = _fields(fields)
    if cursor is not None and (not isinstance(cursor, str) or len(cursor) > MAX_CURSOR):
        raise _Refused("'cursor' isn't one this host gave")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise _Refused("'limit' must be a positive number")
    if fields is not None:
        known = {f.name for f in ctx.schema_fields(schema)}
        unknown = [x for x in fields if x not in known]
        if unknown:
            raise _Refused(f"schema '{schema}' has no field {', '.join(unknown)}")
    query = RecordQuery(schema=schema, where=list(where))
    svc = ctx._app_ctx.record_svc
    size = min(limit, MAX_PAGE)
    while True:
        page = svc.query_records_page(query, limit=size, cursor=cursor, as_stored=True)
        lines = [_line(r, fields) for r in page.items]
        if sum(map(len, lines)) <= MAX_RESPONSE_BYTES:
            break
        if size == 1:
            raise _Refused(f"a record is over {MAX_RESPONSE_BYTES} bytes")
        size //= 2  # fewer records, so the page fits
    return _reply(lines, {"ok": True, "count": len(lines), "next": page.next_cursor})


def _line(rec: Any, fields: list[str] | None) -> bytes:
    data = rec.data if fields is None else {k: rec.data.get(k) for k in fields}
    parent = rec.parent_record_id
    doc = {
        "id": str(rec.id),
        "schema": rec.schema_name,
        "parent": str(parent) if parent else None,
        "fields": data,
    }
    if rec.dataset_name:
        doc["collection"] = rec.dataset_name
    return json.dumps(doc, default=str, separators=(",", ":")).encode() + b"\n"
