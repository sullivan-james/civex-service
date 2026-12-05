"""Requests that cannot hang (C7): a total deadline however slowly bytes
trickle in, timeouts tried again, keep-alive on, a too-large push cut in two,
a pack that fails costs that pack alone, and a failure that is not a SyncError
backs off instead of being tried every two seconds."""

from __future__ import annotations

import random
import socket
import threading
import time
import uuid

import pytest

from civex.domain.sync import (
    DeviceCredentials,
    OpResult,
    PushResult,
    SessionGrant,
    SyncEntry,
    SyncError,
)
from civex.services import http_wire, sync_service
from civex.services.http_wire import Wire
from civex.services.sync_transport import HttpSyncTransport


class _Trickle:
    """Takes a request, then answers one byte every 50 ms for ever: no
    silence long enough for a socket timeout."""

    def __init__(self) -> None:
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.url = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        self.connections = 0
        self._stop = threading.Event()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._drip, args=(conn,), daemon=True).start()

    def _drip(self, conn: socket.socket) -> None:
        try:
            conn.recv(65536)
            for byte in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 10_000:
                if self._stop.is_set():
                    return
                conn.sendall(bytes([byte]))
                time.sleep(0.05)
        except OSError:
            pass
        finally:
            conn.close()

    def close(self) -> None:
        self._stop.set()
        self.listener.close()


@pytest.fixture()
def trickle():
    s = _Trickle()
    yield s
    s.close()


def test_a_request_that_trickles_ends_at_its_deadline(trickle, monkeypatch) -> None:
    monkeypatch.setattr(http_wire, "DEADLINE_BASE_SECONDS", 0.4)
    monkeypatch.setattr(http_wire, "DEADLINE_ANSWER_SECONDS", 0.0)
    monkeypatch.setattr(http_wire, "MAX_TIMEOUT_RETRIES", 0)
    started = time.monotonic()
    with pytest.raises(SyncError, match="Could not reach"):
        Wire(sleep=lambda s: None).request("GET", trickle.url + "/x", timeout=0.2)
    assert time.monotonic() - started < 2.0  # (a socket timeout alone: never, it drips)


def test_a_timeout_is_tried_again_three_times_with_a_pause(
    trickle, monkeypatch
) -> None:
    monkeypatch.setattr(http_wire, "DEADLINE_BASE_SECONDS", 0.3)
    monkeypatch.setattr(http_wire, "DEADLINE_ANSWER_SECONDS", 0.0)
    sleeps: list[float] = []
    with pytest.raises(SyncError):
        Wire(sleep=sleeps.append, rng=random.Random(1)).request(
            "GET", trickle.url + "/x", timeout=0.1
        )
    assert trickle.connections == 4  # the request and three more
    assert len(sleeps) == 3 and sleeps == sorted(sleeps)  # backing off


def test_a_post_that_went_out_is_not_sent_again_after_its_deadline(
    trickle, monkeypatch
) -> None:
    monkeypatch.setattr(http_wire, "DEADLINE_BASE_SECONDS", 0.3)
    monkeypatch.setattr(http_wire, "DEADLINE_ANSWER_SECONDS", 0.0)
    with pytest.raises(SyncError, match="may have done it"):
        Wire(sleep=lambda s: None).request(
            "POST", trickle.url + "/x", body=b"{}", timeout=0.1
        )
    assert trickle.connections == 1


def test_the_deadline_grows_with_the_body() -> None:
    small = http_wire.deadline_for(30.0, "1000", False)
    big = http_wire.deadline_for(30.0, str(1024**3), False)
    assert big - small > 30_000  # a GiB at the slowest rate worth waiting for
    assert (
        http_wire.deadline_for(30.0, None, True) < small
    )  # a streamed answer's body is not counted


def test_connections_have_keep_alive_on() -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        w = Wire()
        w.request("GET", f"http://127.0.0.1:{httpd.server_address[1]}/x")
        socks = [c.sock for conns in w._idle.values() for c, _ in conns]
        assert socks and all(
            s.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) for s in socks
        )
    finally:
        httpd.shutdown()
        w.close()


# -- a push the server calls too large ----------------------------------------


def _entry(n: int, op: str | None = None, width: int = 400) -> SyncEntry:
    entry = SyncEntry(
        id=uuid.uuid4(),
        action="create",
        entity_type="record",
        entity_id=uuid.uuid4(),
        old_data=None,
        new_data={"x": "a" * width},
        timestamp="2026-12-04T00:00:00+00:00",
        hlc="1",
    )
    if op is not None:
        entry.op = op
    return entry


class _Limit:
    """A server that takes at most `cap` serialized bytes in a push."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.pushes: list[int] = []

    def push(self, entries):
        self.pushes.append(len(entries))
        size = sum(len(__import__("json").dumps(e.to_dict())) for e in entries)
        if size > self.cap:
            raise SyncError("too large", retryable=False, status=413)
        return PushResult(
            [OpResult(op_id=e.id, status="applied") for e in entries],
            head_seq=len(self.pushes),
        )


def test_a_413_cuts_a_batch_by_bytes_and_sends_the_halves() -> None:
    entries = [_entry(n) for n in range(16)]
    each = len(__import__("json").dumps(entries[0].to_dict()))
    server = _Limit(cap=each * 4 + 10)
    result = sync_service._push_split(server, entries)
    assert [r.op_id for r in result.results] == [e.id for e in entries]
    assert max(n for n in server.pushes[1:]) <= 4 or server.pushes[0] == 16
    assert sum(1 for n in server.pushes if n <= 4) >= 4


def test_a_413_never_splits_an_action_and_gives_up_on_a_single_one() -> None:
    action = [_entry(i, op="a") for i in range(3)]
    with pytest.raises(SyncError) as e:
        sync_service._push_split(_Limit(cap=10), action)
    assert e.value.status == 413
    server = _Limit(cap=10**9)
    server.cap = 0
    with pytest.raises(SyncError):
        sync_service._push_split(server, [_entry(0)])


# -- a pack that fails costs that pack ----------------------------------------


def _transport() -> HttpSyncTransport:
    t = HttpSyncTransport("http://127.0.0.1:1", DeviceCredentials("d", "k", "a"))
    t._session = SessionGrant(token="t", expires_at=9_000_000_000, signature="s")
    t._capabilities = frozenset()
    return t


@pytest.mark.parametrize("status, stays_off", [(503, False), (500, False), (404, True)])
def test_a_failed_pack_download_falls_back_for_that_pack_only(
    monkeypatch, status, stays_off
) -> None:
    t = _transport()

    def refused(*a, **k):
        raise SyncError("no", retryable=False, status=status)

    monkeypatch.setattr(t, "_call", refused)
    shas = ["a" * 64, "b" * 64]
    answer = t.fetch_pack(shas)
    assert answer.alone == shas and not answer.files
    assert t._no_pack_downloads is stays_off


# -- a failure that is not a SyncError backs off ---------------------------------


def test_a_failure_that_is_not_a_sync_error_backs_off_in_both_loops() -> None:
    from .test_worker import Rig

    r = Rig()
    r.outcomes = [OSError("disk full")]
    assert r.tick() is None  # logged and waited on, not raised
    assert r.worker._failures == 1
    r.pending = 1
    assert r.tick(1) is None and r.calls == 1  # not at the next look

    r2 = Rig()
    r2.to_fetch = 3
    r2.fail_fetch = OSError("disk full")
    r2.sync_config.download_files = "all"
    r2.files_tick()
    assert len(r2.fetches) == 1
    r2.files_tick(1)  # a moment later: still waiting
    assert len(r2.fetches) == 1
    r2.fail_fetch = None
    r2.files_tick(sync_worker_max())
    assert len(r2.fetches) == 2


def sync_worker_max() -> float:
    from civex.services.sync_worker import MAX_BACKOFF

    return MAX_BACKOFF * 2
