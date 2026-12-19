"""Tracked drives: files fingerprinted and used where they are, never copied.
One volume per drive with its folders inside it; changed and missing files
flagged, never dropped; a drive whose marker is gone picked by hand."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from civex.context import AppContext
from civex.domain.exceptions import (
    FeatureUnavailableError,
    TrackedReadOnlyError,
    ValidationError,
)
from civex.repositories.local import tracked_index
from civex.services import file_import_runs as runs
from civex.services import tracking_service

from .tracked_helpers import (
    FILES,
    make_drive,
    read_only_guard,
    records,
    track,
    use_drives,
)


@pytest.fixture()
def outside(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A place outside the project (which is the test's tmp_path)."""
    return tmp_path_factory.mktemp("drives")


@pytest.fixture()
def usb(ctx: AppContext, outside: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ctx.collection_svc.create("photos")
    ctx.commit()
    root = make_drive(outside / "usb")
    use_drives(monkeypatch, root)
    return root


def _drive(ctx: AppContext):
    (d,) = ctx.tracking_svc.drives()
    return d


def _read(ctx: AppContext, sha: str) -> bytes:
    return b"".join(ctx.file_svc.stream(sha))


def _store_objects(ctx: AppContext) -> list[Path]:
    objects = ctx.config.project_root / "_civex" / "objects"
    return [p for p in objects.rglob("*") if p.is_file() and len(p.name) == 62]


def test_tracking_makes_records_without_copying(ctx: AppContext, usb: Path):
    with read_only_guard(usb):
        done = track(ctx, usb / "survey")
    assert done.status == runs.DONE, done.error
    assert done.counts.get(runs.ADDED) == 3
    assert _store_objects(ctx) == []  # nothing copied into Civex storage

    drive = _drive(ctx)
    assert [f.path for f in drive.folders] == ["survey"]
    assert (drive.files, drive.changed, drive.missing) == (3, 0, 0)
    assert drive.status.reachable and not drive.status.writable
    marker = (usb / ".civex-volume").read_text().strip()
    assert marker == ctx.config.store_config.volumes[drive.key].id

    # Read from where they are, as their content.
    rec = records(ctx)[0]
    sha = rec["data"]["image"]["sha256"]
    assert _read(ctx, sha) in FILES.values()


def test_one_volume_per_drive_with_its_folders_inside(ctx: AppContext, usb: Path):
    track(ctx, usb / "survey" / "site_A")
    track(ctx, usb / "other", name="Other")
    drive = _drive(ctx)
    assert [f.path for f in drive.folders] == ["other", "survey/site_A"]
    # A folder holding tracked ones takes their place.
    key, rel = ctx.tracking_svc.place(str(usb / "survey"))
    assert (key, rel) == (drive.key, "survey")
    assert [f.path for f in _drive(ctx).folders] == ["other", "survey"]
    # A folder inside a tracked one is tracked already.
    assert ctx.tracking_svc.place(str(usb / "survey" / "site_B")) == (
        key,
        "survey/site_B",
    )
    assert [f.path for f in _drive(ctx).folders] == ["other", "survey"]
    tracked = [k for k, v in ctx.config.store_config.volumes.items() if v.tracked]
    assert tracked == [key]


def test_a_second_run_reads_nothing_unchanged_again(
    ctx: AppContext, usb: Path, monkeypatch: pytest.MonkeyPatch
):
    track(ctx, usb / "survey")
    read = []
    real = tracking_service.TrackingService.fingerprint

    def counting(self, key, path, **kw):
        read.append(path)
        return real(self, key, path, **kw)

    monkeypatch.setattr(tracking_service.TrackingService, "fingerprint", counting)
    (usb / "survey/site_B/2024-04-02/cam3_0951.tif").write_bytes(b"new")
    done = track(ctx, usb / "survey")
    assert read == ["survey/site_B/2024-04-02/cam3_0951.tif"]
    assert done.counts.get(runs.SKIPPED) == 3


def test_a_changed_file_is_flagged_never_used_or_dropped(ctx: AppContext, usb: Path):
    track(ctx, usb / "survey")
    before = records(ctx)
    path = usb / "survey/site_A/2024-03-14/cam2_0412.tif"
    sha = next(
        r["data"]["image"]["sha256"]
        for r in before
        if r["data"]["image"]["sha256"]
        == tracked_index.get(
            ctx._session, _drive(ctx).key, [path.relative_to(usb).as_posix()]
        )[path.relative_to(usb).as_posix()].sha256
    )
    path.write_bytes(b"edited by the person")
    with pytest.raises(FileNotFoundError):
        _read(ctx, sha)

    report = ctx.tracking_svc.check(_drive(ctx).key)
    assert (report.changed, report.ok) == (1, 2)
    assert _drive(ctx).changed == 1
    assert len(records(ctx)) == len(before)  # nothing removed
    assert not ctx.file_svc.exists(sha)

    # The person takes the new version: the record follows it.
    rel = path.relative_to(usb).as_posix()
    done = ctx.tracking_svc.accept(_drive(ctx).key, [rel])
    assert (done.accepted, done.records_moved, done.records_kept) == (1, 1, 0)
    shas = {r["data"]["image"]["sha256"] for r in records(ctx)}
    assert sha not in shas
    assert _drive(ctx).changed == 0


def test_a_missing_file_is_shown_missing_and_comes_back(ctx: AppContext, usb: Path):
    track(ctx, usb / "survey")
    path = usb / "survey/site_A/2024-03-15/cam1_0001.tif"
    kept = path.read_bytes()
    st = path.stat()
    path.unlink()
    assert ctx.tracking_svc.check(_drive(ctx).key).missing == 1
    assert len(records(ctx)) == 3
    path.write_bytes(kept)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    report = ctx.tracking_svc.check(_drive(ctx).key)
    assert (report.back, report.missing) == (1, 0)
    rec = next(
        r for r in records(ctx) if r["data"]["image"]["filename"] == "cam1_0001.tif"
    )
    assert ctx.file_svc.exists(rec["data"]["image"]["sha256"])


def test_an_unplugged_drive_is_offline_and_its_files_wait(
    ctx: AppContext, usb: Path, outside: Path
):
    track(ctx, usb / "survey")
    usb.rename(outside / "away")
    drive = _drive(ctx)
    assert drive.status.state == "offline"
    sha = records(ctx)[0]["data"]["image"]["sha256"]
    assert not ctx.file_svc.exists(sha)
    where = ctx.file_svc.offline_location(sha)
    assert where is not None and where[0] == drive.key


def test_a_drive_at_another_mount_point_is_followed_by_its_marker(
    ctx: AppContext, usb: Path, outside: Path, monkeypatch: pytest.MonkeyPatch
):
    track(ctx, usb / "survey")
    moved = outside / "E"
    usb.rename(moved)
    use_drives(monkeypatch, moved)
    from civex.repositories.local import file_store

    file_store._FOLLOW_MISSED.clear()
    drive = _drive(ctx)
    assert drive.status.reachable, drive.status.reason
    assert drive.path == moved.as_posix()
    sha = records(ctx)[0]["data"]["image"]["sha256"]
    assert _read(ctx, sha) in FILES.values()


def test_a_lost_marker_means_picking_the_drive_by_hand(
    ctx: AppContext, usb: Path, outside: Path, monkeypatch: pytest.MonkeyPatch
):
    track(ctx, usb / "survey")
    key = _drive(ctx).key
    vid = ctx.config.store_config.volumes[key].id
    (usb / ".civex-volume").unlink()
    assert _drive(ctx).status.state == "wrong_drive"
    # Never matched, nor given a marker, on its own.
    with pytest.raises(ValidationError, match="pick it by hand"):
        ctx.tracking_svc.place(str(usb / "other"))
    assert not (usb / ".civex-volume").exists()
    with pytest.raises(TrackedReadOnlyError):
        ctx.store_svc.adopt_volume(key)

    # Another drive, whose files aren't these: refused, nothing written.
    other = make_drive(outside / "other_usb", {"survey/x.tif": b"x"})
    use_drives(monkeypatch, usb, other)
    names = {c.path for c in ctx.tracking_svc.candidates(key)}
    assert {usb.as_posix(), other.as_posix()} <= names
    with pytest.raises(ValidationError, match="isn't this drive"):
        ctx.tracking_svc.pick(key, str(other))
    assert not (other / ".civex-volume").exists()

    # The right one: checked, then given its marker again.
    drive = ctx.tracking_svc.pick(key, str(usb))
    assert drive.status.reachable
    assert (usb / ".civex-volume").read_text().strip() == vid


def test_same_size_and_time_but_other_content_is_refused_when_picked(
    ctx: AppContext, usb: Path
):
    track(ctx, usb / "survey")
    key = _drive(ctx).key
    (usb / ".civex-volume").unlink()
    for rel in FILES:
        p = usb / rel
        if p.exists():
            st = p.stat()
            p.write_bytes(b"z" * st.st_size)
            os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(ValidationError, match="isn't this drive"):
        ctx.tracking_svc.pick(key, str(usb))


def test_a_drive_that_takes_no_marker_is_kept_by_its_path(
    ctx: AppContext, usb: Path, monkeypatch: pytest.MonkeyPatch
):
    from civex.repositories.local.file_store import VolumeAwareFileObjectStore

    monkeypatch.setattr(
        VolumeAwareFileObjectStore, "_write_marker", staticmethod(lambda r, v: False)
    )
    done = track(ctx, usb / "survey")
    assert done.status == runs.DONE, done.error
    drive = _drive(ctx)
    assert drive.marker is False and drive.status.reachable
    assert not (usb / ".civex-volume").exists()
    from civex.config import load_config

    assert load_config().store_config.volumes[drive.key].marker is False


def test_stop_tracking_forgets_the_files_and_leaves_them(ctx: AppContext, usb: Path):
    track(ctx, usb / "survey")
    track(ctx, usb / "other", name="Other")
    key = _drive(ctx).key
    with read_only_guard(usb):
        plan = ctx.tracking_svc.untrack(key, "survey", dry_run=True)
        assert (plan.files, plan.records_only_here) == (3, 3)
        assert not plan.done
        plan = ctx.tracking_svc.untrack(key, "survey", remove_records=True)
    assert plan.done and plan.records_removed == 3
    assert len(records(ctx)) == 1
    assert [f.path for f in _drive(ctx).folders] == ["other"]
    assert all((usb / rel).exists() for rel in FILES)
    # Records kept when asked.
    ctx.tracking_svc.untrack(key, "other")
    assert len(records(ctx)) == 1
    assert ctx.tracking_svc.drives() == []  # the last folder took the drive with it
    assert (usb / "other/site_C/2024-05-01/cam1_0003.tif").exists()


def test_copying_from_a_tracked_folder_makes_civex_copies(ctx: AppContext, usb: Path):
    track(ctx, usb / "survey")
    from civex.domain import file_import as fi

    with read_only_guard(usb):
        done = track(
            ctx,
            usb / "survey",
            name="Copied",
            collection="copies",
            new_collection=True,
            keep=fi.COPY,
        )
    assert done.status == runs.DONE, done.error
    assert len(_store_objects(ctx)) == 3  # Civex's own copies, not the tracked ones


def test_civex_storage_cannot_be_tracked(ctx: AppContext, usb: Path):
    with pytest.raises(ValidationError, match="own storage"):
        ctx.tracking_svc.place(str(ctx.config.project_root))


def test_tracking_is_refused_where_disks_are_not_read(
    ctx: AppContext, usb: Path, monkeypatch: pytest.MonkeyPatch
):
    import dataclasses

    from civex.domain import features

    hosted = dataclasses.replace(
        ctx.project, features=features.LOCAL_FEATURES - {features.SERVER_PATH_IMPORT}
    )
    monkeypatch.setattr(ctx, "project", hosted)
    with pytest.raises(FeatureUnavailableError):
        ctx.tracking_svc.drives()
    with pytest.raises(FeatureUnavailableError):
        track(ctx, usb / "survey")


def test_a_file_read_through_is_hashed_and_a_silent_change_fails(
    ctx: AppContext, usb: Path
):
    track(ctx, usb / "survey")
    store = ctx.file_svc._store
    path = usb / "survey/site_A/2024-03-14/cam2_0412.tif"
    sha = next(
        r.sha256
        for r in tracked_index.page(ctx._session, _drive(ctx).key)
        if r.path.endswith("cam2_0412.tif")
    )
    with store.open(sha) as f:  # sized first, as an upload does
        f.seek(0, 2)
        f.seek(0)
        assert f.read() == FILES["survey/site_A/2024-03-14/cam2_0412.tif"]
    st = path.stat()
    path.write_bytes(b"Q" * st.st_size)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with store.open(sha) as f:
        with pytest.raises(OSError, match="changed since"):
            while f.read(100):
                pass


def _silently(path: Path, data: bytes) -> None:
    """Change a file's content, keeping its size and time."""
    st = path.stat()
    path.write_bytes(data)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


A = "survey/site_A/2024-03-14/cam2_0412.tif"


def _sha_of(ctx: AppContext, rel: str) -> str:
    return tracked_index.get(ctx._session, _drive(ctx).key, [rel])[rel].sha256


def test_importing_a_changed_file_again_flags_it_never_replaces_it(
    ctx: AppContext, usb: Path
):
    track(ctx, usb / "survey")
    old = _sha_of(ctx, A)
    (usb / A).write_bytes(b"edited by the person")
    again = track(ctx, usb / "survey")
    assert again.counts.get(runs.FAILED) == 1
    row = tracked_index.get(ctx._session, _drive(ctx).key, [A])[A]
    assert (row.sha256, row.state) == (old, tracked_index.CHANGED)
    assert not ctx.file_svc.exists(old)  # its copy here is forgotten


def test_a_drive_gone_during_a_check_flags_nothing_missing(
    ctx: AppContext, usb: Path, monkeypatch: pytest.MonkeyPatch
):
    track(ctx, usb / "survey")
    real = ctx.tracking_svc._still_here
    monkeypatch.setattr(ctx.tracking_svc, "_still_here", lambda k, r: False)
    (usb / A).unlink()  # seen as gone, but so is the drive
    with pytest.raises(ValidationError, match="went away"):
        ctx.tracking_svc.check(_drive(ctx).key)
    assert _drive(ctx).missing == 0
    monkeypatch.setattr(ctx.tracking_svc, "_still_here", real)
    assert ctx.tracking_svc.check(_drive(ctx).key).missing == 1


def test_accepting_keeps_records_on_content_held_elsewhere(ctx: AppContext, usb: Path):
    track(ctx, usb / "survey")
    old = _sha_of(ctx, A)
    ctx.file_svc.store_bytes(FILES[A], "copy.tif")  # also in Civex storage
    ctx.commit()
    (usb / A).write_bytes(b"edited by the person")
    ctx.tracking_svc.check(_drive(ctx).key)
    done = ctx.tracking_svc.accept(_drive(ctx).key, [A])
    assert (done.accepted, done.records_moved, done.records_kept) == (1, 0, 1)
    assert old in {r["data"]["image"]["sha256"] for r in records(ctx)}


def test_every_way_of_reading_a_tracked_file_catches_a_silent_change(
    ctx: AppContext, usb: Path
):
    track(ctx, usb / "survey")
    sha = _sha_of(ctx, A)
    assert ctx.file_svc.local_path(sha) is None  # read through the store
    assert ctx.file_svc.retrieve(sha) == FILES[A]
    _silently(usb / A, b"Q" * len(FILES[A]))
    with pytest.raises(FileNotFoundError):
        ctx.file_svc.retrieve(sha)
    # Found while read: flagged for good at the next check (or send).
    ctx.file_svc._store.flag_suspects()
    ctx.commit()
    tracked_index_row = tracked_index.get(ctx._session, _drive(ctx).key, [A])[A]
    assert tracked_index_row.state == tracked_index.CHANGED


def test_an_unconfirmed_run_leaves_nothing_on_the_drive_or_in_the_settings(
    ctx: AppContext, usb: Path, monkeypatch: pytest.MonkeyPatch
):
    from civex.domain import file_import as fi
    from civex.services import file_import_service

    from .tracked_helpers import spec

    monkeypatch.setattr(fi, "CONFIRM_ABOVE", 10)
    monkeypatch.setattr(file_import_service.fi, "CONFIRM_ABOVE", 10)
    made = ctx.file_import_svc.start(spec(), str(usb / "survey"))
    stopped = ctx.file_import_svc.run(made.id)
    assert stopped.needs_confirm == 6000
    assert not (usb / ".civex-volume").exists()
    assert not any(
        v.tracked for v in ctx.config_store.load().store_config.volumes.values()
    )
    assert ctx.tracking_svc.drives() == []
    # Confirmed: tracked from now on.
    ctx.file_import_svc.resume(made.id, confirm_bytes=6000)
    assert ctx.file_import_svc.run(made.id).status == runs.DONE
    assert (usb / ".civex-volume").exists()
    assert _drive(ctx).files == 3


@pytest.mark.parametrize(
    ("size", "seconds", "expected"),
    [
        (0, 0, "same"),
        (0, 2, "same"),  # FAT keeps times to 2 s
        (0, -2, "same"),
        (0, 3, "different"),
        (1, 0, "different"),  # another size is always a change
        (0, 3600, "shifted"),  # summer time or a time zone, on FAT
        (0, -7201, "shifted"),
        (0, 3604, "different"),
        (0, 15 * 3600, "different"),
        (1, 3600, "different"),
    ],
)
def test_one_comparison_of_a_file_with_its_fingerprint(size, seconds, expected):
    import stat as stat_mod
    from types import SimpleNamespace

    from civex.repositories.local.file_store import tracked_match

    row = tracked_index.Tracked("a", "0" * 64, 100, 1_700_000_000_000_000_000, "ok")
    fake = SimpleNamespace(
        st_mode=stat_mod.S_IFREG | 0o644,
        st_size=100 + size,
        st_mtime_ns=row.mtime_ns + seconds * 1_000_000_000,
    )
    assert tracked_match(fake, row) == expected  # type: ignore[arg-type]


def test_a_whole_hour_shift_is_the_same_file_only_if_it_hashes_so(
    ctx: AppContext, usb: Path
):
    track(ctx, usb / "survey")
    a, b = usb / A, usb / "survey/site_A/2024-03-15/cam1_0001.tif"
    for p in (a, b):
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 3600 * 10**9))
    st = b.stat()
    b.write_bytes(b"Z" * st.st_size)  # and this one changed too
    os.utime(b, ns=(st.st_atime_ns, st.st_mtime_ns))
    report = ctx.tracking_svc.check(_drive(ctx).key)
    assert (report.ok, report.changed) == (2, 1)
    row = tracked_index.get(ctx._session, _drive(ctx).key, [A])[A]
    assert row.mtime_ns == a.stat().st_mtime_ns  # its new time kept
    # Within 2 s on a drive with coarse times (a whole second): the same.
    st = a.stat()
    coarse = (st.st_mtime_ns // 10**9 + 1) * 10**9
    os.utime(a, ns=(st.st_atime_ns, coarse))
    assert ctx.tracking_svc.check(_drive(ctx).key).changed == 1


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "same"),
        (1, "different"),  # a drive keeping exact times gets no slack
        (3600, "shifted"),
        (3601, "different"),
    ],
)
def test_a_drive_keeping_exact_times_gets_no_slack(seconds, expected):
    import stat as stat_mod
    from types import SimpleNamespace

    from civex.repositories.local.file_store import tracked_match

    when = 1_700_000_000_123_456_789  # nanoseconds: not a coarse time
    row = tracked_index.Tracked("a", "0" * 64, 100, when, "ok")
    fake = SimpleNamespace(
        st_mode=stat_mod.S_IFREG | 0o644,
        st_size=100,
        st_mtime_ns=when + seconds * 1_000_000_000,
    )
    assert tracked_match(fake, row) == expected  # type: ignore[arg-type]


def _shift(path: Path, seconds: int) -> None:
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + seconds * 10**9))


def test_a_file_found_changed_while_read_stays_changed_whatever_its_time(
    ctx: AppContext, usb: Path
):
    from civex.repositories.local import file_store

    track(ctx, usb / "survey")
    _shift(usb / A, 3600)  # would be taken as the same file once hashed
    file_store.SUSPECT.add(str(usb / A))  # but it was found changed when read
    try:
        assert ctx.tracking_svc.check(_drive(ctx).key).changed == 1
    finally:
        file_store.SUSPECT.discard(str(usb / A))
    row = tracked_index.get(ctx._session, _drive(ctx).key, [A])[A]
    assert row.state == tracked_index.CHANGED


def test_verify_takes_a_shifted_time_that_still_hashes_the_same(
    ctx: AppContext, usb: Path
):
    track(ctx, usb / "survey")
    sha = _sha_of(ctx, A)
    _shift(usb / A, -3600)
    assert ctx.file_svc._store.verify([sha]) == []
    row = tracked_index.get(ctx._session, _drive(ctx).key, [A])[A]
    assert (row.state, row.mtime_ns) == (tracked_index.OK, (usb / A).stat().st_mtime_ns)


def test_a_time_within_the_slack_is_not_taken_as_the_files_time(
    ctx: AppContext, usb: Path
):
    st = (usb / A).stat()
    whole = (st.st_mtime_ns // 10**9) * 10**9  # a coarse time, as on FAT
    os.utime(usb / A, ns=(st.st_atime_ns, whole))
    track(ctx, usb / "survey")
    os.utime(usb / A, ns=(st.st_atime_ns, whole + 10**9))
    track(ctx, usb / "survey", name="Again")  # not read again: the same
    row = tracked_index.get(ctx._session, _drive(ctx).key, [A])[A]
    assert row.mtime_ns == whole  # never an unhashed new time
