#!/usr/bin/env python3
"""The `civex` command a step's program runs, and the protocol it speaks.

Standard library only and one file: a host stages this very file as `civex` on
the step's PATH (`workflows.step_sdk.sdk_files`), and civex itself imports it for
the protocol, so that is defined once, here.

It only reads. What a step gives is what it leaves in `out/` (`workflows.ports`),
and only a `civex/save` step changes records. A step may look things up in the
project when it says ``lookups: true``: ``CIVEX_SOCKET`` is then the unix socket
the host answers on (`workflows.step_find`).

``civex records find SCHEMA [--where field=value ...] [--limit N] [--fields a,b]``
prints records of any collection, one JSON line each (``{"id", "schema",
"parent", "fields", "collection"}``; ``parent`` is the id of the record it sits
inside, or null). ``civex records get ID`` prints one (``--parent``: the record it
sits inside instead), and ``civex file get ID FIELD`` fetches the file it holds to
the step's temporary folder (or ``--to``), a chunk at a time, at most
``MAX_FILE_BYTES``, and prints its path. The records are those the workflow's
account may read; one it may not read is answered as if it did not exist. They
are as saved: nothing this run will save is seen.

The protocol on the socket is one request per connection, one line of JSON
each way (``FIND_VERSION``; an op a host doesn't know is refused, so ops are
added without a new version)::

    {"v": 1, "op": "find", "schema": s, "where": ["f=v"], "fields": [..] | null,
     "limit": n, "cursor": c | null}
 -> {"v": 1, "ok": true, "count": k, "next": c | null}   (after k record lines)
    {"v": 1, "op": "get", "ids": [id, ..], "fields": [..] | null}
 -> {"v": 1, "ok": true, "count": k, "next": null}      (after k record lines)
    {"v": 1, "op": "file", "record": id, "field": f, "offset": o, "length": n,
     "sha256": s | null}
 -> {"v": 1, "ok": true, "size": z, "sha256": s, "filename": name, "offset": o,
     "length": k}                          (then exactly k bytes of the file)
 -> {"v": 1, "ok": false, "error": "..."}

The server answers ``count`` record lines then a trailer line, so a page is
never one large document; a page holds at most ``MAX_PAGE`` records and
``MAX_RESPONSE_BYTES`` bytes, and the command asks for the next page with the
trailer's ``next`` until it has ``--limit`` records (default 1000). A file comes
in pieces of at most ``FILE_CHUNK`` bytes, each its own request (``length`` 0
asks only for the header); ``sha256`` names the content the first piece had, so
a file that changes between pieces is refused rather than mixed. Every answer
fits in one buffer of a relay, which is how a host with remote runners carries
it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any

FIND_VERSION = 1  # of the protocol on $CIVEX_SOCKET
MAX_REQUEST_BYTES = 64 * 1024  # of one request line
MAX_RESPONSE_BYTES = 8 * 1024 * 1024  # of one page, all its lines
MAX_RESPONSE_LINE = 4 * 1024 * 1024  # of one line (a record)
MAX_PAGE = 500  # records in one page
DEFAULT_FIND_LIMIT = 1000
FILE_CHUNK = 4 * 1024 * 1024  # of a file, in one answer
MAX_FILE_BYTES = 2 * 1024**3  # of a file a step may fetch
FETCHED_DIR = "civex-files"  # under the step's temporary folder
_RECORD_ID = re.compile(r"^[0-9a-fA-F-]{32,36}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


class _Fail(Exception):
    pass


def _cmd_get(a: argparse.Namespace) -> None:
    rec = _record(a.id)
    if a.parent:
        if not rec.get("parent"):
            raise _Fail(f"record {a.id} has no parent")
        rec = _record(str(rec["parent"]))
    if a.field:
        value = rec["fields"].get(a.field)
        print(value if isinstance(value, str) else json.dumps(value))
    else:
        print(json.dumps(rec, default=str))


def _socket(what: str) -> str:
    """The host's socket for live reads, or a failure saying what it needs."""
    path = os.environ.get("CIVEX_SOCKET")
    if not path:
        raise _Fail(
            f"CIVEX_SOCKET isn't set: {what} reads the project live, which "
            "needs `lookups: true` on the step"
        )
    return path


def _record_id(rid: str) -> str:
    if not _RECORD_ID.match(rid):
        raise _Fail(f"'{rid}' isn't a record id")
    return rid


def _record(rid: str) -> dict[str, Any]:
    _record_id(rid)
    lines: list[bytes] = []
    request = {"v": FIND_VERSION, "op": "get", "ids": [rid], "fields": None}
    _ask(_socket("`records get`"), request, lines.append)
    for raw in lines:  # asked for one id: the one line is it (in civex's own spelling)
        rec = json.loads(raw)
        if isinstance(rec, dict) and rec.get("id"):
            return rec
    raise _Fail(f"no record {rid} (or the workflow's account can't read it)")


def _cmd_find(a: argparse.Namespace) -> None:
    """`records find`: pages of records from the socket the host serves."""
    path = _socket("`records find`")
    if a.limit < 1:
        raise _Fail("--limit must be at least 1")
    fields = [f for f in (a.fields or "").split(",") if f] or None
    # `--where` is civex's own field=value (the same as `civex record find`).
    for item in a.where or []:
        if "=" not in item:
            raise _Fail(f"'{item}' isn't field=value")
    left, cursor = a.limit, None
    while left > 0:
        request = {
            "v": FIND_VERSION,
            "op": "find",
            "schema": a.schema,
            "where": list(a.where or []),
            "fields": fields,
            "limit": min(left, MAX_PAGE),
            "cursor": cursor,
        }
        count, cursor = _ask(path, request, _print_line)
        left -= count
        if cursor is None or count == 0:
            return


def _print_line(raw: bytes) -> None:
    sys.stdout.write(raw.decode("utf-8", "replace").rstrip("\n") + "\n")


def _connect(path: str, request: dict[str, Any]) -> socket.socket:
    line = json.dumps(request, separators=(",", ":")).encode() + b"\n"
    if len(line) > MAX_REQUEST_BYTES:
        raise _Fail(f"the request is over {MAX_REQUEST_BYTES} bytes")
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    except (AttributeError, OSError) as e:
        raise _Fail(f"unix sockets aren't available here: {e}") from e
    sock.settimeout(120)
    try:
        sock.connect(path)
        sock.sendall(line)
    except (OSError, TimeoutError) as e:
        sock.close()
        raise _Fail(f"can't reach the host's socket ({path}): {e}") from e
    return sock


def _refused(trailer: dict[str, Any], op: str) -> None:
    """Fail with the host's refusal (an older host doesn't know newer ops)."""
    if trailer.get("ok"):
        if trailer.get("v") != FIND_VERSION:
            raise _Fail(
                f"the host speaks protocol {trailer.get('v')}, not {FIND_VERSION}"
            )
        return
    error = str(trailer.get("error") or "the host refused the request")
    if error.startswith("unknown request"):
        error = f"this host can't answer '{op}' yet (it runs an older civex)"
    raise _Fail(error)


def _ask(path: str, request: dict[str, Any], emit: Any) -> tuple[int, str | None]:
    """One request on the socket: each record line it answers is given to
    `emit` as it arrives; returns how many there were and the next page's
    cursor."""
    sock = _connect(path, request)
    count, total = 0, 0
    trailer: dict[str, Any] = {}
    try:
        with sock.makefile("rb") as f:
            while True:
                raw = f.readline(MAX_RESPONSE_LINE + 1)
                total += len(raw)
                if not raw:
                    raise _Fail("the host's answer ended before its last line")
                if len(raw) > MAX_RESPONSE_LINE or total > MAX_RESPONSE_BYTES + 1024:
                    raise _Fail("the host's answer is larger than the most allowed")
                try:
                    last = json.loads(raw)
                except json.JSONDecodeError:
                    raise _Fail("the host's answer isn't JSON lines") from None
                if isinstance(last, dict) and "ok" in last and "id" not in last:
                    trailer = last
                    break
                emit(raw)
                count += 1
    except (OSError, TimeoutError) as e:
        raise _Fail(f"can't reach the host's socket ({path}): {e}") from e
    finally:
        sock.close()
    _refused(trailer, str(request.get("op")))
    nxt = trailer.get("next")
    return count, nxt if isinstance(nxt, str) else None


def _cmd_file(a: argparse.Namespace) -> None:
    _file_name(a.field, "field")
    print(_fetch(_record_id(a.id), a.field, a.to))


def _file_name(name: str, what: str) -> str:
    if not name or name in (".", "..") or any(c in name for c in "/\\\0"):
        raise _Fail(f"'{name}' isn't a {what} name")
    return name


def _piece(
    path: str, rid: str, field: str, offset: int, length: int, sha: str | None
) -> tuple[dict[str, Any], bytes]:
    """One piece of a record's file from the host: its header and bytes."""
    request = {
        "v": FIND_VERSION,
        "op": "file",
        "record": rid,
        "field": field,
        "offset": offset,
        "length": length,
        "sha256": sha,
    }
    sock = _connect(path, request)
    try:
        with sock.makefile("rb") as f:
            raw = f.readline(MAX_RESPONSE_LINE + 1)
            if not raw.endswith(b"\n"):
                raise _Fail("the host's answer ended before its first line")
            try:
                header = json.loads(raw)
            except json.JSONDecodeError:
                raise _Fail("the host's answer isn't JSON") from None
            if not isinstance(header, dict):
                raise _Fail("the host's answer isn't JSON")
            _refused(header, "file")
            n = header.get("length")
            if not isinstance(n, int) or n < 0 or n > min(length, FILE_CHUNK):
                raise _Fail("the host's answer is larger than the most allowed")
            data = f.read(n)
    except (OSError, TimeoutError) as e:
        raise _Fail(f"can't reach the host's socket ({path}): {e}") from e
    finally:
        sock.close()
    if len(data) != n:
        raise _Fail("the host's answer ended before the file's bytes")
    size, got = header.get("size"), header.get("sha256")
    if not isinstance(size, int) or not isinstance(got, str) or not _SHA256.match(got):
        raise _Fail("the host's answer doesn't say what the file is")
    if size > MAX_FILE_BYTES:
        raise _Fail(
            f"the file in '{field}' of record {rid} is {size} bytes: the most a "
            f"step may fetch is {MAX_FILE_BYTES}"
        )
    if sha is not None and got != sha:
        raise _Fail(f"the file in '{field}' of record {rid} changed while it came")
    return header, data


def _fetch(rid: str, field: str, to: str | None) -> Path:
    """Record `rid`'s file in `field`, fetched through the host's socket a
    piece at a time into `to`, or into the step's temporary folder (kept there
    by its content, so asking again costs one small request). Written to a
    `.part` file, checked against its sha256, then put in place."""
    path = _socket("`file get`")
    head, _ = _piece(path, rid, field, 0, 0, None)
    size, sha = head["size"], head["sha256"]
    name = Path(str(head.get("filename") or "")).name
    if name in ("", ".", ".."):
        name = "file"
    cached = Path(tempfile.gettempdir()) / FETCHED_DIR / sha / name
    if cached.is_file() and cached.stat().st_size == size and _sha256(cached) == sha:
        if to is None:
            return cached
        shutil.copyfile(cached, to)
        return Path(to)
    dest = Path(to) if to else cached
    dest.parent.mkdir(parents=True, exist_ok=True)
    # its own name: two fetches of the same file never write into one another
    part = dest.with_name(f".{dest.name}.{os.getpid()}.{os.urandom(4).hex()}.part")
    h = hashlib.sha256()
    try:
        with part.open("wb") as out:
            offset = 0
            while offset < size:
                _, data = _piece(path, rid, field, offset, FILE_CHUNK, sha)
                if not data:
                    raise _Fail("the host's answer ended before the file did")
                out.write(data)
                h.update(data)
                offset += len(data)
        if offset != size or h.hexdigest() != sha:
            raise _Fail(f"the file in '{field}' of record {rid} didn't arrive whole")
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)
    return dest


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="civex",
        description="Look things up in the project while a workflow step runs "
        "(needs `lookups: true` on the step). What the step gives, it writes in "
        "out/; a Save step saves it.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("records", help="find records, or get one")
    rs = rec.add_subparsers(dest="action", required=True)
    gt = rs.add_parser("get", help="one record as JSON")
    gt.add_argument("id")
    gt.add_argument("--field", help="print only this field's value")
    gt.add_argument("--parent", action="store_true", help="the record's parent instead")
    gt.set_defaults(run=_cmd_get)
    fd = rs.add_parser("find", help="records of a schema, as JSON lines")
    fd.add_argument("schema")
    fd.add_argument(
        "--where", "-w", action="append", help="only records with field=value; repeat"
    )
    fd.add_argument(
        "--limit",
        "-n",
        type=int,
        default=DEFAULT_FIND_LIMIT,
        help=f"the most records (default {DEFAULT_FIND_LIMIT})",
    )
    fd.add_argument("--fields", help="only these fields, a,b,c")
    fd.set_defaults(run=_cmd_find)
    fl = sub.add_parser("file", help="get the file a record holds")
    fs = fl.add_subparsers(dest="action", required=True)
    fg = fs.add_parser("get", help="fetch a record's file and print its path")
    fg.add_argument("id")
    fg.add_argument("field")
    fg.add_argument("--to", help="put it here")
    fg.set_defaults(run=_cmd_file)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        args.run(args)
    except _Fail as e:
        print(f"civex: {e}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
