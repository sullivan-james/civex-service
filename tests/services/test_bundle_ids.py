"""A bundle names things by their ids: the project it came from, and each
schema, field and collection. A project made as a copy of a bundle or a
release keeps its own id and records where it came from."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from civex.context import AppContext
from civex.domain.bundle import ExportOptions
from civex.domain.exceptions import ValidationError
from civex.testing.projects import Projects


@pytest.fixture()
def others(tmp_path: Path):
    projects = Projects(tmp_path / "others")
    yield projects
    projects.close()


def _bundle(ctx: AppContext, tmp_path: Path) -> Path:
    ctx.schema_svc.create("sample")
    ctx.schema_svc.add_field("sample", "depth", "float")
    ctx.collection_svc.create("field")
    ctx.record_svc.add("field", "sample", {"depth": 2.0})
    ctx.commit()
    path = tmp_path / "b.civex.zip"
    ctx.bundle_svc.export(path, ExportOptions(include_files=False))
    return path


def test_a_bundle_carries_the_project_and_its_ids(ctx: AppContext, tmp_path: Path):
    path = _bundle(ctx, tmp_path)
    manifest = json.loads(zipfile.ZipFile(path).read("bundle.json"))
    assert manifest["project_id"] == str(ctx.sync_repo.meta().project_id)
    schema = ctx.schema_svc.get("sample")
    (written,) = manifest["schemas"]
    assert written["id"] == str(schema.id)
    assert written["fields"][0]["id"] == str(schema.fields[0].id)
    (collection,) = manifest["collections"]
    assert collection["id"] == str(ctx.collection_svc.get("field").id)
    assert ctx.bundle_svc.inspect(path).project_id == manifest["project_id"]


def test_a_copy_records_where_it_came_from(
    ctx: AppContext, others: Projects, tmp_path: Path
):
    path = _bundle(ctx, tmp_path)
    copy = others("copy")
    copy.bundle_svc.import_bundle(path, copy=True)
    copy.commit()
    meta = copy.sync_repo.meta()
    origin = str(ctx.sync_repo.meta().project_id)
    assert str(meta.project_id) != origin
    assert meta.derived_from == {"project_id": origin, "release": None}


def test_a_copy_that_fails_records_no_origin(
    ctx: AppContext, others: Projects, tmp_path: Path, monkeypatch
):
    path = _bundle(ctx, tmp_path)
    copy = others("copy")

    def broken(*args, **kwargs):
        raise RuntimeError("the disk filled up")

    monkeypatch.setattr(copy.bundle_svc, "_import", broken)
    with pytest.raises(RuntimeError):
        copy.bundle_svc.import_bundle(path, copy=True)
    assert copy.sync_repo.meta().derived_from is None


def test_reading_a_bundle_in_is_not_a_copy_unless_said(
    ctx: AppContext, others: Projects, tmp_path: Path
):
    path = _bundle(ctx, tmp_path)
    other = others("other")
    other.bundle_svc.import_bundle(path)
    other.commit()
    assert other.sync_repo.meta().derived_from is None


def test_a_project_is_no_copy_of_itself(ctx: AppContext, tmp_path: Path):
    path = _bundle(ctx, tmp_path)
    with pytest.raises(ValidationError, match="new one"):
        ctx.bundle_svc.import_bundle(path, copy=True)
    assert ctx.sync_repo.meta().derived_from is None


def test_release_json_names_the_project(ctx: AppContext, tmp_path: Path):
    _bundle(ctx, tmp_path)
    made = ctx.release_svc.create("v1", "Depths")
    ctx.commit()
    with ctx.release_svc.open_bundle(made.name) as (_, f):
        with zipfile.ZipFile(f) as zf:
            written = json.loads(zf.read("release.json"))
            manifest = json.loads(zf.read("bundle.json"))
    origin = str(ctx.sync_repo.meta().project_id)
    assert written["project_id"] == manifest["project_id"] == origin


def test_a_copy_follows_its_origin_from_the_bundles_design(
    ctx: AppContext, others: Projects, tmp_path: Path
):
    """The bundle's design (with the origin's ids) is the base a copy is at:
    a rename in the origin since then is one rename on the copy."""
    path = _bundle(ctx, tmp_path)
    manifest = json.loads(zipfile.ZipFile(path).read("bundle.json"))
    base = {"schemas": manifest["schemas"], "collections": manifest["collections"]}
    copy = others("copy")
    copy.bundle_svc.import_bundle(path, copy=True)
    copy.commit()
    ctx.schema_svc.update_field("sample", "depth", new_name="depth_m")
    ctx.commit()
    changes = copy.design_svc.changes(base, ctx.design_svc.current())
    # The rename, and the record name template that follows it.
    assert sorted((c.kind, c.target, c.attr) for c in changes) == [
        ("change", "schema", "display_template"),
        ("rename", "field", "name"),
    ]
    keys = [c.key for c in changes]
    result = copy.design_svc.apply(base, ctx.design_svc.current(), keys)
    assert sorted(result.applied) == sorted(keys) and not result.failed
    assert [f.name for f in copy.schema_svc.get("sample").fields] == ["depth_m"]


def test_a_fresh_copy_keeps_the_ids_so_its_design_is_the_bundles(
    ctx: AppContext, others: Projects, tmp_path: Path
):
    path = _bundle(ctx, tmp_path)
    manifest = json.loads(zipfile.ZipFile(path).read("bundle.json"))
    copy = others("copy")
    copy.bundle_svc.import_bundle(path, copy=True)
    copy.commit()
    design = {"schemas": manifest["schemas"], "collections": manifest["collections"]}
    assert copy.design_svc.changes(None, design) == []
    assert copy.design_svc.current()["schemas"][0]["id"] == str(
        ctx.schema_svc.get("sample").id
    )


def test_an_id_taken_here_is_replaced_by_a_new_one(
    ctx: AppContext, others: Projects, tmp_path: Path
):
    path = _bundle(ctx, tmp_path)
    other = others("other")
    other.bundle_svc.import_bundle(path)
    other.commit()
    # Renamed, so a second reading makes a new schema and collection by name
    # while the bundle's ids are held by the renamed ones.
    other.schema_svc.update("sample", new_name="older")
    other.collection_svc.update("field", new_name="older_field")
    other.commit()
    other.bundle_svc.import_bundle(path)
    other.commit()
    kept = other.schema_svc.get("older")
    made = other.schema_svc.get("sample")
    assert str(kept.id) == str(ctx.schema_svc.get("sample").id)
    assert made.id != kept.id and made.fields[0].id != kept.fields[0].id
    assert (
        other.collection_svc.get("field").id
        != other.collection_svc.get("older_field").id
    )


@pytest.mark.parametrize(
    ("theirs", "ours", "said"),
    [
        (
            {"unit": "ft"},
            {"unit": "m"},
            r"is in m here but in ft \(\[ft_i\]\) in the bundle",
        ),
        ({}, {"unit": "m"}, "is in m here but in no unit in the bundle"),
    ],
)
def test_a_bundle_in_another_unit_is_not_read_into_a_field(
    others: Projects, tmp_path: Path, theirs, ours, said
):
    src = others("src")
    src.schema_svc.create("sample")
    src.schema_svc.add_field("sample", "depth", "float", restrictions=theirs)
    src.collection_svc.create("field")
    src.record_svc.add("field", "sample", {"depth": 10.0})
    src.commit()
    path = tmp_path / "b.civex.zip"
    src.bundle_svc.export(path, ExportOptions(include_files=False))
    dst = others("dst")
    dst.schema_svc.create("sample")
    dst.schema_svc.add_field("sample", "depth", "float", restrictions=ours)
    dst.collection_svc.create("field")
    dst.commit()
    with pytest.raises(ValidationError, match=said):
        dst.bundle_svc.import_bundle(path)
    assert not dst.collection_svc.get("field").record_count


def test_a_bundle_in_the_same_unit_spelled_otherwise_is_read_in(
    others: Projects, tmp_path: Path
):
    src = others("src")
    src.schema_svc.create("cast")
    src.schema_svc.add_field("cast", "t", "float", restrictions={"unit": "degC"})
    src.collection_svc.create("sea")
    src.record_svc.add("sea", "cast", {"t": 4.0})
    src.commit()
    path = tmp_path / "b.civex.zip"
    src.bundle_svc.export(path, ExportOptions(include_files=False))
    dst = others("dst")
    dst.schema_svc.create("cast")
    dst.schema_svc.add_field("cast", "t", "float", restrictions={"unit": "°C"})
    dst.commit()
    assert dst.bundle_svc.import_bundle(path).records_added == 1
