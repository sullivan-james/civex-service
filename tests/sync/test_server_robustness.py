# ruff: noqa: F811 - fixtures imported from test_bucket_batches
"""An authority that keeps working while its bucket is slow, and tells a device
what a busy bucket means: nothing blocks the event loop (a slow bucket call
stalls no other request), and SlowDown past the retries is a 503 with
`Retry-After`, not a 507 "volume unavailable"."""

from __future__ import annotations

import hashlib
import io
import os
import threading
import time
import urllib.error
import urllib.request

from civex.repositories.s3 import store as s3_module
from civex.services.sync_transport import API

from .test_bucket_batches import bucket, direct_server, streamed_server  # noqa: F401


def _transport(project, url, invite):
    laptop = project("laptop")
    assert laptop.sync_svc.connect(url, invite) == "empty"
    laptop.commit()
    return laptop.sync_svc._transport()


def _put(transport, sha: str, data: bytes):
    """A raw PUT of a file: (status, headers)."""
    request = urllib.request.Request(
        f"{transport._base}{API}/files/{sha}",
        data=data,
        method="PUT",
        headers={
            **transport._headers("application/octet-stream"),
            "Authorization": f"Bearer {transport._token()}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return reply.status, reply.headers
    except urllib.error.HTTPError as e:
        return e.code, e.headers


def test_a_slow_bucket_call_does_not_stop_other_requests(
    project, streamed_server, bucket
):
    url, invites, authority = streamed_server
    transport = _transport(project, url, invites[0])
    data = os.urandom(200_000)
    sha = hashlib.sha256(data).hexdigest()
    in_bucket = threading.Event()
    bucket.delay = 1.5

    def noting(name: str) -> None:
        if name in ("put_object", "upload_file"):
            in_bucket.set()

    bucket.on_call = noting
    result: list[object] = []
    worker = threading.Thread(
        target=lambda: result.append(
            transport.upload_file(sha, io.BytesIO(data), len(data))
        )
    )
    worker.start()
    try:
        assert in_bucket.wait(10), "the upload never reached the bucket"
        began = time.monotonic()
        transport.hello()  # another request, while the bucket is being slow
        answered_in = time.monotonic() - began
    finally:
        worker.join(30)
    # The bucket call takes 1.5 s: on the event loop it held this up for that
    # long, now it is on a worker thread.
    assert answered_in < 0.75, answered_in
    assert authority.file_svc.exists(sha)


def test_a_bucket_that_says_slow_down_for_good_is_a_503_with_retry_after(
    project, streamed_server, bucket, monkeypatch
):
    url, invites, authority = streamed_server
    transport = _transport(project, url, invites[0])
    monkeypatch.setattr(s3_module, "S3_BUSY_RETRY_AFTER_SECONDS", 7)
    data = os.urandom(5000)
    sha = hashlib.sha256(data).hexdigest()
    bucket.fail_next("upload_file", "SlowDown", times=50)
    status, headers = _put(transport, sha, data)
    assert status == 503, status
    assert headers["Retry-After"] == "7"
    assert not authority.file_svc.exists(sha)
    # ... and when the bucket is itself again, the same upload goes in.
    bucket.faults.clear()
    status, _ = _put(transport, sha, data)
    assert status == 204
    assert authority.file_svc.exists(sha)


def test_a_bucket_that_cannot_be_reached_is_still_a_507(
    project, streamed_server, bucket
):
    url, invites, authority = streamed_server
    transport = _transport(project, url, invites[0])
    data = os.urandom(5000)
    sha = hashlib.sha256(data).hexdigest()
    bucket.fail_next("upload_file", "AccessDenied", times=50)
    status, headers = _put(transport, sha, data)
    assert status == 507, status
    assert headers.get("Retry-After") is None
