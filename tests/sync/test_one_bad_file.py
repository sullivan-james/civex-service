# ruff: noqa: F811
"""One bad file never stops the rest (C6), and a stop or a failure leaves
nothing worse than a transfer to resume (C7, C8)."""

from __future__ import annotations

import os
import time

import pytest

from civex.domain.sync import SyncError
from civex.services import sync_transport
from civex.testing import build_study

from .test_resumable_transfers import bucket, server  # noqa: F401


def _key(sha: str) -> tuple[str, str]:
    return ("lab", f"projects/study/{sha[:2]}/{sha[2:]}")


def _laptop_with_files(project, url, invite, contents: list[bytes]):
    laptop = project("laptop")
    record = build_study(laptop)
    refs, cited = [], {}
    for n, content in enumerate(contents):
        laptop.schema_svc.add_field("encounter", f"f{n}", "file")
        ref = laptop.file_svc.store_bytes(content, f"f{n}.bin")
        refs.append(ref)
        cited[f"f{n}"] = ref.to_dict()
    laptop.record_svc.update(str(record.id), cited)
    laptop.commit()
    assert laptop.sync_svc.connect(url, invite) == "seeded"
    laptop.commit()
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.commit()
    return laptop, refs


def test_a_file_that_comes_down_wrong_is_skipped_and_the_rest_arrive(
    project,
    server,
    bucket,
):
    url, (invite, invite2), authority = server
    contents = [os.urandom(2000), os.urandom(2500), os.urandom(3000)]
    laptop, refs = _laptop_with_files(project, url, invite, contents)
    bad = refs[1]
    stored, when = bucket.objects[_key(bad.sha256)]
    bucket.objects[_key(bad.sha256)] = (os.urandom(len(stored)), when)  # bit rot

    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    report = phone.sync_svc.fetch_files(shas=[r.sha256 for r in refs])  # carries on
    phone.commit()
    assert report.damaged == [bad.sha256]
    assert report.fetched == 2
    assert phone.file_svc.retrieve(refs[0].sha256) == contents[0]
    assert phone.file_svc.retrieve(refs[2].sha256) == contents[2]
    assert not phone.file_svc.exists(bad.sha256)  # nothing wrong was kept

    status = phone.sync_svc.status()
    assert status.files_damaged == 1
    assert status.files_missing == 0  # damaged is not missing
    assert phone.sync_svc.files_to_try() == 0  # not asked again until its wait is up
    # The server was told, read its own copy back, and dropped it.
    assert not authority.file_svc.exists(bad.sha256)

    # The device that has the file sends it again; it comes down intact now.
    laptop.sync_svc.send_files(everything=True)
    laptop.commit()
    assert phone.sync_svc.fetch_file(bad.sha256) is True
    assert phone.file_svc.retrieve(bad.sha256) == contents[1]
    assert phone.sync_svc.status().files_damaged == 0


def test_a_file_asked_for_by_name_that_comes_down_wrong_says_so(
    project,
    server,
    bucket,
):
    url, (invite, invite2), authority = server
    content = os.urandom(2000)
    _, [ref] = _laptop_with_files(project, url, invite, [content])
    stored, when = bucket.objects[_key(ref.sha256)]
    bucket.objects[_key(ref.sha256)] = (os.urandom(len(stored)), when)
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()
    with pytest.raises(SyncError, match="damaged"):
        phone.sync_svc.fetch_file(ref.sha256)


def test_the_damaged_wait_steps_up_an_hour_six_then_daily():
    from datetime import timedelta

    from civex.repositories.local.sync_repo import damaged_wait

    assert [damaged_wait(n) for n in (1, 2, 3, 9)] == [
        timedelta(hours=1),
        timedelta(hours=6),
        timedelta(days=1),
        timedelta(days=1),
    ]


def test_a_stop_ends_a_download_between_ranges_and_keeps_what_came(
    project,
    server,
    bucket,
    monkeypatch,
):
    url, (invite, invite2), authority = server
    content = os.urandom(10_000)
    _, [ref] = _laptop_with_files(project, url, invite, [content])
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PART_BYTES", 1024)
    monkeypatch.setattr(sync_transport, "DOWNLOAD_PARTS_MIN_BYTES", 2048)
    phone = project("phone")
    assert phone.sync_svc.connect(url, invite2) == "joined"
    phone.commit()
    phone.sync_svc.sync()
    phone.commit()
    real = sync_transport.HttpSyncTransport._open_range

    def slow(self, sha, first, last):  # a slow line: two waves of ranges
        time.sleep(0.6)
        return real(self, sha, first, last)

    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_open_range", slow)
    report = phone.sync_svc.fetch_files(shas=[ref.sha256], should_stop=lambda: True)
    monkeypatch.setattr(sync_transport.HttpSyncTransport, "_open_range", real)
    assert report.stopped
    assert not phone.file_svc.exists(ref.sha256)
    part = _incoming(phone) / f"{ref.sha256}.part"
    assert part.exists()  # kept: the next start fetches only the rest
    assert phone.sync_svc.fetch_file(ref.sha256) is True
    assert phone.file_svc.retrieve(ref.sha256) == content


def _incoming(ctx):
    return ctx.config.civex_dir / "incoming"
