"""A release's bag with its Data Package: checked by the standards' own
validators (`bagit`, `frictionless`), and held to the crosswalk's round trip."""

from __future__ import annotations

import csv
import dataclasses
import json
from pathlib import Path

import bagit as bagit_lib
import frictionless
import pytest

from civex.context import AppContext
from civex.domain import crosswalk
from civex.domain.crosswalk import frictionless as fl
from civex.domain.crosswalk.contract import design_differences
from civex.services import release_package


@pytest.fixture
def survey(ctx: AppContext):
    s = ctx.schema_svc
    s.create("site")
    s.add_field("site", "name", "string", required=True, description="kept back")
    s.add_field("site", "kind", "string", restrictions={"choices": ["bog", "fen"]})
    s.add_field("site", "where", "geo")
    s.add_field("site", "photo", "file")
    s.add_field("site", "tags", "tags")
    s.add_field("site", "page", "url")
    s.set_unique_keys("site", [["name"]])
    s.create("sample", parent="site")
    s.add_field("sample", "depth", "float", restrictions={"unit": "m", "min": 0})
    s.add_field("sample", "count", "integer")
    s.add_field("sample", "taken", "date", restrictions={"precision": "day"})
    s.add_field("sample", "season", "date", restrictions={"precision": "month"})
    s.add_field("sample", "logged", "datetime")
    s.add_field("sample", "ok", "boolean")
    s.add_field("sample", "notes", "longtext")
    s.add_field("sample", "near", "reference", restrictions={"schema": "site"})
    ctx.collection_svc.create("north")
    photo = ctx.file_svc.store_bytes(b"a photo", "p.jpg")
    a = ctx.record_svc.add(
        "north",
        "site",
        {
            "name": "A",
            "kind": "bog",
            "where": {"type": "Point", "coordinates": [-3.2, 55.9]},
            "photo": photo.to_dict(),
            "tags": ["x", "y, z"],
            "page": "https://example.org/a",
        },
    )
    b = ctx.record_svc.add("north", "site", {"name": "B"})
    ctx.record_svc.add(
        "north",
        "sample",
        {
            "depth": 1.5,
            "count": 3,
            "taken": "2024-05-01",
            "season": "2024-05",
            "logged": "2024-05-01T10:00:00Z",
            "ok": True,
            "notes": "two\nlines",
            "near": str(b.id),
        },
        parent_record_id=str(a.id),
    )
    ctx.record_svc.add("north", "sample", {"season": "2024-06-03"}, parent_record_id=str(b.id))
    ctx.commit()
    ctx.release_svc.update_project_citation(
        {
            "creators": [{"given": "Ada", "family": "Lovelace", "orcid": "0000-0002-1825-0097"}],
            "licence": {"spdx_id": "CC-BY-4.0"},
            "keywords": ["peat"],
            "publisher": "Lab",
        }
    )
    ctx.release_svc.create("v1", "Peat survey")
    ctx.commit()
    return {"photo": photo}


def _bag(ctx: AppContext, dest: Path) -> list[tuple[str, Path]]:
    with ctx.release_svc.file_access("v1") as (access, selection):
        selection = ctx.release_svc.with_tables("v1", selection)
        plan = access.plan(selection, fetch=True)
        result = access.export(
            selection,
            dest,
            "copy",
            plan=dataclasses.replace(plan, tables=[]),
            prefix=release_package.FILES,
        )
        return ctx.release_svc.write_bag(
            "v1",
            Path(result.dest),
            plan,
            with_copy=True,
            access=access,
            selection=selection,
        )


def test_the_bag_and_its_data_package_are_valid(ctx, survey, tmp_path):
    dest = tmp_path / "release-v1"
    _bag(ctx, dest)
    bagit_lib.Bag(str(dest)).validate()
    data = dest / "data"
    report = frictionless.validate(str(data / fl.DATAPACKAGE_JSON))
    assert report.valid, report.flatten(["type", "note"])
    package = json.loads((data / fl.DATAPACKAGE_JSON).read_text())
    assert package["version"] == "v1" and package["title"] == "Peat survey"
    assert package["licenses"][0]["name"] == "CC-BY-4.0"
    (ada, lab) = package["contributors"]
    assert ada["givenName"] == "Ada" and ada["roles"] == ["creator"]
    assert ada["path"] == "https://orcid.org/0000-0002-1825-0097"
    assert lab == {"title": "Lab", "roles": ["publisher"]}
    by_name = {r["name"]: r for r in package["resources"]}
    sample = by_name["sample"]["schema"]
    fields = {f["name"]: f for f in sample["fields"]}
    assert fields["depth"]["civex:unit"] == "m"
    assert fields["taken"]["type"] == "date"
    assert fields["season"]["type"] == "string" and "pattern" in fields["season"]["constraints"]
    assert {"fields": ["parent_record_id"], "reference": {"resource": "site", "fields": ["id"]}} in sample["foreignKeys"]
    assert {"fields": ["near"], "reference": {"resource": "site", "fields": ["id"]}} in sample["foreignKeys"]
    site = by_name["site"]["schema"]
    assert {f["name"] for f in site["fields"]} >= {"where_lat", "where_lon"}
    assert site["uniqueKeys"] == [["name"]]
    photo = next(r for r in package["resources"] if r["path"].startswith("files/"))
    assert photo["hash"] == f"sha256:{survey['photo'].sha256}"
    assert photo["mediatype"] == "image/jpeg"
    # A field's description is kept back, as from a deposit.
    assert "kept back" not in (data / fl.DATAPACKAGE_JSON).read_text()


def test_the_tables_are_the_deposits_tables(ctx, survey, tmp_path):
    """One table writer: a row per record, its id and parent's, then fields."""
    dest = tmp_path / "release-v1"
    _bag(ctx, dest)
    with open(dest / "data" / "tables" / "site.csv", encoding="utf-8") as f:
        header = next(csv.reader(f))
    assert header[:2] == ["id", "parent_record_id"]
    assert header[-2:] == ["created_at", "updated_at"]


def test_the_package_reads_back_as_the_release_design(ctx, survey, tmp_path):
    """The round trip of the registry's contract, on the package a release
    writes: what comes back differs only where the registry says it is lost."""
    dest = tmp_path / "release-v1"
    _bag(ctx, dest)
    files = {fl.DATAPACKAGE_JSON: (dest / "data" / fl.DATAPACKAGE_JSON).read_bytes()}
    back = fl.FRICTIONLESS.import_("design", files)
    from civex.domain.release import public_structure

    before = fl.design_of(public_structure(ctx.release_svc.release_structure("v1")))
    cells = crosswalk.registry().by_standard("frictionless")
    for concept, how in design_differences(before, back).items():
        grade = cells[concept].grade if concept in cells else None
        assert grade in (("none",) if how == "missing" else ("lossy", "none")), concept
