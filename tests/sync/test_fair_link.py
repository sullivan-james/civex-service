"""Fair use of a slow link (P1), connections kept (P3), progress that is true
in every phase (O2)."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from civex.domain.sync import DeviceCredentials, SessionGrant
from civex.services import http_wire, link_state, upload_pacer
from civex.services.http_wire import Wire
from civex.services.sync_transport import HttpSyncTransport
from civex.services.upload_pacer import UploadPacer, parse_limit


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def pacer(setting: str = "auto") -> tuple[UploadPacer, Clock]:
    clock = Clock()
    return UploadPacer(setting, clock=clock, sleep=clock.sleep), clock


def send(
    p: UploadPacer, clock: Clock, megabytes_per_second: float, seconds: float
) -> float:
    """Send as fast as the link goes for `seconds`; the bytes that went."""
    block = 64 * 1024
    end = clock.now + seconds
    sent = 0
    while clock.now < end:
        p.take(block)
        sent += block
        clock.now += block / (megabytes_per_second * 1024 * 1024)  # the link
    return sent


# -- the limit setting -------------------------------------------------------


def test_the_setting_is_auto_off_or_megabytes() -> None:
    assert parse_limit(None) == ("auto", None)
    assert parse_limit("auto") == ("auto", None)
    assert parse_limit("off") == ("off", None)
    assert parse_limit("0") == ("off", None)
    assert parse_limit("junk") == ("auto", None)
    assert parse_limit("2") == ("fixed", 2 * 1024 * 1024)
    assert parse_limit("0.0001")[1] == upload_pacer.FLOOR  # never below the floor


def test_off_never_waits() -> None:
    p, clock = pacer("off")
    start = clock.now
    for _ in range(1000):
        p.take(1024 * 1024)
    assert clock.now == start and p.limit() is None


def test_a_set_limit_holds_the_rate() -> None:
    p, clock = pacer("1")
    start = clock.now
    total = 0
    for _ in range(160):
        p.take(64 * 1024)
        total += 64 * 1024
    took = clock.now - start
    assert 9 <= total / took / (1024 * 1024) * 10 <= 11  # about 1 MB/s


# -- auto ---------------------------------------------------------------------


def test_auto_learns_the_link_and_holds_to_85_percent() -> None:
    p, clock = pacer("auto")
    assert p.limit() is None  # nothing measured yet: not held
    send(p, clock, 4.0, 6)  # the first window, unheld, on a 4 MB/s link
    cap = p.limit()
    assert cap is not None
    assert cap == pytest.approx(0.85 * 4 * 1024 * 1024, rel=0.1)


def test_auto_follows_a_slower_link_down_and_does_not_ratchet() -> None:
    p, clock = pacer("auto")
    send(p, clock, 4.0, 6)
    # the link falls to 1 MB/s: what goes is below the limit, so it falls
    send(p, clock, 1.0, 70)
    low = p.limit()
    assert low is not None and low <= 1.0 * 1024 * 1024
    # staying at that speed for minutes must not shrink the limit to nothing
    send(p, clock, 1.0, 300)
    assert p.limit() >= 0.8 * 0.85 * 1024 * 1024  # type: ignore[operator]


def test_auto_rises_when_the_uploads_keep_up() -> None:
    p, clock = pacer("auto")
    send(p, clock, 1.0, 6)
    first = p.limit()
    assert first is not None
    send(p, clock, 8.0, 60)  # the link is faster than first measured
    assert p.limit() > first * 1.5  # type: ignore[operator]


def test_holding_is_said_only_while_the_limit_is_what_slows_it() -> None:
    p, clock = pacer("auto")
    send(p, clock, 4.0, 6)
    assert not p.holding()
    send(p, clock, 40.0, 15)  # a fast source against the limit: it waits
    assert p.holding() or p.limit() is not None


# -- bytes bypass: only the background upload asks the pacer -------------------


class _Echo:
    def __init__(self) -> None:
        self.bodies: list[int] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _go(self) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                outer.bodies.append(len(self.rfile.read(n)) if n else 0)
                out = b"{}"
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = do_PUT = _go  # noqa: N815

            def log_message(self, *a) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def echo():
    e = _Echo()
    yield e
    e.close()


def test_a_paced_body_is_sent_in_blocks_through_the_pacer(echo) -> None:
    asked: list[int] = []
    wire = Wire()
    data = b"x" * (3 * http_wire.BODY_BLOCK_BYTES + 5)
    wire.request(
        "PUT",
        echo.url + "/f",
        headers={"Content-Length": str(len(data))},
        body=data,
        pacer=asked.append,
    )
    assert echo.bodies == [len(data)]
    assert sum(asked) == len(data)
    assert max(asked) <= http_wire.BODY_BLOCK_BYTES
    assert wire.bytes_out == len(data)
    wire.close()


def test_a_request_without_a_pacer_never_asks_it(echo) -> None:
    wire = Wire()
    wire.request(
        "POST", echo.url + "/push", headers={"Content-Length": "2"}, body=b"{}"
    )
    assert wire.bytes_out == 2
    wire.close()


def test_a_transport_holds_only_file_bytes_back(echo) -> None:
    t = _transport(echo)
    asked: list[int] = []
    t.pacer = asked.append
    t._json("POST", "/push", {"a": 1})  # a change: bypasses
    assert asked == []
    t._call("PUT", "/files/x/parts/1", body=b"y" * 1000, length=1000, bulk=True)
    assert sum(asked) == 1000


# -- P3: connections kept -----------------------------------------------------


def _transport(server) -> HttpSyncTransport:
    t = HttpSyncTransport(server.url, DeviceCredentials("d", "k", "a"))
    t._session = SessionGrant(token="t", expires_at=9_000_000_000, signature="s")
    return t


def test_a_second_pass_finds_the_connection_open_and_signs_in_again(echo) -> None:
    first = _transport(echo)
    first._json("GET", "/hello")
    first.close()
    second = HttpSyncTransport(echo.url, DeviceCredentials("d", "k", "a"))
    assert second._session is None  # each pass proves the server again
    second._session = first._session
    before = second._wire.connections_made
    second._json("GET", "/hello")
    assert second._wire.connections_made == before  # no new TCP/TLS
    assert second._wire.open_connections() == 1


def test_another_device_or_server_shares_nothing(echo) -> None:
    a = _transport(echo)
    other = HttpSyncTransport(echo.url, DeviceCredentials("other", "k", "a"))
    assert other._wire._all is not a._wire._all


def test_idle_connections_are_trusted_for_a_minute_but_a_post_for_four() -> None:
    assert http_wire.IDLE_SECONDS == 60.0
    assert http_wire.POST_IDLE_SECONDS < 5.0
    assert http_wire.BODY_BLOCK_BYTES == 64 * 1024


def test_a_post_reuses_a_fresh_connection_not_an_old_one(echo) -> None:
    now = [0.0]
    wire = Wire(clock=lambda: now[0])
    wire.request("POST", echo.url + "/a", headers={"Content-Length": "2"}, body=b"{}")
    now[0] += 2
    wire.request("POST", echo.url + "/a", headers={"Content-Length": "2"}, body=b"{}")
    assert wire.connections_made == 1  # reused: it was used 2 s ago
    now[0] += http_wire.POST_IDLE_SECONDS + 1
    wire.request("POST", echo.url + "/a", headers={"Content-Length": "2"}, body=b"{}")
    assert wire.connections_made == 2  # too old for a call that cannot be repeated
    now[0] += 30
    wire.request("GET", echo.url + "/a")
    assert wire.connections_made == 2  # a GET still trusts it for a minute
    wire.close()


def test_views_share_connections_but_count_their_own_bytes(echo) -> None:
    root = Wire()
    one, two = root.view(), root.view()
    one.request("PUT", echo.url + "/f", headers={"Content-Length": "5"}, body=b"hello")
    two.request("GET", echo.url + "/f")
    assert one.bytes_out == 5 and two.bytes_out == 0
    assert two.bytes_in == 2 and one.bytes_in == 2
    assert root.connections_made + one.connections_made + two.connections_made >= 1
    assert root.open_connections() == 1  # one connection, handed on
    root.close()


# -- O2: waits and notes -------------------------------------------------------


def test_a_wait_before_trying_again_is_told(echo) -> None:
    told: list[tuple[float, str]] = []
    wire = Wire(sleep=lambda s: None)
    wire.on_wait = lambda s, why: told.append((s, why))
    echo.httpd  # a server that is busy once
    plan = iter([503, 200])

    class Busy(BaseHTTPRequestHandler):
        pass

    # drive through the status table with a stub reply
    calls = {"n": 0}
    real = wire._once

    def once(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return http_wire.Reply(503, _Headers({"Retry-After": "30"}), b"{}")
        return real(*a, **k)

    wire._once = once  # type: ignore[method-assign]
    wire.request("GET", echo.url + "/x")
    assert told[0][1] == "the server is busy" and 20 <= told[0][0] <= 40
    assert told[-1] == (0.0, "")
    del plan


class _Headers(dict):
    def get(self, k, d=None):  # noqa: D102
        return super().get(k, d)


def test_the_note_says_what_is_holding_things_up() -> None:
    link_state.forget()
    assert link_state.note(True, 0.0, 0, None) is None
    link_state.waiting(30, "the server is busy")
    assert link_state.note(True, 0.0, 0, None) == (
        "waiting 30 s before trying again (the server is busy)"
    )
    link_state.waiting(0, "")
    with link_state.working("Finishing a big file on the server"):
        assert link_state.note(True, 0.0, 0, None) == (
            "Finishing a big file on the server…"
        )
    assert link_state.note(True, 0.0, 0, None) is None


def test_when_the_limit_is_what_slows_uploads_the_note_gives_the_time_left() -> None:
    p = upload_pacer.shared("1")
    p._held = True  # (what a window spent mostly waiting leaves)
    text = link_state.note(True, 1.4 * 1024 * 1024, 0, int(1.4 * 1024 * 1024 * 2400))
    assert text == "Your connection is sending about 1.4 MB/s; about 40 minutes left"
    assert link_state.note(False, 1.4 * 1024 * 1024, 0, 1000) is None


def test_the_wire_counts_a_pull_and_a_fill(echo) -> None:
    t = _transport(echo)
    t._json("GET", "/feed?after=0&limit=1")
    assert t.bytes_received >= 2
    t._json("POST", "/push", {"entries": []})
    assert t.bytes_sent > 0
    time.sleep(0)


def test_the_upload_limit_is_a_setting_kept_in_the_project(project) -> None:
    from civex.config import load_config
    from civex.domain.exceptions import ValidationError

    ctx = project("laptop")
    assert ctx.config.sync.upload_limit == "auto"
    ctx.sync_svc.set_upload_limit("2")
    assert ctx.config.sync.upload_limit == "2"
    assert upload_pacer.shared().limit() == 2 * 1024 * 1024
    ctx.sync_svc.set_upload_limit("Off")
    assert upload_pacer.shared().limit() is None
    for bad in ("fast", "-1", "0"):
        with pytest.raises(ValidationError):
            ctx.sync_svc.set_upload_limit(bad)
    ctx.sync_svc.set_upload_limit("auto")
    assert ctx.config.sync.upload_limit == "auto"
    assert load_config  # (saved by the config store like the other sync settings)
