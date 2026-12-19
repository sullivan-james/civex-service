"""Bringing a folder of files in as records: scan, propose, check, run,
carry on after a stop, and the four duplicate cases."""

from __future__ import annotations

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
    ctx.dataset_svc.create("photos")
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
    ctx.dataset_svc.create("photos")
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
    with pytest.raises(ValidationError, match="Confirm"):
        ctx.file_import_svc.start(spec, str(drive))
    with pytest.raises(ValidationError, match="Confirm"):
        ctx.file_import_svc.start(spec, str(drive), confirm_bytes=5)
    assert ctx.file_import_svc.start(spec, str(drive), confirm_bytes=8)
    # A try of the first file needs no confirmation.
    assert ctx.file_import_svc.start(spec, str(drive), limit=1).total_files == 1


def test_tracking_in_place_is_refused(ctx: AppContext, drive: Path):
    spec = _spec(ctx, drive)
    with pytest.raises(ValidationError, match="not available yet"):
        ctx.file_import_svc.start(
            fi.FileImportSpec(**{**spec.__dict__, "keep": fi.TRACK}), str(drive)
        )


def test_no_collection_is_made_unless_asked(ctx: AppContext, tmp_path: Path):
    root = _drive(tmp_path / "d")
    spec = fi.FileImportSpec(**{**_spec(ctx, root).__dict__, "collection": "nope"})
    with pytest.raises(NotFoundError):
        ctx.file_import_svc.start(spec, str(root))
    assert all(d.name != "nope" for d in ctx.dataset_svc.list_all())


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
