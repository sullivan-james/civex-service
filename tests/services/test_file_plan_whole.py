"""`FileAccessService.plan_whole`: the same plan as `plan`, kept on disk.

A deposit lays out a release of any size with `plan_whole`; an export of the
same release with `plan`. Every path, every name given to tell two files
apart, the order, the paths a table cites and the tables themselves must be
the same, whatever the layout."""

from __future__ import annotations

import dataclasses

import pytest

from civex.services import file_access_service, file_plan_spill, release_records
from civex.domain.file_access import (
    LAYOUT_FLAT,
    LAYOUT_GROUPED,
    LAYOUT_TREE,
    TableSpec,
)


@pytest.fixture()
def tangled(ctx):
    """Clashes on purpose: sibling records with the same name, files with the
    same name and different content in one record, the same file twice in a
    record and in two records, a list of files, records nested three deep,
    two collections, and records holding no file."""
    s = ctx.schema_svc
    s.create("site")
    s.add_field("site", "name", "string")
    s.add_field("site", "photo", "file")
    s.create("sample", parent="site")
    s.add_field("sample", "name", "string")
    s.add_field("sample", "scans", "file_list")
    s.create("slide", parent="sample")
    s.add_field("slide", "name", "string")
    s.add_field("slide", "image", "file")
    s.add_field("slide", "note", "string")
    for c in ("north", "south"):
        ctx.collection_svc.create(c)
    store = ctx.file_svc.store_bytes
    shared = store(b"the same everywhere", "same.png")
    # A file this project has never held (another device's, not sent yet):
    # it can't be reached, and the plan says so.
    lost = {"sha256": "ab" * 32, "filename": "lost.wav", "size": 5}
    for c in ("north", "south"):
        for n in range(2):
            # Two sites called "Lake" in each collection: their folders clash.
            site = ctx.record_svc.add(
                c,
                "site",
                {
                    "name": "Lake",
                    "photo": store(f"{c}{n}".encode(), "Photo.JPG").to_dict(),
                },
            )
            ctx.record_svc.add(
                c,
                "site",
                {"name": f"Empty {n}", "photo": lost}
                if (c, n) == ("north", 0)
                else {"name": f"Empty {n}"},
            )
            for k in range(2):
                scans = [
                    store(f"{c}{n}{k}a".encode(), "scan.tif").to_dict(),
                    store(f"{c}{n}{k}b".encode(), "SCAN.tif").to_dict(),
                    shared.to_dict(),
                    shared.to_dict(),
                ]
                sample = ctx.record_svc.add(
                    c,
                    "sample",
                    {"name": "Core", "scans": scans},
                    parent_record_id=str(site.id),
                )
                ctx.record_svc.add(
                    c,
                    "slide",
                    {"name": f"Slide {k}", "image": shared.to_dict(), "note": "x"},
                    parent_record_id=str(sample.id),
                )
                ctx.record_svc.add(
                    c,
                    "slide",
                    {"name": "No image", "note": "y"},
                    parent_record_id=str(sample.id),
                )
    ctx.commit()
    ctx.release_svc.create("v1", "Tangled")
    ctx.commit()
    return ctx


def _both(ctx, layout, tmp_path):
    rs = ctx.release_svc
    with rs.file_access("v1") as (files, selection):
        selection = dataclasses.replace(selection, tables=[TableSpec()], layout=layout)
        old = files.plan(selection)
        old_tables = _tables(files, selection, old, tmp_path / "old")
        old_entries = files.zip_entries(old)
        old_bag = _bag(rs, old, tmp_path / "old")
    with rs.file_access("v1", whole=True, scratch=tmp_path) as (files, selection):
        selection = dataclasses.replace(selection, tables=[TableSpec()], layout=layout)
        new = files.plan_whole(selection, scratch=tmp_path)
        try:
            new_tables = _tables(files, selection, new, tmp_path / "new")
            new_entries = list(files.zip_entries(new))
            new_bag = _bag(rs, new, tmp_path / "new")
            return (
                (old, old_tables, old_entries, old_bag),
                (
                    dataclasses.replace(new, items=list(new.items)),
                    new_tables,
                    new_entries,
                    new_bag,
                ),
                {k: new.paths_for(*k) for k in old.paths},
            )
        finally:
            files.close_plan(new)


def _tables(files, selection, plan, folder):
    folder.mkdir(parents=True)
    return {
        rel: path.read_bytes()
        for rel, path in files.write_tables(selection, plan, folder)
    }


def _bag(rs, plan, folder):
    from civex.services import release_package

    folder.mkdir(parents=True, exist_ok=True)
    release_package.write_manifest(folder / "manifest-sha256.txt", plan)
    return (folder / "manifest-sha256.txt").read_text()


@pytest.mark.parametrize("pages", [None, 3])
@pytest.mark.parametrize("layout", [LAYOUT_TREE, LAYOUT_GROUPED, LAYOUT_FLAT])
def test_a_whole_plan_is_the_plan(tangled, layout, pages, tmp_path, monkeypatch):
    if pages:
        # Pages smaller than the release: what crosses from one page to the
        # next (a folder's files, a node met again, a table's rows) too.
        for module, name in (
            (file_access_service, "HOLDERS_PAGE"),
            (file_access_service, "TABLE_PAGE"),
            (file_plan_spill, "_ROWS"),
            (release_records, "_BATCH"),
        ):
            monkeypatch.setattr(module, name, pages)
    (
        (old, old_tables, old_entries, old_bag),
        (new, new_tables, new_entries, new_bag),
        paths,
    ) = _both(tangled, layout, tmp_path)
    assert old.items and len(old.items) == len(new.items)
    assert [dataclasses.asdict(i) for i in new.items] == [
        dataclasses.asdict(i) for i in old.items
    ]
    assert new.duplicates_dropped == old.duplicates_dropped > 0
    assert paths == old.paths
    assert new_entries == old_entries
    assert new_bag == old_bag
    assert [(t.name, t.kind, t.rows, t.columns, t.folder) for t in new.tables] == [
        (t.name, t.kind, t.rows, t.columns, t.folder) for t in old.tables
    ]
    assert new_tables == old_tables
    assert new.unavailable == old.unavailable
    assert old.unavailable and not old.complete
    if layout == LAYOUT_TREE:
        # The clashes really happened: tagged folders and told-apart files.
        assert any("~" in i.path.split("/")[1] for i in old.items)
        assert any("~" in i.path.rsplit("/", 1)[-1] for i in old.items)


def test_the_scratch_file_goes_when_the_plan_is_closed(tangled, tmp_path):
    with tangled.release_svc.file_access("v1", whole=True, scratch=tmp_path) as (
        files,
        selection,
    ):
        plan = files.plan_whole(
            dataclasses.replace(selection, tables=[TableSpec()]), scratch=tmp_path
        )
        assert len(list(tmp_path.glob("civex-plan-*.db"))) == 1
        files.close_plan(plan)
        assert not list(tmp_path.glob("civex-plan-*.db"))
    assert not list(tmp_path.glob("civex-frozen-*.db"))
