"""Big transfers to and from a bucket that stop part way carry on from where
they stopped (C4 uploads, C5 downloads): the real client, the real server over
a socket, a bucket in memory (`FakeS3`) with faults injected."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from civex.testing.fake_s3 import FakeS3

from civex.config import load_config_at
from civex.context import build_local_context
from civex.domain.sync import SyncError
from civex.project import scaffold_project
from civex.repositories.s3 import store as s3_module
from civex.services import sync_service, sync_transport
from civex.testing import build_study, serve

PART = 1024


@pytest.fixture()
def bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeS3]:
    fake = FakeS3(serve=True)
    monkeypatch.setattr(s3_module, "boto_client", lambda cfg: fake)
    yield fake
    fake.close()


@pytest.fixture()
def server(bucket: FakeS3, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "authority"
    scaffold_project(root, db_url=f"sqlite:///{(root / 'civex.db').as_posix()}")
    toml = root / "_civex" / "config.toml"
    toml.write_text(
        toml.read_text()
        + "\n[sync]\nserve = true\n"
        + '\n[store.s3]\nbucket = "lab"\nprefix = "projects/study"\n'
    )
    authority = build_local_context(load_config_at(root))
    previous = os.getcwd()
    os.chdir(root)
    _, invite = authority.device_keys.invite("laptop")
    _, invite2 = authority.device_keys.invite("phone")
    authority.commit()
    monkeypatch.setattr(s3_module, "SINGLE_PUT_MAX", 64)
    monkeypatch.setattr(s3_module, "_part_size", lambda size: PART)
    monkeypatch.setattr(sync_service, "LARGE_FILE_BYTES", 1000)
    monkeypatch.setattr(sync_transport, "DIRECT_PACK_FILE_MAX", 1000)

    from civex.server.app import create_app

    try:
        with serve(create_app()) as url:
            yield url, (invite, invite2), authority
    finally:
        authority.close()
        os.chdir(previous)


def _laptop_with(project, url, invite, content: bytes):
    laptop = project("laptop")
    record = build_study(laptop)
    laptop.schema_svc.add_field("encounter", "raw", "file")
    ref = laptop.file_svc.store_bytes(content, "raw.bin")
    laptop.record_svc.update(str(record.id), {"raw": ref.to_dict()})
    laptop.commit()
    assert laptop.sync_svc.connect(url, invite) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    return laptop, ref


def _incoming(ctx) -> Path:
    return ctx.config.civex_dir / "incoming"


def test_an_interrupted_upload_sends_only_the_parts_storage_lacks(
    project, server, bucket, monkeypatch
):
    url, (invite, _), authority = server
    content = os.urandom(PART * 6 + 5)  # seven parts
    laptop, ref = _laptop_with(project, url, invite, content)

    real = sync_transport.HttpSyncTransport._put_to_storage
    sent = []

    def breaks_after_three(self, u, headers, body, size):
        sent.append(size)
        if len(sent) > 3:
            raise SyncError("The line dropped", retryable=False)
        return real(self, u, headers, body, size)

    monkeypatch.setattr(
        sync_transport.HttpSyncTransport, "_put_to_storage", breaks_after_three
    )
    try:
        laptop.sync_svc.send_files()
    except SyncError:
        pass
    laptop.commit()
    assert not authority.file_svc.exists(ref.sha256)
    assert (_incoming(laptop) / f"{ref.sha256}.upload.json").exists()
    [(_, held)] = [(k, v) for k, v in bucket.uploads.items()]
    assert len(held["parts"]) == 3

    # The next try: no new upload, only the four parts that are missing.
    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_put_to_storage", real)
    bucket.part_puts.clear()
    bucket.calls.clear()
    laptop.sync_svc.send_files()
    laptop.commit()
    assert authority.file_svc.retrieve(ref.sha256) == content
    # (The one multipart upload now is the server's own copy into place.)
    assert bucket.calls.count("create_multipart_upload") == 1
    assert "list_parts" in bucket.calls
    assert len(bucket.part_puts) == 4
    assert not (_incoming(laptop) / f"{ref.sha256}.upload.json").exists()


def test_a_part_url_that_expires_is_asked_for_again(
    project, server, bucket, monkeypatch
):
    url, (invite, _), authority = server
    content = os.urandom(PART * 5)
    laptop, ref = _laptop_with(project, url, invite, content)
    bucket.expire_at_put = 3  # every URL made so far goes stale mid-upload
    laptop.sync_svc.send_files()
    laptop.commit()
    assert authority.file_svc.retrieve(ref.sha256) == content
    assert len(bucket.part_puts) > 5  # the refused ones went again, on fresh URLs
    # the upload that was begun and the server's own copy into place: no third
    assert bucket.calls.count("create_multipart_upload") == 2


def test_an_upload_the_bucket_dropped_starts_over(project, server, bucket, monkeypatch):
    url, (invite, _), authority = server
    content = os.urandom(PART * 4)
    laptop, ref = _laptop_with(project, url, invite, content)
    real = sync_transport.HttpSyncTransport._put_to_storage
    n = []

    def breaks(self, u, headers, body, size):
        n.append(1)
        if len(n) > 1:
            raise SyncError("The line dropped", retryable=False)
        return real(self, u, headers, body, size)

    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_put_to_storage", breaks)
    try:
        laptop.sync_svc.send_files()
    except SyncError:
        pass
    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_put_to_storage", real)
    bucket.uploads.clear()  # swept by the bucket
    laptop.sync_svc.send_files()
    laptop.commit()
    assert authority.file_svc.retrieve(ref.sha256) == content
    assert not (_incoming(laptop) / f"{ref.sha256}.upload.json").exists()


def test_a_download_that_stops_resumes_from_the_ranges_that_arrived(
    project, server, bucket, monkeypatch
):
    url, (invite, invite2), authority = server
    content = os.urandom(10_000)
    laptop, ref = _laptop_with(project, url, invite, content)
    laptop.sync_svc.send_files()
    laptop.commit()

    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()

    # The connection to the bucket dies after four ranges, whatever is asked.
    real = sync_transport.HttpSyncTransport._open_range
    asked = []

    def dies(self, sha, first, last):
        asked.append(first)
        if len(asked) > 4:
            raise SyncError("The line dropped", retryable=False)
        return real(self, sha, first, last)

    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_open_range", dies)
    try:
        phone.sync_svc.fetch_file(ref.sha256)
    except SyncError:
        pass
    part = _incoming(phone) / f"{ref.sha256}.part"
    assert part.exists() and part.stat().st_size == 10_000  # in the project, not /tmp
    assert (_incoming(phone) / f"{ref.sha256}.part.json").exists()

    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_open_range", real)
    bucket.gets.clear()
    assert phone.sync_svc.fetch_file(ref.sha256) is True
    assert phone.file_svc.retrieve(ref.sha256) == content
    ranges = [r for _, r in bucket.gets if r]
    assert len(ranges) < 10  # not all ten again: the first ones were kept
    assert not part.exists()  # checked and stored: nothing left behind


def test_ranges_that_arrive_after_another_failed_are_kept(
    project, server, bucket, monkeypatch
):
    """One range fails at once while others are still coming down: those are
    whole and on disk when they land, and the next try does not ask for them
    again. (They were dropped: a failure elsewhere threw away every range that
    finished after it, so a line that dropped once could cost the whole file.)"""
    url, (invite, invite2), authority = server
    content = os.urandom(10_000)
    laptop, ref = _laptop_with(project, url, invite, content)
    laptop.sync_svc.send_files()
    laptop.commit()

    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()

    real = sync_transport.HttpSyncTransport._open_range

    def one_dies(self, sha, first, last):
        if first == 1024:
            raise SyncError("The line dropped", retryable=False)
        time.sleep(0.2)  # still on its way when the failure is known
        return real(self, sha, first, last)

    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_open_range", one_dies)
    with pytest.raises(SyncError):
        phone.sync_svc.fetch_file(ref.sha256)

    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_open_range", real)
    bucket.gets.clear()
    assert phone.sync_svc.fetch_file(ref.sha256) is True
    assert phone.file_svc.retrieve(ref.sha256) == content
    ranges = [r for _, r in bucket.gets if r]
    # Asked again: the first (every try begins with it), the one that failed,
    # and any not yet begun when it failed. Not the ones that were on their way.
    assert "bytes=1024-2047" in ranges
    assert "bytes=2048-3071" not in ranges and "bytes=3072-4095" not in ranges
    assert len(ranges) < 6


def test_a_resumed_download_that_is_wrong_is_dropped_and_fetched_again(
    project, server, bucket, monkeypatch
):
    url, (invite, invite2), authority = server
    content = os.urandom(10_000)
    laptop, ref = _laptop_with(project, url, invite, content)
    laptop.sync_svc.send_files()
    laptop.commit()
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()
    # A leftover from an earlier try whose bytes are not the file's.
    incoming = _incoming(phone)
    incoming.mkdir(parents=True, exist_ok=True)
    (incoming / f"{ref.sha256}.part").write_bytes(b"x" * 10_000)
    (incoming / f"{ref.sha256}.part.json").write_text(
        '{"base": "%s", "total": 10000, "step": 1024, "done": [0,1024,2048,3072,'
        "4096,5120,6144,7168,8192,9216]}" % url.rstrip("/")
    )
    with pytest.raises(SyncError):
        phone.sync_svc.fetch_file(ref.sha256)
    assert not (incoming / f"{ref.sha256}.part").exists()  # not kept: wrong
    assert phone.sync_svc.fetch_file(ref.sha256) is True
    assert phone.file_svc.retrieve(ref.sha256) == content
