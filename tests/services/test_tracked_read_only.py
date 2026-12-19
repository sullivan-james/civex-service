"""A tracked drive is read only, ever: whatever Civex does, nothing on it is
written, moved, renamed, re-timed or removed (its marker apart).

Two holds on that rule:

- every operation that could touch a drive is run under `read_only_guard`,
  which sees every write, remove, rename, mkdir, chmod, utime, link and
  truncate this process makes (Python's audit hooks) and compares the drive
  before and after;
- every public method of the drive store is classified, so a new one must say
  whether it reads, refuses a tracked drive, or has nothing to do with one;
  each that changes a volume is called on the tracked drive and must refuse.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from civex.context import AppContext
from civex.domain.exceptions import TrackedReadOnlyError
from civex.domain.file_access import FileSelection
from civex.domain.query import RecordQuery
from civex.domain.transfers import (
    KIND_CONSOLIDATE,
    KIND_DRAIN,
    KIND_FILES,
    STATUS_COMPLETED,
    TransferSpec,
)
from civex.repositories.local import tracked_index
from civex.repositories.local.file_ref_repo import LocalFileReferenceRepository
from civex.repositories.local.file_store import VolumeAwareFileObjectStore
from civex.services.transfer_engine import run_transfer

from .tracked_helpers import (
    FILES,
    make_drive,
    read_only_guard,
    records,
    track,
    use_drives,
)


@pytest.fixture()
def usb(ctx: AppContext, tmp_path_factory: pytest.TempPathFactory, monkeypatch) -> Path:
    ctx.collection_svc.create("photos")
    ctx.commit()
    root = make_drive(tmp_path_factory.mktemp("drives") / "usb")
    use_drives(monkeypatch, root)
    with read_only_guard(root):
        done = track(ctx, root / "survey")
    assert done.status == "done", done.error
    return root


def _key(ctx: AppContext) -> str:
    return next(k for k, v in ctx.config.store_config.volumes.items() if v.tracked)


def _shas(ctx: AppContext) -> list[str]:
    return [r["data"]["image"]["sha256"] for r in records(ctx)]


def _store(ctx: AppContext) -> VolumeAwareFileObjectStore:
    store = ctx.file_svc._store
    assert isinstance(store, VolumeAwareFileObjectStore)
    return store


@pytest.mark.parametrize(
    "change",
    [
        lambda p: (p / "survey" / "new.txt").write_text("x"),
        lambda p: (p / "survey/site_A/2024-03-14/cam2_0412.tif").unlink(),
        lambda p: __import__("os").utime(p / "survey/site_A/2024-03-14/cam2_0412.tif"),
        lambda p: (p / "survey" / "made").mkdir(),
        lambda p: __import__("os").chmod(p / "survey", 0o755),
    ],
)
def test_the_guard_sees_every_kind_of_change(ctx: AppContext, usb: Path, change):
    with pytest.raises(AssertionError, match="changed a tracked drive"):
        with read_only_guard(usb):
            change(usb)


def test_clean_ups_leave_the_drive_alone(ctx: AppContext, usb: Path):
    store = _store(ctx)
    with read_only_guard(usb):
        # Nothing points at one file any more, and its record is purged.
        rec = records(ctx)[0]
        ctx.record_svc.delete(rec["id"])
        ctx.commit()
        report = ctx.gc_svc.run(dry_run=False, grace_days=0)
        ctx.commit()
        store.reconcile_inventory()
        store.sweep_stale_scratch(0)
        ctx.commit()
    assert report.deleted == []
    # The inventory still knows the drive's copies (a walk never dropped them).
    copies = store.copies(_shas(ctx))
    assert all(any(v == _key(ctx) for v, _ in rows) for rows in copies.values())


def test_moves_copy_from_the_drive_and_never_empty_it(ctx: AppContext, usb: Path):
    key = _key(ctx)
    shas = _shas(ctx)
    refs = LocalFileReferenceRepository(ctx._session)
    with read_only_guard(usb):
        outcome = run_transfer(
            _store(ctx),
            refs,
            TransferSpec(kind=KIND_FILES, targets=["default"], shas=shas),
            commit=ctx.commit,
            progress=lambda p: None,
        )
        assert outcome.status == STATUS_COMPLETED
        collection = str(ctx.collection_svc.get("photos").id)
        run_transfer(
            _store(ctx),
            refs,
            TransferSpec(
                kind=KIND_CONSOLIDATE, targets=["default"], collection_ids=[collection]
            ),
            commit=ctx.commit,
            progress=lambda p: None,
        )
        plan = ctx.transfer_svc.plan(
            TransferSpec(kind=KIND_DRAIN, sources=[key], targets=["default"])
        )
        assert any("tracked drive" in p for p in plan.problems)
    # Copied into Civex storage; the tracked files are still known and there.
    copies = _store(ctx).copies(shas)
    assert all({v for v, _ in rows} == {key, "default"} for rows in copies.values())


def test_settings_that_would_write_or_empty_the_drive_are_refused(
    ctx: AppContext, usb: Path
):
    key = _key(ctx)
    collection = str(ctx.collection_svc.get("photos").id)
    with read_only_guard(usb):
        for attempt in (
            lambda: ctx.store_svc.set_volume_state(key, "active"),
            lambda: ctx.store_svc.set_queue(["default", key]),
            lambda: ctx.store_svc.set_placement(collection, key),
            lambda: ctx.store_svc.update_volume(key, path=str(usb / "other")),
            lambda: ctx.store_svc.remove_volume(key, force=True),
            lambda: ctx.store_svc.adopt_volume(key),
            lambda: ctx.store_svc.create_folder(str(usb / "survey"), "new"),
        ):
            with pytest.raises(TrackedReadOnlyError):
                attempt()
        problems = ctx.store_svc.inspect_path(str(usb / "survey" / "site_A")).problems
        assert any("tracked" in p for p in problems)


def test_a_drive_whose_file_changed_unseen_is_flagged_not_cleaned(
    ctx: AppContext, usb: Path
):
    import os

    store = _store(ctx)
    path = usb / "survey/site_A/2024-03-14/cam2_0412.tif"
    st = path.stat()
    path.write_bytes(b"Z" * st.st_size)  # the person's edit, same size and time
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with read_only_guard(usb):
        bad = store.verify(_shas(ctx))
        ctx.commit()
        assert len(bad) == 1
        assert store.delete(bad[0]) is False  # only the tracked copy: kept
        with pytest.raises(TrackedReadOnlyError):
            store.delete(bad[0], volume=_key(ctx))
    rows = tracked_index.page(ctx._session, _key(ctx), states=["changed"])
    assert [r.path for r in rows] == ["survey/site_A/2024-03-14/cam2_0412.tif"]
    assert path.read_bytes() == b"Z" * st.st_size


def test_storing_the_same_content_makes_a_civex_copy(ctx: AppContext, usb: Path):
    import shutil

    store = _store(ctx)
    elsewhere = Path(ctx.config.project_root) / "upload.tif"
    shutil.copyfile(usb / "survey/site_A/2024-03-14/cam2_0412.tif", elsewhere)
    with read_only_guard(usb):
        ref = ctx.file_svc.store(elsewhere)
        ctx.commit()
        ref2, stored = ctx.file_svc.store_unless_stored(elsewhere)
    assert ref.volume == "default" and ref2.volume == "default"
    assert {v for v, _ in store.copies([ref.sha256])[ref.sha256]} == {
        _key(ctx),
        "default",
    }


def test_exports_copy_tracked_files_and_never_write_into_tracked_folders(
    ctx: AppContext, usb: Path, tmp_path_factory: pytest.TempPathFactory
):
    out = tmp_path_factory.mktemp("exports")
    with read_only_guard(usb):
        sel = FileSelection(query=RecordQuery(collection="photos", schema="photo"))
        result = ctx.file_access_svc.export(sel, out / "a", mode="link")
        assert result.copied == 3 and result.linked == 0
        with pytest.raises(TrackedReadOnlyError):
            ctx.file_access_svc.export(sel, usb / "survey" / "out", mode="link")
        with pytest.raises(TrackedReadOnlyError):
            ctx.file_access_svc.save_to(str(usb / "survey"), "x.zip", lambda p: None)
        # A folder of links from a tracked drive goes in the project instead.
        managed = ctx.file_access_svc.export_managed(sel, "links", mode="link")
        assert managed.copied == 3 and managed.linked == 0
        # An export's folder is never cleaned up inside a tracked folder.
        with pytest.raises(TrackedReadOnlyError):
            ctx.file_access_svc.remove_export(usb / "survey")
        # Nor does a store volume move into one.
        with pytest.raises(TrackedReadOnlyError):
            ctx.store_svc.update_volume("default", path=str(usb / "survey" / "x"))


def test_copying_to_another_store_never_links_a_tracked_file(
    ctx: AppContext, usb: Path, tmp_path_factory: pytest.TempPathFactory
):
    from civex.config import StoreConfig, VolumeConfig
    from civex.store_copy import _copy_one

    dest_root = usb.parent / "other_project"  # the same filesystem: links possible
    dest_root.mkdir()
    dest = VolumeAwareFileObjectStore(
        StoreConfig(
            volumes={"default": VolumeConfig(name="default", path="objects")},
            volume_queue=["default"],
        ),
        dest_root,
    )
    with read_only_guard(usb):
        for sha in _shas(ctx):
            how = _copy_one(_store(ctx), dest, sha)
            assert how is not None and how[0] == "copy"


def test_checking_accepting_and_stopping_leave_the_drive_alone(
    ctx: AppContext, usb: Path
):
    key = _key(ctx)
    import uuid

    ids = [uuid.UUID(r["id"]) for r in records(ctx)]
    with read_only_guard(usb):
        ctx.tracking_svc.check(key)
        ctx.tracking_svc.untrack(key, "survey", remove_records=True)
        ctx.record_svc.purge_records(ids)
        ctx.commit()
        ctx.gc_svc.run(dry_run=False, grace_days=0)
    assert all((usb / rel).exists() for rel in FILES)


def test_importing_again_and_deciding_leave_the_drive_alone(ctx: AppContext, usb: Path):
    from civex.domain import file_import as fi

    with read_only_guard(usb):
        done = track(ctx, usb / "survey", name="Again")
        assert done.status == "done"
        done = track(
            ctx,
            usb / "survey",
            name="Copied",
            collection="copies",
            new_collection=True,
            keep=fi.COPY,
        )
        assert done.status == "done", done.error


def test_every_tracking_action_leaves_the_drive_alone(
    ctx: AppContext,
    usb: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
):
    import os

    from civex.domain import file_import as fi
    from civex.domain.path_fields import FieldRule
    from civex.services import file_import_runs as runs

    key = _key(ctx)
    a = "survey/site_A/2024-03-14/cam2_0412.tif"
    b = "survey/site_A/2024-03-15/cam1_0001.tif"
    # The person edits one file and the drive's times move by an hour.
    (usb / a).write_bytes(b"edited by the person")
    st = (usb / b).stat()
    os.utime(usb / b, ns=(st.st_atime_ns, st.st_mtime_ns + 3600 * 10**9))
    with read_only_guard(usb):
        report = ctx.tracking_svc.check(key)  # hashes the shifted one
        assert (report.changed, report.ok) == (1, 2)
        assert ctx.tracking_svc.accept(key, [a]).accepted == 1  # Use as it is now
    (usb / ".civex-volume").unlink()  # the marker is lost
    with read_only_guard(usb):
        ctx.tracking_svc.pick(key, str(usb))  # writes only the marker
        # Another import, reading a field from the paths: every file is
        # already in the collection with other values, so left for the person,
        # who adds them.
        rule = FieldRule("site", "string", (r"site_(\w+)/",), create=True)
        again = track(ctx, usb / "survey", name="Sites", rules=[rule])
        assert again.counts.get(runs.LEFT) == 3, again.counts
        done = ctx.file_import_svc.decide(again.id, fi.SAME_FILE_OTHER_VALUES, fi.ADD)
        assert done == {runs.ADDED: 3}

    # A new drive whose size must be confirmed: placed only once it is.
    monkeypatch.setattr(fi, "CONFIRM_ABOVE", 10)
    usb2 = make_drive(tmp_path_factory.mktemp("drives2") / "usb2")
    use_drives(monkeypatch, usb, usb2)
    with read_only_guard(usb2):
        from .tracked_helpers import spec

        made = ctx.file_import_svc.start(spec(name="Second"), str(usb2 / "survey"))
        asked = ctx.file_import_svc.run(made.id)
        assert asked.needs_confirm and not (usb2 / ".civex-volume").exists()
        ctx.file_import_svc.resume(made.id, confirm_bytes=asked.needs_confirm)
        assert ctx.file_import_svc.run(made.id).status == runs.DONE
    assert (usb2 / ".civex-volume").exists()


# -- every method of the drive store is classified -----------------------------

# Read only: never change a volume (they may record what they find).
READS = {
    "copies",
    "copies_of",
    "copies_used",
    "exists",
    "exists_many",
    "find_tracked_root",
    "get",
    "homes",
    "inventory_totals",
    "is_tracked",
    "iter_objects",
    "iter_volume_objects",
    "list_objects",
    "locate_volumes",
    "object_path",
    "object_size",
    "offline_location",
    "open",
    "path_on",
    "plain_path",
    "read_manifest_names",
    "readable_first",
    "resolve_volume",
    "room_on",
    "room_summary",
    "size_of",
    "tracked_file",
    "tracked_place_of",
    "volume_available",
    "volume_label",
    "volume_names",
    "volume_path",
    "volume_stats",
    "volume_status",
    "download_url",
    "can_accept",
    "refuse_tracked_place",
    "verify",
}
# Change the volume named: refuse a tracked one (called below).
REFUSES = {
    "remove_from_volume": lambda s, k, sha: s.remove_from_volume(sha, k),
    "delete": lambda s, k, sha: s.delete(sha, volume=k),
    "transfer_object": lambda s, k, sha: s.transfer_object(sha, "default", k),
    "append_manifest": lambda s, k, sha: s.append_manifest(k, sha, "x", 1),
    "adopt_volume": lambda s, k, sha: s.adopt_volume(k),
    "register_volume": lambda s, k, sha: s.register_volume(k),
}
# Write Civex's own storage only (the write queue, which never holds a tracked
# drive), the inventory, Civex's own locks, or the tracked index and marker
# through the tracking service.
OWN_ONLY = {
    "put",
    "put_part",
    "put_path",
    "put_chunks",
    "put_stream",
    "begin_parts",
    "finish_parts",
    "import_object",
    "import_chunks",
    "upload_target",
    "complete_upload",
    "resume_upload",
    "abort_upload",
    "record_moves",
    "reconcile_inventory",
    "sweep_stale_scratch",
    "gc_lock",
    "transfer_lock",
    "transfer_lock_held",
    "touch_transfer_lock",
    "batched_registration",
    "flush_registrations",
    "forget_tracked_copies",
    "flag_suspects",
    "record_tracked",
    "write_tracked_marker",
}


def test_every_store_method_is_classified():
    public = {
        name
        for name, _ in inspect.getmembers(VolumeAwareFileObjectStore)
        if not name.startswith("_")
        and callable(getattr(VolumeAwareFileObjectStore, name))
    }
    public.discard("supports_parts")
    unclassified = public - READS - set(REFUSES) - OWN_ONLY
    assert not unclassified, (
        "Say whether these read, refuse a tracked drive or write Civex's own "
        f"storage only: {sorted(unclassified)}"
    )


def test_every_method_that_changes_a_volume_refuses_a_tracked_one(
    ctx: AppContext, usb: Path
):
    store = _store(ctx)
    key = _key(ctx)
    sha = _shas(ctx)[0]
    with read_only_guard(usb):
        for name, call in REFUSES.items():
            with pytest.raises(TrackedReadOnlyError):
                call(store, key, sha)
            ctx.rollback()
