"""Bringing a folder of files in as records: scan, propose, check, run,
carry on after a stop, and the four duplicate cases."""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from civex.context import AppContext
from civex.domain import file_import as fi
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.services import file_import_runs as runs

FILES = {
    "site_A/2024-03-14/cam2_0412.tif": b"a1",
    "site_A/2024-03-15/cam1_0001.tif": b"a2",
    "site_B/2024-04-02/cam3_0950.tif": b"b1",
    "site_B/2024-04-02/cam3_0951.tif": b"b2",
    "site_B/notes.txt": b"notes",
    "site_B/2024-3-9/cam1_0002.tif": b"odd",
}


def _drive(root: Path, files: dict[str, bytes] = FILES) -> Path:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def _spec(ctx: AppContext, root: Path) -> fi.FileImportSpec:
    scan = ctx.file_import_svc.scan(str(root))
    (shape, *_) = ctx.file_import_svc.propose(scan.samples)
    return fi.FileImportSpec(
        name="Camera survey",
        collection="photos",
        kind="photo",
        kind_label="Photo",
        file_field="image",
        create_file_field=True,
        rules=[f.rule for f in shape.fields],
        extensions=[".tif"],
    )


def _run(ctx: AppContext, spec: fi.FileImportSpec, root: Path, **kw) -> runs.RunInfo:
    made = ctx.file_import_svc.start(spec, str(root), **kw)
    return ctx.file_import_svc.run(made.id)


def _records(ctx: AppContext) -> list[dict]:
    return [
        r.to_dict()
        for r in ctx.record_svc.find("photos", schema_name="photo", limit=100)
    ]


@pytest.fixture()
def drive(ctx: AppContext, tmp_path: Path) -> Path:
    ctx.collection_svc.create("photos")
    ctx.commit()
    return _drive(tmp_path / "drive")


def test_scan_check_and_run(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    check = ctx.file_import_svc.check(spec, str(drive))
    assert (check.files, check.unfit, check.left_out) == (4, 1, 1)
    assert check.bytes == 8
    assert check.unfit_groups[0].examples == ["site_B/2024-3-9/cam1_0002.tif"]
    assert check.room is not None and check.room.connected_bytes > 0
    assert check.sends_to_host_bytes == 0  # no host

    done = _run(ctx, spec, drive)

    assert done.status == runs.DONE, done.error
    assert done.counts == {runs.ADDED: 4, runs.UNFIT: 1}
    records = _records(ctx)
    assert len(records) == 4
    by_cam = {r["data"]["name_part_3"]: r["data"] for r in records}
    assert by_cam["0412"]["site"] == "A"
    assert by_cam["0412"]["cam"] == 2
    assert by_cam["0412"]["date"] == "2024-03-14"
    assert by_cam["0412"]["image"]["filename"] == "cam2_0412.tif"


def test_a_second_run_skips_what_is_there(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    _run(ctx, spec, drive)
    again = _run(ctx, spec, drive)
    assert again.counts == {runs.SKIPPED: 4, runs.UNFIT: 1}
    assert len(_records(ctx)) == 4


def test_a_changed_file_is_left_for_the_person_then_replaced(
    ctx: AppContext, drive: Path
):
    spec = _spec(ctx, drive)
    _run(ctx, spec, drive)
    (drive / "site_A/2024-03-14/cam2_0412.tif").write_bytes(b"changed")
    again = _run(ctx, spec, drive)
    assert again.counts[runs.LEFT] == 1
    (left,) = ctx.file_import_svc.left_out(again.id, fi.SAME_VALUES_OTHER_FILE)
    assert left.path == "site_A/2024-03-14/cam2_0412.tif"

    got = ctx.file_import_svc.decide(again.id, fi.SAME_VALUES_OTHER_FILE, fi.REPLACE)

    assert got == {runs.REPLACED: 1}
    after = ctx.file_import_svc.run_info(again.id).counts
    assert after == {runs.SKIPPED: 3, runs.REPLACED: 1, runs.UNFIT: 1}
    records = _records(ctx)
    assert len(records) == 4
    (changed,) = [r for r in records if r["data"]["name_part_3"] == "0412"]
    assert changed["data"]["image"]["sha256"] == left.sha256


def test_same_content_other_values_is_flagged(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    _run(ctx, spec, drive)
    _drive(drive, {"site_C/2024-05-01/cam9_0001.tif": b"a1"})
    again = _run(ctx, spec, drive)
    assert again.counts[runs.LEFT] == 1
    (left,) = ctx.file_import_svc.left_out(again.id, fi.SAME_FILE_OTHER_VALUES)
    assert left.path.startswith("site_C/")
    ctx.file_import_svc.decide(again.id, fi.SAME_FILE_OTHER_VALUES, fi.ADD)
    assert len(_records(ctx)) == 5


def test_files_of_one_run_are_compared_with_each_other(ctx: AppContext, tmp_path):
    ctx.collection_svc.create("photos")
    root = _drive(
        tmp_path / "d",
        {"s_A/2024-01-01/c1_1.tif": b"same", "s_B/2024-01-01/c1_1.tif": b"same"},
    )
    spec = _spec(ctx, root)
    done = _run(ctx, spec, root)
    assert done.counts == {runs.ADDED: 1, runs.LEFT: 1}


def test_a_stopped_run_carries_on_where_it_stopped(
    ctx: AppContext, drive: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("civex.services.file_import_service.BATCH_FILES", 2)
    spec = _spec(ctx, drive)
    made = ctx.file_import_svc.start(spec, str(drive))
    batches = []

    def stop() -> bool:
        return len(batches) >= 1

    stopped = ctx.file_import_svc.run(
        made.id, should_stop=stop, progress=lambda info: batches.append(1)
    )
    assert stopped.status == runs.STOPPED
    assert stopped.checkpoint is not None
    first = len(_records(ctx))
    assert 0 < first < 4

    ctx.file_import_svc.resume(made.id)
    done = ctx.file_import_svc.run(made.id)

    assert done.status == runs.DONE
    assert len(_records(ctx)) == 4
    assert done.counts[runs.ADDED] == 4


def test_a_large_copy_needs_its_size_confirmed(
    ctx: AppContext, drive: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(fi, "CONFIRM_ABOVE", 4)
    spec = _spec(ctx, drive)
    svc = ctx.file_import_svc
    # Starting walks nothing; the run counts, then asks for the size.
    made = svc.start(spec, str(drive))
    assert (made.counted, made.total_files) == (False, 0)
    asked = svc.run(made.id)
    assert asked.status == runs.STOPPED and asked.needs_confirm == 8
    assert (asked.counted, asked.total_files, asked.done_files) == (True, 4, 0)
    # Too little confirmed asks again; the size counted goes on, uncounted.
    svc.resume(made.id, confirm_bytes=5)
    assert svc.run(made.id).needs_confirm == 8
    walks = []
    real = svc._walk_fitting
    monkeypatch.setattr(
        svc, "_walk_fitting", lambda *a, **k: (walks.append(1), real(*a, **k))[1]
    )
    svc.resume(made.id, confirm_bytes=8)
    assert svc.run(made.id).status == runs.DONE
    assert walks == [1]  # copying only: the count was kept
    # Confirmed up front (the check's size), it never stops to ask.
    again = svc.start(spec, str(drive), confirm_bytes=8)
    assert svc.run(again.id).status == runs.DONE
    # A try of the first file needs no confirmation.
    tried = svc.run(svc.start(spec, str(drive), limit=1).id)
    assert tried.status == runs.DONE and tried.total_files == 1


def test_an_unknown_way_to_keep_files_is_refused(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    with pytest.raises(ValidationError, match="not a way to keep"):
        ctx.file_import_svc.start(
            fi.FileImportSpec(**{**spec.__dict__, "keep": "borrow"}), str(drive)
        )


def test_no_collection_is_made_unless_asked(ctx: AppContext, tmp_path: Path):
    root = _drive(tmp_path / "d")
    spec = fi.FileImportSpec(**{**_spec(ctx, root).__dict__, "collection": "nope"})
    with pytest.raises(NotFoundError):
        ctx.file_import_svc.start(spec, str(root))
    assert all(d.name != "nope" for d in ctx.collection_svc.list_all())


def test_saved_imports(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    key = ctx.file_import_svc.save(spec)
    assert key == "camera_survey"
    assert ctx.file_import_svc.save(spec) == "camera_survey_2"
    assert ctx.file_import_svc.get_saved(key) == spec
    made = ctx.file_import_svc.start(spec, str(drive), saved=key)
    ctx.file_import_svc.run(made.id)
    (first, *_) = ctx.file_import_svc.list_saved()
    assert first.runs == 1 and first.spec.last_folder == str(drive)
    ctx.file_import_svc.delete_saved("camera_survey_2")
    assert len(ctx.file_import_svc.list_saved()) == 1


def test_teach_adds_the_shape_the_rules_do_not_read(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    scan = ctx.file_import_svc.scan(str(drive))
    taught = ctx.file_import_svc.teach(spec, scan.samples)
    rows = dict(ctx.file_import_svc.preview(taught, scan.samples))
    assert rows["site_B/2024-3-9/cam1_0002.tif"].problem is None


def _plain(rules=(), **choices) -> fi.FileImportSpec:
    from civex.domain.path_fields import FieldRule

    return fi.FileImportSpec(
        name="Plain",
        collection="photos",
        kind="photo",
        kind_label="Photo",
        file_field="image",
        create_file_field=True,
        rules=[
            FieldRule(field=f, dtype=d, patterns=(p,), create=True) for f, d, p in rules
        ],
        duplicates={**fi.DEFAULTS, **choices},
    )


def test_a_datetime_read_from_a_path_matches_the_record_holding_it(
    ctx: AppContext, tmp_path: Path
):
    ctx.collection_svc.create("photos")
    ctx.commit()
    drive = _drive(tmp_path / "d", {"rec_20240314_102030.wav": b"1"})
    spec = _plain([("taken", "datetime", r"rec_(\d{8}_\d{6})")])
    spec = replace(
        spec,
        rules=[
            replace(
                spec.rules[0],
                patterns=(
                    r"rec_(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})_"
                    r"(?P<hour>\d{2})(?P<minute>\d{2})(?P<second>\d{2})",
                ),
            )
        ],
    )
    assert _run(ctx, spec, drive).counts == {runs.ADDED: 1}
    assert _run(ctx, spec, drive).counts == {runs.SKIPPED: 1}
    (drive / "rec_20240314_102030.wav").write_bytes(b"changed")
    assert _run(ctx, spec, drive).counts == {runs.LEFT: 1}


def test_one_file_of_a_run_never_replaces_another(ctx: AppContext, tmp_path: Path):
    ctx.collection_svc.create("photos")
    ctx.commit()
    drive = _drive(
        tmp_path / "d", {"a/cam1.tif": b"1", "b/cam1.tif": b"2", "c/cam1.tif": b"3"}
    )
    spec = _plain(
        [("cam", "integer", r"cam(\d+)")],
        **{fi.SAME_VALUES_OTHER_FILE: fi.REPLACE},
    )
    done = _run(ctx, spec, drive)
    assert done.counts == {runs.ADDED: 1, runs.LEFT: 2}
    assert len(_records(ctx)) == 1


def test_without_fields_the_same_content_twice_in_a_batch_comes_in_once(
    ctx: AppContext, tmp_path: Path
):
    ctx.collection_svc.create("photos")
    ctx.commit()
    drive = _drive(tmp_path / "d", {"a.tif": b"same", "b.tif": b"same"})
    assert _run(ctx, _plain(), drive).counts == {runs.ADDED: 1, runs.SKIPPED: 1}


@pytest.mark.skipif(
    sys.platform != "linux" or os.geteuid() == 0,
    reason="Linux names are bytes; root reads anything",
)
def test_what_cannot_be_read_is_noted_and_the_rest_comes_in(
    ctx: AppContext, tmp_path: Path
):
    import os

    ctx.collection_svc.create("photos")
    ctx.commit()
    drive = _drive(tmp_path / "d", {"ok/a.tif": b"1", "shut/b.tif": b"2"})
    with open(os.fsencode(drive) + b"/bad\xff.tif", "wb") as f:
        f.write(b"3")
    (drive / "shut").chmod(0)
    try:
        done = _run(ctx, _plain(), drive)
    finally:
        (drive / "shut").chmod(0o755)
    assert done.status == runs.DONE
    assert done.counts == {runs.ADDED: 1, runs.FAILED: 2}


def test_a_drive_gone_mid_run_stops_it_to_carry_on(ctx: AppContext, tmp_path: Path):
    ctx.collection_svc.create("photos")
    ctx.commit()
    drive = _drive(tmp_path / "d", {f"f{i:03}.tif": bytes([i]) for i in range(60)})
    away = tmp_path / "away"
    made = ctx.file_import_svc.start(_plain(), str(drive), confirm_bytes=None)

    def unplug(info: runs.RunInfo) -> None:
        if drive.exists() and info.status == runs.RUNNING:
            drive.rename(away)  # after the first batch

    stopped = ctx.file_import_svc.run(made.id, None, unplug)
    assert stopped.status == runs.STOPPED and "isn't there" in (stopped.error or "")
    assert stopped.counts == {runs.ADDED: 50}
    away.rename(drive)
    ctx.file_import_svc.resume(made.id)
    done = ctx.file_import_svc.run(made.id)
    assert done.status == runs.DONE
    assert done.counts == {runs.ADDED: 60}


def test_a_run_is_worked_on_by_one_holder_at_a_time(ctx: AppContext, drive: Path):
    from civex.pid_lock import pid_lock

    made = ctx.file_import_svc.start(_spec(ctx, drive), str(drive))
    with pid_lock(ctx.file_import_svc.runs.lock_path(made.id)):
        with pytest.raises(ValidationError, match="being run"):
            ctx.file_import_svc.run(made.id)
        with pytest.raises(ValidationError, match="being run"):
            ctx.file_import_svc.resume(made.id)


def test_a_batch_done_again_after_a_crash_never_makes_a_record_twice(
    ctx: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    ctx.collection_svc.create("photos")
    ctx.commit()
    drive = _drive(tmp_path / "d", {"a.tif": b"1", "b.tif": b"1"})
    spec = _plain(**{fi.SAME_FILE_SAME_VALUES: fi.ADD})
    svc = ctx.file_import_svc

    # A crash after the commit, before the checkpoint was saved.
    made = svc.start(spec, str(drive))
    real_save = runs.RunStore.save

    def crash_on_checkpoint(store: runs.RunStore, info: runs.RunInfo) -> None:
        if info.checkpoint:
            raise KeyboardInterrupt  # the process dies
        real_save(store, info)

    monkeypatch.setattr(runs.RunStore, "save", crash_on_checkpoint)
    with pytest.raises(KeyboardInterrupt):
        svc.run(made.id)
    monkeypatch.setattr(runs.RunStore, "save", real_save)
    assert len(_records(ctx)) == 2
    assert svc.run(made.id).counts == {runs.ADDED: 2}
    assert len(_records(ctx)) == 2

    # A crash before the commit: the rows written say added, nothing is saved.
    made = svc.start(spec, str(drive))
    real_commit = ctx.commit
    commits: list[int] = []

    def dies_saving_the_batch() -> None:
        commits.append(1)
        if len(commits) == 2:  # after the fields are made: the batch's
            raise KeyboardInterrupt
        real_commit()

    monkeypatch.setattr(ctx, "commit", dies_saving_the_batch)
    with pytest.raises(KeyboardInterrupt):
        svc.run(made.id)
    monkeypatch.undo()
    ctx.rollback()
    with svc.runs.rows(made.id) as rows:
        assert rows.pending()  # written, the commit unknown
    assert svc.run(made.id).counts == {runs.ADDED: 2}
    assert len(_records(ctx)) == 4


def test_deciding_can_be_stopped(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    _run(ctx, spec, drive)
    for rel in ("site_A/2024-03-14/cam2_0412.tif", "site_A/2024-03-15/cam1_0001.tif"):
        (drive / rel).write_bytes(b"changed " + rel.encode())
    again = _run(ctx, spec, drive)
    assert again.counts[runs.LEFT] == 2
    case = fi.SAME_VALUES_OTHER_FILE
    assert ctx.file_import_svc.decide(again.id, case, fi.ADD, lambda: True) == {}
    assert ctx.file_import_svc.decide(again.id, case, fi.ADD) == {runs.ADDED: 2}


def test_a_folder_that_grows_past_what_was_confirmed_is_asked_about_again(
    ctx: AppContext, drive: Path, monkeypatch: pytest.MonkeyPatch
):
    from civex.services import file_import_service

    monkeypatch.setattr(fi, "CONFIRM_ABOVE", 4)
    monkeypatch.setattr(file_import_service, "BATCH_FILES", 1)
    spec = _spec(ctx, drive)
    svc = ctx.file_import_svc
    made = svc.start(spec, str(drive), confirm_bytes=8)  # 4 files, 8 bytes
    grown = []

    def grow(info):
        # After the first file, the files not yet reached grow a lot.
        if not grown and info.done_files:
            grown.append(1)
            for rel in (
                "site_B/2024-04-02/cam3_0950.tif",
                "site_B/2024-04-02/cam3_0951.tif",
            ):
                (drive / rel).write_bytes(b"x" * 100)

    stopped = svc.run(made.id, progress=grow)
    assert stopped.status == runs.STOPPED and "grown" in (stopped.error or "")
    assert not stopped.counted  # counted again on carrying on
    svc.resume(made.id)
    asked = svc.run(made.id)
    assert asked.needs_confirm is not None and asked.needs_confirm > 8
    left = asked.needs_confirm
    svc.resume(made.id, confirm_bytes=left)
    assert svc.run(made.id).status == runs.DONE


def test_a_decision_undone_keeps_the_reason_the_file_was_left(
    ctx: AppContext, drive: Path, monkeypatch: pytest.MonkeyPatch
):
    spec = _spec(ctx, drive)
    _run(ctx, spec, drive)
    rel = "site_A/2024-03-14/cam2_0412.tif"
    (drive / rel).write_bytes(b"changed")
    again = _run(ctx, spec, drive)
    svc = ctx.file_import_svc
    (before,) = [r for r in svc.left_out(again.id) if r.state == runs.LEFT]
    before.reason = "no single record has these values now"  # an earlier try
    with svc.runs.rows(again.id) as rows:
        rows.write([before])
    real_commit = ctx.commit

    def lost(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(ctx, "commit", lost)
    with pytest.raises(KeyboardInterrupt):
        svc.decide(again.id, fi.SAME_VALUES_OTHER_FILE, fi.ADD)
    monkeypatch.setattr(ctx, "commit", real_commit)
    ctx.rollback()
    svc.run_info(again.id)
    with svc.runs.rows(again.id) as rows:
        svc._settle(rows, spec)
    (after,) = [r for r in svc.left_out(again.id) if r.path == rel]
    assert (after.state, after.reason) == (runs.LEFT, before.reason)
