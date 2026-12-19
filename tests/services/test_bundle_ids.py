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
    made = ctx.release_svc.create("v1", "Depths", authors=[{"name": "Ada"}])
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
