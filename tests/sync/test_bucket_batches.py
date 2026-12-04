"""Many files to and from an authority whose files are in a bucket, in few
requests: small files in packs through the authority (which streams them into
the bucket several at once), bigger ones straight to the bucket with one
handshake per batch, and downloads as one request for links per batch, each
file then fetched straight from the bucket, many at once. The real client and
server over a socket, and a bucket in memory with an HTTP front."""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from civex.config import load_config_at
from civex.context import build_local_context
from civex.project import scaffold_project
from civex.repositories.s3 import store as s3_module
from civex.services import http_wire, sync_transport
from civex.testing import build_study, serve
from civex.testing.fake_s3 import FakeS3


def _authority(tmp_path: Path, direct: bool):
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
    monkeypatch.setattr(s3_module, "_sleep", lambda s: None)
    yield fake
    fake.close()


def _serve(tmp_path: Path, direct: bool):
    root, authority = _authority(tmp_path, direct)
    previous = os.getcwd()
    os.chdir(root)
    _, invite = authority.device_keys.invite("laptop")
    _, invite2 = authority.device_keys.invite("phone")
    authority.commit()
    from civex.server.app import create_app

    try:
        with serve(create_app()) as url:
            yield url, (invite, invite2), authority
    finally:
        authority.close()
        os.chdir(previous)


@pytest.fixture()
def direct_server(bucket, tmp_path):
    yield from _serve(tmp_path, True)


@pytest.fixture()
def streamed_server(bucket, tmp_path):
    yield from _serve(tmp_path, False)


@pytest.fixture()
def wire_log(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Every request a transport sends: (method, url)."""
    seen: list[tuple[str, str]] = []
    lock = threading.Lock()
    real = http_wire.Wire.request

    def request(self, method, url, *args, **kwargs):
        with lock:
            seen.append((method, url))
        return real(self, method, url, *args, **kwargs)

    monkeypatch.setattr(http_wire.Wire, "request", request)
    return seen


def _cite(laptop, contents: list[bytes]) -> dict[str, bytes]:
    build_study(laptop)
    laptop.schema_svc.add_field("encounter", "scan", "file")
    laptop.commit()
    files = {}
    for i, content in enumerate(contents):
        ref = laptop.file_svc.store_bytes(content, f"s{i}.bin")
        laptop.record_svc.add(
            "study", "encounter", {"site": f"s{i}", "scan": ref.to_dict()}
        )
        files[ref.sha256] = content
    laptop.commit()
    return files


def _file_calls(seen: list[tuple[str, str]], base: str) -> list[tuple[str, str]]:
    return [(m, u) for m, u in seen if u.startswith(base) and "/files" in u]


def _up_and_down(project, url, invites, files_of, seen, bucket):
    laptop = project("laptop")
    files = _cite(laptop, files_of)
    assert laptop.sync_svc.connect(url, invites[0]) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    seen.clear()
    laptop.sync_svc.send_files()
    laptop.commit()
    up = _file_calls(seen, url)
    assert laptop.sync_svc.status().files_to_send == 0

    phone = project("phone")
    assert phone.sync_svc.connect(url, invites[1]) == "joined"
    phone.commit()
    seen.clear()
    bucket.gets.clear()
    report = phone.sync_svc.fetch_files(shas=list(files))
    phone.commit()
    assert report.fetched == len(files)
    for sha, content in files.items():
        assert phone.file_svc.retrieve(sha) == content
    down = _file_calls(seen, url)
    return files, up, down


def _windows(monkeypatch) -> list[sync_transport._Window]:
    """Each transport's storage window, as it is made."""
    windows: list[sync_transport._Window] = []
    real_init = sync_transport.HttpSyncTransport.__init__

    def init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        windows.append(self._window)

    monkeypatch.setattr(sync_transport.HttpSyncTransport, "__init__", init)
    return windows


def test_many_small_files_go_in_few_requests_both_ways(
    project, direct_server, bucket, wire_log, monkeypatch
):
    url, invites, authority = direct_server
    bucket.delay = 0.002
    contents = [os.urandom(300 + i) for i in range(200)]
    windows = _windows(monkeypatch)
    files, up, down = _up_and_down(project, url, invites, contents, wire_log, bucket)

    # Up: the small files went in packs (the authority put them in the bucket
    # several at once), not three requests each.
    assert len(up) < 10, up
    assert [u for _, u in up if u.endswith("/files/pack")]
    for sha, content in files.items():
        assert authority.file_svc.retrieve(sha) == content
    assert bucket.peak_in_flight > 1
    # Down: one request for links per hundred, each file straight from the
    # bucket.
    assert len(down) < 10, down
    assert [u for _, u in down if u.endswith("/files/downloads")]
    from_bucket = [u for _, u in wire_log if u.startswith(bucket.base)]
    assert len(from_bucket) == len(files)
    # ... many at once, within the window.
    peak = max(w.peak_count for w in windows)
    assert 1 < peak <= sync_transport.STORAGE_FILES_IN_FLIGHT


def test_bigger_files_go_straight_to_the_bucket_one_handshake_a_batch(
    project, direct_server, bucket, wire_log, monkeypatch
):
    url, invites, authority = direct_server
    # Files above 100 bytes are "big" here: straight to the bucket.
    monkeypatch.setattr(sync_transport, "DIRECT_PACK_FILE_MAX", 100)
    monkeypatch.setattr(sync_transport, "STORAGE_FILES_IN_FLIGHT", 8)
    contents = [os.urandom(500 + i) for i in range(150)]
    windows = _windows(monkeypatch)
    files, up, _ = _up_and_down(project, url, invites, contents, wire_log, bucket)

    paths = [u.removeprefix(url) for _, u in up]
    assert not [p for p in paths if p.endswith("/files/pack")]
    assert sum(p.endswith("/files/uploads") for p in paths) == 2  # 100 + 50
    assert sum(p.endswith("/files/uploads/complete") for p in paths) == 2
    assert len(up) < 10, paths
    assert max(w.peak_count for w in windows) > 1  # several at once, bounded
    assert max(w.peak_count for w in windows) <= 8
    for sha, content in files.items():
        assert authority.file_svc.retrieve(sha) == content
    assert not [k for _, k in bucket.objects if "/incoming/" in k]


def test_a_bucket_that_says_slow_down_still_takes_the_pack(
    project, direct_server, bucket, wire_log
):
    url, invites, authority = direct_server
    bucket.fail_next("put_object", "SlowDown", times=4)
    contents = [os.urandom(200 + i) for i in range(30)]
    files, up, _ = _up_and_down(project, url, invites, contents, wire_log, bucket)
    assert bucket.calls.count("put_object!") == 4
    for sha, content in files.items():
        assert authority.file_svc.retrieve(sha) == content


def test_a_pack_into_a_bucket_holds_at_most_its_budget(
    project, streamed_server, bucket, wire_log, monkeypatch
):
    """However many files a pack holds, what waits in memory to be sent is
    within the lane's budget; a file over the in-memory size waits on disk."""
    url, invites, authority = streamed_server
    monkeypatch.setattr(s3_module, "S3_BUFFER_BYTES", 8 * 1024)
    monkeypatch.setattr(s3_module, "S3_BUFFER_FILE_MAX", 4 * 1024)
    bucket.delay = 0.005
    lanes: list[s3_module.PutLane] = []
    real = s3_module.S3ObjectStore.lane

    def lane(self, *args, **kwargs):
        made = real(self, *args, **kwargs)
        lanes.append(made)
        return made

    monkeypatch.setattr(s3_module.S3ObjectStore, "lane", lane)
    contents = [os.urandom(1000 + i) for i in range(120)] + [os.urandom(20_000)]
    files, _, _ = _up_and_down(project, url, invites, contents, wire_log, bucket)
    assert lanes
    assert max(lane.peak_bytes for lane in lanes) <= 8 * 1024
    assert bucket.peak_in_flight > 1
    for sha, content in files.items():
        assert authority.file_svc.retrieve(sha) == content


def test_a_pack_out_of_a_bucket_is_read_ahead(
    project, streamed_server, bucket, wire_log
):
    """Where the authority serves the bytes itself (no direct links), a pack
    download reads the bucket several files ahead, in order."""
    url, invites, authority = streamed_server
    contents = [os.urandom(400 + i) for i in range(60)]
    laptop = project("laptop")
    files = _cite(laptop, contents)
    assert laptop.sync_svc.connect(url, invites[0]) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.commit()
    phone = project("phone")
    assert phone.sync_svc.connect(url, invites[1]) == "joined"
    phone.commit()
    bucket.delay = 0.005
    bucket.peak_in_flight = 0
    wire_log.clear()
    report = phone.sync_svc.fetch_files(shas=list(files))
    phone.commit()
    assert report.fetched == len(contents)
    assert [u for _, u in wire_log if u.endswith("/files/pack/download")]
    assert bucket.peak_in_flight > 1


def test_a_missing_file_gets_no_link(project, direct_server, bucket):
    url, invites, authority = direct_server
    laptop = project("laptop")
    files = _cite(laptop, [b"one file", b"another file"])
    assert laptop.sync_svc.connect(url, invites[0]) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.commit()
    transport = laptop.sync_svc._transport()
    try:
        missing = hashlib.sha256(b"never sent").hexdigest()
        answer = transport._json(  # noqa: SLF001
            "POST", "/files/downloads", {"sha256": [*files, missing]}
        )
    finally:
        transport.close()
    got = {f["sha256"]: f for f in answer["files"]}
    assert got[missing]["url"] is None and got[missing]["size"] is None
    for sha, content in files.items():
        assert got[sha]["url"] and got[sha]["size"] == len(content)
