"""The one HTTP client every call to an authority goes through.

What it settles, once, for sync, device sign-in, files, packs, parts, the
shared library and a release bundle:

- Connections: one keep-alive connection per thread per host (uploads use
  several threads), so a pass pays for TCP and TLS once, not once a request.
  A connection that sat idle past what a server keeps open, or that the server
  closed meanwhile, is replaced and the request sent again, once.
- Redirects: never followed with the session token to another host (a presigned
  storage URL is the leave); `follow` says what a call allows.
- Compression: `Accept-Encoding: gzip` on a call that asks for it, and the
  answer decoded. A request body is gzipped by the caller, when the authority
  offers to read it.
- One status table (`status_error`, `Wire.request`): 429 and 503 wait what
  `Retry-After` says (seconds or a date, capped, jittered) and the same request
  is sent again inside the pass; a network error, a timeout and other 5xx back
  off exponentially with jitter; 402, 413 and the rest of the 4xx are refused
  with a message for the person and are not retried. What is still failing
  after the bounded retries is a `SyncError` carrying `retry_after`, for the
  background worker to wait on.
"""

from __future__ import annotations

import base64
import gzip
import http.client
import json
import random
import selectors
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from email.message import Message
from email.utils import parsedate_to_datetime
from typing import Any

from civex.db import write_guard
from civex.domain.sync import SyncError, protocol_mismatch
from civex.tls import certificate_problem, ssl_context

# The longest a Retry-After is believed, before jitter.
RETRY_AFTER_CAP_SECONDS = 120.0
# Waits inside one call (status or network), and how many times it is sent again.
MAX_STATUS_RETRIES = 4
MAX_NETWORK_RETRIES = 3
# A request that times out is sent again this many times, with backoff.
MAX_TIMEOUT_RETRIES = 3
# No request outlasts its deadline, however slowly the other side trickles
# bytes (a socket timeout alone only ends a silence): a base plus the time its
# body takes at the slowest rate worth waiting for. A streamed answer's body is
# not counted (a big download reads for as long as it takes, each read timed).
DEADLINE_BASE_SECONDS = 60.0
DEADLINE_MIN_BYTES_PER_SECOND = 32 * 1024
# Added to a call whose whole answer is read before it returns.
DEADLINE_ANSWER_SECONDS = 240.0
# Keep-alive probes on every connection: a dead network is found in about a
# minute, not after the hour or two the operating system waits by default.
KEEPALIVE_IDLE_SECONDS = 30
KEEPALIVE_INTERVAL_SECONDS = 10
KEEPALIVE_PROBES = 3
MAX_TOTAL_WAIT_SECONDS = 180.0
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_CAP_SECONDS = 30.0
JITTER = 0.25
# A kept-open connection idle this long is not trusted (proxies and storage
# keep theirs for a minute or more), and a socket that has become readable (the
# server's FIN) is not trusted at all: a call that can be sent twice meets a
# closed one with a retry on a new connection.
IDLE_SECONDS = 60.0
# A call that must not be sent twice (a POST) reuses only a connection used
# this recently: servers close theirs (uvicorn after 5 s), and one it closed
# cannot be told from a server that died while working.
POST_IDLE_SECONDS = 4.0
# The size of the blocks a body is sent in (the library's default is 8 KiB).
BODY_BLOCK_BYTES = 64 * 1024
MAX_REDIRECTS = 5
# Idle connections kept per host: files straight to and from storage run up
# to `sync_transport.STORAGE_FILES_IN_FLIGHT` at once, each on its own.
MAX_IDLE_PER_HOST = 32
_REDIRECTS = (301, 302, 303, 307, 308)
_STALE = (
    http.client.RemoteDisconnected,
    http.client.CannotSendRequest,
    http.client.BadStatusLine,
    BrokenPipeError,
    ConnectionResetError,
    ConnectionAbortedError,
)


def jittered(seconds: float, rng: random.Random | None = None) -> float:
    """`seconds` spread by +-25%, so devices that failed together don't retry
    together."""
    return seconds * (rng or random).uniform(1 - JITTER, 1 + JITTER)


def backoff_seconds(attempt: int, rng: random.Random | None = None) -> float:
    """Exponential back-off for the `attempt`-th retry (0 first), jittered."""
    return jittered(min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2**attempt), rng)


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """What a `Retry-After` header asks for, in seconds (it is delta-seconds or
    an HTTP date), or None when absent or unreadable. Never negative."""
    if not value or not value.strip():
        return None
    text = value.strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            when = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        seconds = when.timestamp() - (time.time() if now is None else now)
    if seconds != seconds or seconds in (float("inf"), float("-inf")):
        return None
    return max(0.0, seconds)


def retry_wait(
    retry_after: float | None, attempt: int, rng: random.Random | None = None
) -> float:
    """How long to wait before sending again: what the server asked (capped),
    else the exponential back-off; jittered either way."""
    if retry_after is None:
        return backoff_seconds(attempt, rng)
    return jittered(min(retry_after, RETRY_AFTER_CAP_SECONDS), rng)


class Reply:
    """An answer: status, headers and (unless streamed) the whole body, with a
    gzip body already decoded."""

    def __init__(
        self,
        status: int,
        headers: Message,
        body: bytes = b"",
        stream: http.client.HTTPResponse | None = None,
        release: Callable[[], None] | None = None,
        counted: Callable[[int], None] | None = None,
    ) -> None:
        self._counted = counted
        self.status = status
        self.headers = headers
        self.body = body
        self._stream = stream
        self._release = release

    def header(self, name: str, default: str = "") -> str:
        return str(self.headers.get(name, default) or default)

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8")) if self.body else {}

    def read(self, n: int = -1) -> bytes:
        assert self._stream is not None, "not a streamed reply"
        data = self._stream.read(n) if n >= 0 else self._stream.read()
        if self._counted is not None:
            self._counted(len(data))
        return data

    def close(self) -> None:
        """Give the connection back (kept for reuse when the body was read to
        its end, else closed)."""
        release, self._release = self._release, None
        if release is not None:
            release()

    def __enter__(self) -> Reply:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def detail_of(reply: Reply) -> Any:
    """The `detail` of a JSON error body (a string, or an object with a `code`),
    or None for an HTML page or nothing."""
    try:
        body = json.loads(reply.body.decode("utf-8"))
    except Exception:  # noqa: BLE001 - an HTML error page, or nothing
        return None
    if isinstance(body, dict):
        detail = body.get("detail")
        if detail is None and "code" in body:
            return body
        errors = body.get("errors")
        if isinstance(detail, str) and isinstance(errors, list) and errors:
            # A request the server found invalid: say which field, not only that.
            found = []
            for e in errors[:5]:
                if isinstance(e, dict):
                    where = ".".join(str(x) for x in e.get("loc", ()) if x != "body")
                    found.append(
                        f"{where}: {e.get('msg')}" if where else str(e.get("msg"))
                    )
            if found:
                return f"{detail} ({'; '.join(found)})"
        return detail
    return None


def _code(detail: Any) -> str:
    if isinstance(detail, dict):
        return str(detail.get("code") or "")
    return ""


def _words(detail: Any) -> str:
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("detail") or "")
    return str(detail) if detail else ""


def mismatch_words(detail: Any) -> str:
    """A 426 in this computer's words: which side to update. A server from
    before the protocol range says it in a sentence of its own."""
    if not isinstance(detail, dict) or "protocol_max" not in detail:
        return str(detail or "The server speaks another sync protocol")
    theirs = (int(detail["protocol_min"]), int(detail["protocol_max"]))
    return protocol_mismatch(
        theirs, "the server", "this computer", detail.get("server_version")
    )


def retries(status: int) -> bool:
    """Whether the table has the same request sent again, inside the pass."""
    return status in (408, 429) or (status >= 500 and status not in (501, 507, 505))


def status_error(reply: Reply, not_found: str | None = None) -> SyncError:
    """The `SyncError` for a failed answer, in words for the person, saying
    whether trying again later can help. `not_found` is what a 404 means for
    this call (default: nothing there, or private)."""
    status = reply.status
    detail = detail_of(reply)
    text = _words(detail) or f"The server answered {status}"
    wait = parse_retry_after(reply.header("Retry-After"))

    def err(message: str, retryable: bool) -> SyncError:
        return SyncError(
            message,
            retryable=retryable,
            status=status,
            retry_after=wait,
            code=reply.header("X-Civex-Code") or _code(detail),
        )

    if status == 426:
        return err(mismatch_words(detail), False)
    if status == 401:
        return err(f"The server refused this device: {text}", False)
    if status == 402:
        return err(
            f"The server needs a plan or payment change before it takes this: {text}",
            False,
        )
    if status == 403:
        return err(text, False)  # signed in, but not allowed to do that
    if status == 404:
        return err(
            not_found
            or "Nothing was found at that address. Check it, or sign in to the "
            "server if the project is private (or sync is not switched on there)",
            False,
        )
    if status == 413:
        return err(
            "This change is too big to send in one go: the server refused it "
            "as too large. Make it in smaller steps"
            + (f" ({text})" if text and _code(detail) != "too_large" else ""),
            False,
        )
    if status == 429:
        return err(text if detail else "The server is busy: too many requests", True)
    if status == 503:
        return err(text if detail else "The server is busy or restarting", True)
    if status == 501:
        return err(text, False)  # exists but doesn't do that: waiting won't change it
    if status in (408,) or status >= 500:
        return err(text, retries(status) or status == 507)
    return err(text, False)


def _sleep_default(seconds: float) -> None:
    time.sleep(seconds)


def proxy_for(url: str) -> urllib.parse.SplitResult | None:
    """The proxy this address goes through, as the environment and the system
    say (HTTP_PROXY, HTTPS_PROXY, NO_PROXY, and the macOS and Windows settings),
    or None to go direct."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    try:
        chosen = urllib.request.getproxies().get(parts.scheme)
        if not chosen or urllib.request.proxy_bypass(host):
            return None
    except Exception:  # noqa: BLE001 - a broken proxy setting is not a reason to fail
        return None
    if "://" not in chosen:
        chosen = "http://" + chosen
    proxy = urllib.parse.urlsplit(chosen)
    return proxy if proxy.hostname else None


class Wire:
    """A keep-alive HTTP client, safe to share between threads: idle
    connections wait in one pool (a few per host) and a call has one to itself
    while it runs, so no thread owns a socket past its call."""

    def __init__(
        self,
        sleep: Callable[[float], None] = _sleep_default,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sleep = sleep
        self._rng = rng
        self._clock = clock
        self._local = threading.local()
        self._lock = threading.Lock()
        self._idle: dict[tuple[str, str, int | None], list[tuple[Any, float]]] = {}
        self._all: list[http.client.HTTPConnection] = []
        self.connections_made = 0
        # Bytes of bodies sent and received over this client's calls (the wire,
        # not the disk: gzip counted as it travelled).
        self.bytes_in = 0
        self.bytes_out = 0
        # Told when a call waits to send again: (seconds, why); (0, "") after.
        self.on_wait: Callable[[float, str], None] | None = None
        self._is_view = False

    # -- connections -----------------------------------------------------

    def open_connections(self) -> int:
        """How many connections this client holds open (idle or in use)."""
        with self._lock:
            return len(self._all)

    def _connect(
        self, parts: urllib.parse.SplitResult, timeout: float
    ) -> http.client.HTTPConnection:
        host = parts.hostname or ""
        proxy = proxy_for(parts.geturl())
        conn: http.client.HTTPConnection
        proxy_headers: dict[str, str] = {}
        if proxy is not None and proxy.username:
            token = base64.b64encode(
                f"{urllib.parse.unquote(proxy.username)}:"
                f"{urllib.parse.unquote(proxy.password or '')}".encode()
            ).decode()
            proxy_headers["Proxy-Authorization"] = f"Basic {token}"
        if proxy is None:
            if parts.scheme == "https":
                conn = http.client.HTTPSConnection(
                    host, parts.port, timeout=timeout, context=ssl_context()
                )
            else:
                conn = http.client.HTTPConnection(host, parts.port, timeout=timeout)
        elif parts.scheme == "https":
            # A tunnel (CONNECT) to the server, then TLS to it through that.
            conn = http.client.HTTPSConnection(
                proxy.hostname or "",
                proxy.port or 80,
                timeout=timeout,
                context=ssl_context(),
            )
            conn.set_tunnel(host, parts.port or 443, headers=proxy_headers)
        else:
            # Plain http through a proxy: it is sent the whole address.
            conn = http.client.HTTPConnection(
                proxy.hostname or "", proxy.port or 80, timeout=timeout
            )
            conn.civex_via_proxy = proxy_headers or True  # type: ignore[attr-defined]
        conn.blocksize = BODY_BLOCK_BYTES
        with self._lock:
            self.connections_made += 1
            self._all.append(conn)
        return conn

    def _forget(self, conn: http.client.HTTPConnection) -> None:
        conn.close()
        with self._lock:
            if conn in self._all:
                self._all.remove(conn)

    def _checkout(
        self,
        parts: urllib.parse.SplitResult,
        timeout: float,
        fresh: bool,
        idle_limit: float = IDLE_SECONDS,
    ) -> tuple[http.client.HTTPConnection, bool]:
        """A connection for one call, and whether it is a reused one."""
        key = (parts.scheme, parts.hostname or "", parts.port)
        while not fresh:
            with self._lock:
                stack = self._idle.get(key)
                held = stack.pop() if stack else None
            if held is None:
                break
            conn, used = held
            if (
                self._clock() - used <= idle_limit
                and conn.sock is not None
                and not _server_hung_up(conn.sock)
            ):
                try:
                    conn.timeout = timeout
                    conn.sock.settimeout(timeout)
                    return conn, True
                except OSError:  # the socket is gone
                    pass
            self._forget(conn)
        return self._connect(parts, timeout), False

    def _checkin(
        self,
        parts: urllib.parse.SplitResult,
        conn: http.client.HTTPConnection,
        response: http.client.HTTPResponse,
        reuse: bool = True,
    ) -> None:
        """Keep a connection whose answer was read to its end, for the next
        call; close one the server closed, or past MAX_IDLE for the host."""
        key = (parts.scheme, parts.hostname or "", parts.port)
        if reuse and not response.will_close and response.isclosed():
            self._sweep()
            with self._lock:
                stack = self._idle.setdefault(key, [])
                # Only a connection this client still tracks (not one that
                # `close()` already let go of).
                if conn in self._all and len(stack) < MAX_IDLE_PER_HOST:
                    stack.append((conn, self._clock()))
                    return
        self._forget(conn)

    def _sweep(self) -> None:
        """Close idle connections nobody has used for longer than they are
        trusted: a client that lives as long as the process leaves none open."""
        now = self._clock()
        with self._lock:
            expired = []
            for stack in self._idle.values():
                keep = [(c, t) for c, t in stack if now - t <= IDLE_SECONDS]
                expired += [c for c, t in stack if now - t > IDLE_SECONDS]
                stack[:] = keep
        for conn in expired:
            self._forget(conn)

    def _drop_idle(self, parts: urllib.parse.SplitResult) -> None:
        """Close every idle connection to a host: one that went stale says the
        others sat as long and went the same way."""
        key = (parts.scheme, parts.hostname or "", parts.port)
        with self._lock:
            stale = self._idle.pop(key, [])
        for conn, _ in stale:
            self._forget(conn)

    def release(self) -> None:
        """A client that is done with its pass: idle connections nobody will
        use again are closed, the rest wait for the next pass."""
        self._sweep()

    def close(self) -> None:
        """Close every connection (a view only lets go: see `view`)."""
        if self._is_view:
            self.release()
            return
        with self._lock:
            conns = list(self._all)
            self._all.clear()
            self._idle.clear()
        for conn in conns:
            conn.close()

    # -- one request -----------------------------------------------------

    def _once(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: Any,
        timeout: float,
        stream: bool,
        fresh: bool = False,
        deadline: float | None = None,
        idle_limit: float = IDLE_SECONDS,
        pacer: Callable[[int], None] | None = None,
    ) -> Reply:
        """Send one request. What happened is left in `_local`: `reused` (a
        failure on a reused connection may only mean the server closed it) and
        `sent` (the whole request went out, so a failure after it leaves
        unknown whether the server acted). A streamed reply holds its
        connection until closed. `fresh` is a connection of its own, for a call
        that must not meet a stale one."""
        parts = urllib.parse.urlsplit(url)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        conn, reused = self._checkout(parts, timeout, fresh, idle_limit)
        self._local.reused = reused
        self._local.sent = False
        send_headers = dict(headers)
        via = getattr(conn, "civex_via_proxy", None)
        if via:
            target = url
            if isinstance(via, dict):
                send_headers.update(via)
        expired = threading.Event()
        timer: threading.Timer | None = None
        if deadline is not None:

            def cut() -> None:
                expired.set()
                sock = conn.sock
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

            timer = threading.Timer(deadline, cut)
            timer.daemon = True
            timer.start()
        try:
            if conn.sock is None:
                # Connecting (and a proxy tunnel) first, so a failure there is
                # known not to have sent anything.
                conn.connect()
                keep_alive(conn.sock)
            try:
                sending = body
                if pacer is not None and body is not None:
                    sending = _Paced(body, pacer)
                conn.request(method, target, body=sending, headers=send_headers)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # The server may have answered (413) and closed before the
                # body went: its answer is better than "broken pipe".
                if conn.sock is None:
                    raise
            self._local.sent = True
            self.bytes_out += _length_of(body, send_headers)
            response = conn.getresponse()
            if expired.is_set():  # (a cut answer can parse as a short one)
                raise socket.timeout("deadline")
            if stream and timer is not None:
                timer.cancel()
            if stream:
                return Reply(
                    response.status,
                    response.msg,
                    b"",
                    response,
                    lambda: self._checkin(parts, conn, response, True),
                    counted=self._count_in,
                )
            data = response.read()
            self.bytes_in += len(data)
            if timer is not None:
                timer.cancel()
            if expired.is_set():
                raise socket.timeout("deadline")
            self._checkin(parts, conn, response, True)
            if response.getheader("Content-Encoding", "").lower() == "gzip" and data:
                data = gzip.decompress(data)
            return Reply(response.status, response.msg, data)
        except BaseException as e:
            if timer is not None:
                timer.cancel()
            self._forget(conn)
            if expired.is_set() and isinstance(e, (OSError, http.client.HTTPException)):
                raise socket.timeout(f"no answer within {deadline:.0f} seconds") from e
            raise

    def _count_in(self, n: int) -> None:
        self.bytes_in += n

    def _wait(self, seconds: float, why: str) -> None:
        """Wait before sending again, telling `on_wait` first (and, when the
        wait is over, `on_wait(0, "")`), so a person can see it is waiting."""
        told = self.on_wait
        if told is not None:
            told(seconds, why)
        try:
            self._sleep(seconds)
        finally:
            if told is not None:
                told(0.0, "")

    def view(self) -> Wire:
        """Another client on the same connections: it shares the idle pool (so
        a pass reuses what an earlier one left open) but counts its own bytes,
        tells its own `on_wait`, and keeps its own bookkeeping per thread.
        `close()` of a view lets go of nothing: the pool belongs to this one."""
        other = Wire.__new__(Wire)
        other.__dict__.update(self.__dict__)
        other._local = threading.local()
        other.bytes_in = other.bytes_out = 0
        other.on_wait = None
        other._is_view = True
        return other

    def _local_reused(self) -> bool:
        return bool(getattr(self._local, "reused", False))

    def _local_sent(self) -> bool:
        return bool(getattr(self._local, "sent", False))

    # -- a call, with the status table -----------------------------------

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: Any = None,
        timeout: float = 60.0,
        prepare: Callable[[], None] | None = None,
        stream: bool = False,
        follow: str = "never",
        accept_gzip: bool = False,
        raise_for_status: bool = True,
        not_found: str | None = None,
        what: str = "the server",
        idempotent: bool | None = None,
        pacer: Callable[[int], None] | None = None,
    ) -> Reply:
        """Send a request and answer its reply, applying the status table.

        `prepare` is called before every attempt (rewind a body). `follow` is
        "never" (a 3xx is answered as it is), "same_host" (followed within the
        host, never from https down to http) or "strip_auth" (also to another
        host, without the `Authorization`). With `raise_for_status` (default) a
        failing answer is a `SyncError` (`status_error`); without it, the last
        answer is returned for the caller to read.

        `pacer` is asked for each block of the body before it is sent (the
        upload limit: `upload_pacer`).

        `idempotent` says whether sending the request twice is harmless
        (default: GET, HEAD, PUT and DELETE are, a POST is not). One that is
        not reuses only a connection used a moment ago (`POST_IDLE_SECONDS`), and is sent again only when the
        server said 429 or 503 or the request never went out: after a timeout
        or a 5xx it may have been acted on, and the caller must find out."""
        write_guard.check(f"{method} {url}")
        if idempotent is None:
            idempotent = method.upper() in ("GET", "HEAD", "PUT", "DELETE", "OPTIONS")
        send_headers = dict(headers or {})
        if accept_gzip:
            send_headers["Accept-Encoding"] = "gzip"
        status_retries = network_retries = 0
        waited = 0.0
        hops = 0
        while True:
            if prepare:
                prepare()
            try:
                reply = self._once(
                    method,
                    url,
                    send_headers,
                    body,
                    timeout,
                    stream,
                    idle_limit=IDLE_SECONDS if idempotent else POST_IDLE_SECONDS,
                    pacer=pacer,
                    deadline=deadline_for(
                        timeout, send_headers.get("Content-Length"), stream
                    ),
                )
            except (OSError, http.client.HTTPException) as e:
                if idempotent and reused_stale(e) and self._local_reused():
                    # The server closed an idle connection: not a failure to
                    # count. Its siblings are as old, so they all go, and the
                    # next attempt is on a new connection (which ends this).
                    self._drop_idle(urllib.parse.urlsplit(url))
                    continue
                problem = certificate_problem(urllib.error.URLError(e))
                if problem:
                    raise SyncError(
                        f"Could not reach {what}: {problem}", retryable=False
                    ) from e
                if not idempotent and self._local_sent():
                    raise SyncError(
                        f"Lost {what} while it was working on this: {_reason(e)}. "
                        "It may have done it; check before doing it again",
                        detail=str(e),
                    ) from e
                limit = (
                    MAX_TIMEOUT_RETRIES
                    if isinstance(e, socket.timeout)
                    else MAX_NETWORK_RETRIES
                )
                if network_retries >= limit:
                    raise SyncError(
                        f"Could not reach {what}: {_reason(e)}", detail=str(e)
                    ) from e
                wait = backoff_seconds(network_retries, self._rng)
                network_retries += 1
                waited += wait
                self._wait(wait, "the connection dropped")
                continue
            status = reply.status
            if status in _REDIRECTS and follow != "never" and hops < MAX_REDIRECTS:
                location = reply.header("Location")
                reply.close()
                new = urllib.parse.urljoin(url, location)
                old_p, new_p = urllib.parse.urlsplit(url), urllib.parse.urlsplit(new)
                if old_p.scheme == "https" and new_p.scheme != "https":
                    raise SyncError(
                        "The server redirected to an unencrypted address",
                        retryable=False,
                        status=status,
                    )
                same = (old_p.hostname, old_p.port) == (new_p.hostname, new_p.port)
                if not same:
                    if follow != "strip_auth":
                        raise SyncError(
                            "The server redirected to another address; the "
                            "session is not sent there",
                            retryable=False,
                            status=status,
                        )
                    send_headers.pop("Authorization", None)
                if status in (301, 302, 303):
                    method, body = ("GET" if method != "HEAD" else method), None
                    send_headers.pop("Content-Length", None)
                    send_headers.pop("Content-Type", None)
                url = new
                hops += 1
                continue
            if status < 400 or (status in _REDIRECTS):
                return reply
            again = retries(status) if idempotent else status in (429, 503)
            if again and status_retries < MAX_STATUS_RETRIES:
                after = parse_retry_after(reply.header("Retry-After"))
                wait = retry_wait(after, status_retries, self._rng)
                if waited + wait <= MAX_TOTAL_WAIT_SECONDS:
                    reply.close()
                    status_retries += 1
                    waited += wait
                    self._wait(
                        wait,
                        "the server is busy" if status in (429, 503) else "it failed",
                    )
                    continue
            if not raise_for_status:
                return reply
            if stream:
                reply.body = _drain(reply)
                reply.close()
            raise status_error(reply, not_found)


def _length_of(body: Any, headers: Mapping[str, str]) -> int:
    """How many bytes of body a request carried (its Content-Length, else the
    size of an in-memory body)."""
    value = headers.get("Content-Length")
    if value and value.isdigit():
        return int(value)
    if isinstance(body, (bytes, bytearray, memoryview)):
        return len(body)
    return 0


class _Paced:
    """A request body handed to the library a block at a time, each block
    asked of the upload pacer first. Reads from the body it wraps (a file-like
    one, or bytes); the library asks for `BODY_BLOCK_BYTES` at a time."""

    def __init__(self, body: Any, pace: Callable[[int], None]) -> None:
        self._pace = pace
        if isinstance(body, (bytes, bytearray, memoryview)):
            self._view: memoryview | None = memoryview(body)
            self._at = 0
            self._body: Any = None
        else:
            self._view = None
            self._body = body

    def read(self, n: int = -1) -> bytes:
        n = BODY_BLOCK_BYTES if n is None or n < 0 else min(n, BODY_BLOCK_BYTES)
        if self._view is not None:
            data = self._view[self._at : self._at + n].tobytes()
            self._at += len(data)
        else:
            assert self._body is not None
            data = self._body.read(n)
        if data:
            self._pace(len(data))
        return data  # type: ignore[no-any-return]


def deadline_for(timeout: float, length: str | None, stream: bool) -> float:
    """The most a request may take: the longer of its socket timeout and the
    base, plus its body's bytes at the slowest rate worth waiting for, plus
    (when the whole answer is read) time for the answer."""
    size = int(length) if length and length.isdigit() else 0
    seconds = max(timeout, DEADLINE_BASE_SECONDS) + size / DEADLINE_MIN_BYTES_PER_SECOND
    return seconds if stream else seconds + DEADLINE_ANSWER_SECONDS


def keep_alive(sock: Any) -> None:
    """Switch TCP keep-alive on for `sock`, with short probes where the
    platform lets them be set (best effort: the option names differ)."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in (
            ("TCP_KEEPIDLE", KEEPALIVE_IDLE_SECONDS),
            ("TCP_KEEPINTVL", KEEPALIVE_INTERVAL_SECONDS),
            ("TCP_KEEPCNT", KEEPALIVE_PROBES),
        ):
            option = getattr(socket, name, None)
            if option is not None:
                sock.setsockopt(socket.IPPROTO_TCP, option, value)
    except (OSError, AttributeError):
        pass


def _server_hung_up(sock: Any) -> bool:
    """Whether an idle socket has something to read: for a connection with
    nothing in flight that is the server's close (or noise): not reusable."""
    try:
        # poll() has no limit on the descriptor number (select() fails from
        # 1024 up); where there is none (Windows), selectors picks the best.
        with selectors.DefaultSelector() as chosen:
            chosen.register(sock, selectors.EVENT_READ)
            return bool(chosen.select(0))
    except (OSError, ValueError):
        return True


def reused_stale(error: BaseException) -> bool:
    return isinstance(error, _STALE)


def _drain(reply: Reply) -> bytes:
    try:
        return reply.read(65536)
    except Exception:  # noqa: BLE001
        return b""


def _reason(error: BaseException) -> str:
    return str(getattr(error, "reason", None) or error)


__all__ = [
    "Reply",
    "Wire",
    "backoff_seconds",
    "jittered",
    "parse_retry_after",
    "retry_wait",
    "status_error",
]
