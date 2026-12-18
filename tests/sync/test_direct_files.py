"""An authority whose files are in a bucket (`direct_files`): a device's files
go straight from it to the bucket and come straight back, with the authority
only saying where and recording what arrived. The real client, the real
server over a socket, and a bucket in memory with an HTTP front standing in
for S3 (`tests/fake_s3.py`)."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from civex.testing.fake_s3 import FakeS3

from civex.config import load_config_at
from civex.context import build_local_context
from civex.domain.sync import DIRECT_FILES
from civex.project import scaffold_project
from civex.repositories.local import inventory
from civex.repositories.s3 import store as s3_module
from civex.services import sync_service, sync_transport

from civex.testing import build_study, principal, serve


def _authority(tmp_path: Path, fake: FakeS3, direct: bool = True):
    root = tmp_path / "authority"
    scaffold_project(root, db_url=f"sqlite:///{(root / 'civex.db').as_posix()}")
    toml = root / "_civex" / "config.toml"
    toml.write_text(
        toml.read_text()
        + "\n[sync]\nserve = true\n"
        + '\n[store.s3]\nbucket = "lab"\nprefix = "projects/study"\n'
        + ("" if direct else "direct = false\n")
    )
    return root, build_local_context(load_config_at(root))


@pytest.fixture()
def bucket(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeS3]:
    fake = FakeS3(serve=True)
    monkeypatch.setattr(s3_module, "boto_client", lambda cfg: fake)
    yield fake
    fake.close()


@pytest.fixture(params=[True, False], ids=["direct", "streamed"])
def server(request, bucket: FakeS3, tmp_path: Path):
    """The authority over a socket, its files in the bucket: once handing out
    URLs, once (direct = false) taking the bytes itself."""
    root, authority = _authority(tmp_path, bucket, direct=request.param)
    previous = os.getcwd()
    os.chdir(root)
    _, invite = authority.device_keys.invite("laptop")
    _, invite2 = authority.device_keys.invite("phone")
    authority.commit()

    from civex.server.app import create_app

    try:
        with serve(create_app()) as url:
            yield url, (invite, invite2), authority, request.param
    finally:
        authority.close()
        os.chdir(previous)


def _with_file(ctx, record, content: bytes):
    ctx.schema_svc.add_field("encounter", "scan", "file")
    ref = ctx.file_svc.store_bytes(content, "scan.bin")
    ctx.record_svc.update(str(record.id), {"scan": ref.to_dict()})
    ctx.commit()
    return ref


def test_files_go_between_a_device_and_the_bucket(project, server, bucket, monkeypatch):
    url, (invite, invite2), authority, direct = server
    # Small enough for one PUT; the second is sent in parts.
    monkeypatch.setattr(s3_module, "SINGLE_PUT_MAX", 64)
    monkeypatch.setattr(s3_module, "PART_SIZE", 1024)
    monkeypatch.setattr(sync_service, "LARGE_FILE_BYTES", 1000)  # the 3 KB one is big
    # Only files up to 1000 bytes go in packs; the 3 KB one goes straight.
    monkeypatch.setattr(sync_transport, "DIRECT_PACK_FILE_MAX", 1000)
    laptop = project("laptop")
    record = build_study(laptop)
    small = _with_file(laptop, record, b"a small scan")
    assert laptop.sync_svc.connect(url, invite) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.commit()

    key = f"projects/study/{small.sha256[:2]}/{small.sha256[2:]}"
    assert bucket.objects[("lab", key)][0] == b"a small scan"
    assert authority.file_svc.exists(small.sha256)
    # A small file goes in a pack through the authority, which puts it in the
    # bucket itself (it hashed the bytes), whether or not it hands out URLs.
    assert {"upload_file", "put_object"} & set(bucket.calls)

    big = bytes(range(256)) * 12 + b"!"  # 3073 bytes: four parts of 1024
    laptop.schema_svc.add_field("encounter", "raw", "file")
    ref = laptop.file_svc.store_bytes(big, "raw.bin")
    laptop.record_svc.update(
        str(record.id), {"scan": small.to_dict(), "raw": ref.to_dict()}
    )
    laptop.commit()
    bucket.calls.clear()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.commit()
    assert authority.file_svc.retrieve(ref.sha256) == big
    unverified = inventory.unverified(authority._session, "s3", "", 10)
    if direct:
        assert "complete_multipart_upload" in bucket.calls
        # In parts, staged: read back and checked as a whole before it was
        # copied to its own key, so nothing waits to be verified.
        assert {"copy_object", "upload_part_copy"} & set(bucket.calls)
        assert not [k for _, k in bucket.objects if "/incoming/" in k]
    assert unverified == []
    assert laptop.sync_svc.status().files_to_send == 0

    # Another device gets the files back: from the bucket itself when the
    # authority points there (a 307), else streamed by the authority.
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()
    assert phone.sync_svc.fetch_file(ref.sha256) is True
    assert phone.file_svc.retrieve(ref.sha256) == big
    assert phone.sync_svc.fetch_file(small.sha256) is True
    assert phone.file_svc.retrieve(small.sha256) == b"a small scan"
    assert phone.sync_svc.fetch_file(hashlib.sha256(b"never sent").hexdigest()) is False


def test_the_authority_says_whether_it_offers_direct_files(server):
    url, (invite, _), authority, direct = server
    hello = authority.authority_svc.hello(principal(authority, "laptop"), 2)
    assert (DIRECT_FILES in hello.capabilities) is direct


def test_a_big_file_comes_from_the_bucket_in_ranges_at_once(
    project, server, bucket, monkeypatch
):
    """A file the authority sends the device to the bucket for comes in
    ranges, several at a time, each straight from the bucket on the one URL;
    a URL that expires part way is asked for again."""
    url, (invite, invite2), authority, direct = server
    if not direct:
        pytest.skip("only a bucket's presigned download")
    monkeypatch.setattr(s3_module, "SINGLE_PUT_MAX", 1 << 20)
    laptop = project("laptop")
    record = build_study(laptop)
    content = os.urandom(10_000)
    ref = _with_file(laptop, record, content)
    assert laptop.sync_svc.connect(url, invite) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.commit()

    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()
    bucket.gets.clear()
    bucket.expire_at_get = 4  # the URL expires after a few ranges
    assert phone.sync_svc.fetch_file(ref.sha256) is True
    assert phone.file_svc.retrieve(ref.sha256) == content

    key = f"projects/study/{ref.sha256[:2]}/{ref.sha256[2:]}"
    asked = [r for k, r in bucket.gets if k == key]
    assert None not in asked  # never the whole file on one connection
    wanted = {
        f"bytes={at}-{min(at + 1024, 10_000) - 1}" for at in range(0, 10_000, 1024)
    }
    assert wanted <= set(asked)  # every range, straight from the bucket
    # Those on their way when it expired were asked again, on a fresh URL.
    again = len(asked) - len(wanted)
    assert 1 <= again <= sync_transport.DOWNLOAD_PART_THREADS


def test_an_older_desktop_is_refused_a_direct_upload_before_it_sends(
    project, server, bucket, monkeypatch
):
    """A device from before staged uploads could never finish one (it sends no
    ticket): it is told to update at once, not after sending the bytes."""
    url, (invite, _), authority, direct = server
    if not direct:
        pytest.skip("only where uploads go straight to the bucket")
    laptop = project("laptop")
    record = build_study(laptop)
    _with_file(laptop, record, b"a scan from an old desktop")
    assert laptop.sync_svc.connect(url, invite) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    monkeypatch.setattr(sync_transport, "DIRECT_PACK_FILE_MAX", 0)  # not in a pack
    monkeypatch.setattr(sync_transport, "protocol_header", lambda: "3-6")
    # (An older desktop words it from the protocol range the server gives.)
    with pytest.raises(sync_service.SyncError, match="Update civex on this computer"):
        laptop.sync_svc.send_files()
    assert not [k for _, k in bucket.objects if "/incoming/" in k]
    assert laptop.sync_svc.status().files_to_send == 1


def test_every_direct_part_and_linked_download_asks_the_transfer_gate(
    project, server, bucket, monkeypatch
):
    """Straight to and from the bucket, the one check (`transfer_gate`) is
    asked for each part sent and for each file fetched by a link."""
    from collections import Counter

    from civex.services.transfer_gate import TransferGate

    url, (invite, invite2), authority, direct = server
    if not direct:
        pytest.skip("only a bucket's presigned uploads and links")
    monkeypatch.setattr(s3_module, "SINGLE_PUT_MAX", 64)
    monkeypatch.setattr(s3_module, "PART_SIZE", 1024)
    monkeypatch.setattr(sync_service, "LARGE_FILE_BYTES", 1000)
    monkeypatch.setattr(sync_transport, "DIRECT_PACK_FILE_MAX", 1000)
    asked: Counter[str] = Counter()
    real = TransferGate.why_not

    def why_not(self, sha):
        asked[sha] += 1
        return real(self, sha)

    monkeypatch.setattr(TransferGate, "why_not", why_not)
    laptop = project("laptop")
    record = build_study(laptop)
    big = os.urandom(3 * 1024 * 1024 + 1)  # four parts (whole MiB each)
    ref = _with_file(laptop, record, big)
    laptop.schema_svc.add_field("encounter", "note", "file")
    small = laptop.file_svc.store_bytes(b"a small note", "note.bin")
    laptop.record_svc.update(
        str(record.id), {"scan": ref.to_dict(), "note": small.to_dict()}
    )
    laptop.commit()
    assert laptop.sync_svc.connect(url, invite) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.commit()
    assert authority.file_svc.retrieve(ref.sha256) == big
    assert asked[ref.sha256] >= 4  # each part

    asked.clear()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.config.sync.download_files = "all"
    phone.config_store.save(phone.config)
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    assert phone.sync_svc.fetch_files().fetched == 2
    assert asked[ref.sha256] >= 2  # alone, in ranges: between them
    assert asked[small.sha256] >= 1  # by its link, with others


def test_a_direct_upload_and_a_linked_download_stop_when_the_gate_says_no(
    project, server, bucket, monkeypatch
):
    """Told by its gate that a file is no longer wanted, a bucket upload
    sends none of it and a linked download fetches none of it."""
    import io

    from civex.services.transfer_gate import TransferGate

    url, (invite, invite2), authority, direct = server
    if not direct:
        pytest.skip("only a bucket's presigned uploads and links")
    laptop = project("laptop")
    record = build_study(laptop)
    content = b"a small note"
    ref = _with_file(laptop, record, content)
    assert laptop.sync_svc.connect(url, invite) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    no = TransferGate(cancelled=lambda: {ref.sha256})
    up = laptop.sync_svc.transport()
    try:
        up.gate = no
        answer = up.upload_direct_batch(
            [(ref.sha256, io.BytesIO(content), len(content))]
        )
        assert ref.sha256 not in answer
    finally:
        up.close()
    assert not authority.file_svc.exists(ref.sha256)

    laptop.sync_svc.send_files()
    laptop.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()
    down = phone.sync_svc.transport()
    try:
        down.gate = no
        got = down.fetch_pack([ref.sha256])
        try:
            assert ref.sha256 not in got.files
        finally:
            got.close()
    finally:
        down.close()
