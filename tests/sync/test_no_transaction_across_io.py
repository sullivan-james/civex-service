"""No database transaction is open while an authority waits on a client's body
or on its bucket. A request used to authenticate in a transaction and keep it
until the answer: a few slow uploaders then held every connection of a host's
pool idle. The real client and server over a socket, a bucket in memory, and a
count of the transactions open (every session of the process) taken each time
the server awaits body bytes or calls the bucket."""

# ruff: noqa: F811 - fixtures imported from test_bucket_batches
from __future__ import annotations

import os
import threading
from collections.abc import Iterator

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session


from .test_bucket_batches import (  # noqa: F401 - fixtures
    _cite,
    bucket,
    direct_server,
    streamed_server,
)


class OpenTransactions:
    """Which sessions have a transaction open right now, and what that was at
    each moment a body was awaited or the bucket was called."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: set[int] = set()
        self.seen: list[tuple[str, int]] = []

    @staticmethod
    def _server(session) -> bool:
        # (the client's own project is in the same process: its sessions do not
        # count)
        return "authority" in str(session.get_bind().url)

    def begun(self, session, transaction, connection) -> None:
        if self._server(session):
            with self._lock:
                self._open.add(id(session))

    def ended(self, session, transaction) -> None:
        if transaction.parent is None and self._server(session):
            with self._lock:
                self._open.discard(id(session))

    def note(self, what: str) -> None:
        with self._lock:
            self.seen.append((what, len(self._open)))

    def held(self, kinds: tuple[str, ...]) -> list[tuple[str, int]]:
        return [(w, n) for w, n in self.seen if n and w.startswith(kinds)]


@pytest.fixture()
def watch(monkeypatch: pytest.MonkeyPatch, bucket) -> Iterator[OpenTransactions]:
    w = OpenTransactions()
    event.listen(Session, "after_begin", w.begun)
    event.listen(Session, "after_transaction_end", w.ended)
    bucket.on_call = lambda name: w.note(f"bucket:{name}")

    # Every wait for the next bytes of a request body, wherever it is read.
    from starlette.requests import Request

    real_stream = Request.stream

    async def stream(self):
        chunks = real_stream(self).__aiter__()
        while True:
            w.note("body")  # about to wait for the next bytes
            try:
                chunk = await chunks.__anext__()
            except StopAsyncIteration:
                return
            yield chunk

    monkeypatch.setattr(Request, "stream", stream)
    yield w
    event.remove(Session, "after_begin", w.begun)
    event.remove(Session, "after_transaction_end", w.ended)


def _transport(project, url, invite):
    """A joined device's transport, driven one request at a time (so the count
    of open transactions is the one request's)."""
    laptop = project("laptop")
    assert laptop.sync_svc.connect(url, invite) == "empty"
    laptop.commit()
    return laptop.sync_svc._transport()


def _sources(contents: list[bytes]):
    import hashlib
    import io

    return [(hashlib.sha256(c).hexdigest(), io.BytesIO(c), len(c)) for c in contents]


def _await_noted(watch, kind):
    return [n for w, n in watch.seen if w.startswith(kind)]


def test_a_pack_holds_no_transaction_while_it_waits_for_bytes(
    project, streamed_server, bucket, watch
):
    url, invites, authority = streamed_server
    transport = _transport(project, url, invites[0])
    contents = [os.urandom(100 + i) for i in range(60)]
    items = _sources(contents)
    answer = transport.upload_pack(items)
    assert all(v is None for v in answer.values()) and len(answer) == 60
    for sha, _, _ in items:
        assert authority.file_svc.exists(sha)
    assert _await_noted(watch, "body"), "the pack's body was never awaited"
    assert watch.held(("body",)) == []


def test_one_file_holds_no_transaction_over_its_body_or_the_bucket(
    project, streamed_server, bucket, watch
):
    url, invites, authority = streamed_server
    transport = _transport(project, url, invites[0])
    items = _sources([os.urandom(300_000)])
    transport.upload_file(*items[0])
    assert authority.file_svc.exists(items[0][0])
    assert _await_noted(watch, "body") and _await_noted(watch, "bucket")
    assert watch.held(("body", "bucket")) == []


def test_direct_batches_hold_no_transaction_over_the_bucket(
    project, direct_server, bucket, watch, monkeypatch
):
    url, invites, authority = direct_server
    transport = _transport(project, url, invites[0])
    items = _sources([os.urandom(500 + i) for i in range(12)])
    answer = transport.upload_direct_batch(items)
    assert all(v is None for v in answer.values()), answer
    for sha, _, _ in items:
        assert authority.file_svc.exists(sha)
    assert _await_noted(watch, "bucket")
    assert watch.held(("bucket",)) == []


def test_a_download_holds_no_transaction_while_the_bytes_go_out(
    project, streamed_server, bucket, watch
):
    url, invites, authority = streamed_server
    transport = _transport(project, url, invites[0])
    items = _sources([os.urandom(70_000)])
    transport.upload_file(*items[0])
    watch.seen.clear()
    got = b"".join(transport.file_chunks(items[0][0]))
    assert len(got) == 70_000
    assert _await_noted(watch, "bucket")
    assert watch.held(("bucket",)) == []


def test_a_push_holds_no_transaction_while_its_body_is_read(
    project, streamed_server, bucket, watch
):
    url, invites, _ = streamed_server
    transport = _transport(project, url, invites[0])
    watch.seen.clear()
    transport.push([])
    assert _await_noted(watch, "body")
    assert watch.held(("body",)) == []
