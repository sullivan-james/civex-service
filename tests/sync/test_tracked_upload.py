"""Files on a tracked drive go to the host straight from the drive: no copy
into Civex storage on the way, and a file changed in a way its size and time
don't show is never sent as the content it had."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from civex.testing.peers import build_study, connect, device

from services.tracked_helpers import (  # type: ignore[import-not-found]
    FILES,
    make_drive,
    read_only_guard,
    records,
    track,
    use_drives,
)


@pytest.fixture()
def laptop(project, authority, tmp_path_factory, monkeypatch):
    ctx = device(project, authority, "laptop")
    build_study(ctx)
    connect(ctx)
    ctx.dataset_svc.create("photos")
    ctx.commit()
    usb = make_drive(tmp_path_factory.mktemp("drives") / "usb")
    use_drives(monkeypatch, usb)
    ctx._usb = usb  # type: ignore[attr-defined]
    return ctx


def _objects(ctx) -> list[Path]:
    root = ctx.config.project_root / "_civex" / "objects"
    return [p for p in root.rglob("*") if p.is_file() and len(p.name) == 62]


def test_tracked_files_are_sent_from_the_drive(laptop, authority):
    usb = laptop._usb
    assert track(laptop, usb / "survey").status == "done"
    with read_only_guard(usb):
        laptop.sync_svc.sync()
        laptop.sync_svc.send_files()
    assert laptop.sync_svc.status().files_to_send == 0
    assert _objects(laptop) == []  # nothing copied on this computer
    for rec in records(laptop):
        sha = rec["data"]["image"]["sha256"]
        assert b"".join(authority.file_svc.stream(sha)) in FILES.values()


def test_a_silently_changed_file_is_not_sent_as_what_it_was(laptop, authority):
    usb = laptop._usb
    assert track(laptop, usb / "survey").status == "done"
    path = usb / "survey/site_A/2024-03-14/cam2_0412.tif"
    st = path.stat()
    path.write_bytes(b"Q" * st.st_size)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    laptop.sync_svc.sync()
    laptop.sync_svc.send_files()
    laptop.sync_svc.send_files()  # and again: it isn't tried as that content
    # The check flags it for the person.
    key = next(k for k, v in laptop.config.store_config.volumes.items() if v.tracked)
    assert laptop.tracking_svc.check(key).changed == 1
    # The other two went; this one did not arrive as the old content.
    sent = {
        rec["data"]["image"]["sha256"]
        for rec in records(laptop)
        if authority.file_svc.exists(rec["data"]["image"]["sha256"])
    }
    assert len(sent) == 2
    for sha in sent:
        assert b"".join(authority.file_svc.stream(sha)) in FILES.values()
