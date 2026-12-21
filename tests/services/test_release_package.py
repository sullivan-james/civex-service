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
    assert "created_at" not in header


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


# -- the views a release offers ---------------------------------------------------


def _files(dest: Path) -> set[str]:
    return {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}


def test_release_json_names_each_view_with_its_hash(ctx, survey, tmp_path):
    from civex.domain import release_views

    dest = tmp_path / "release-v1"
    _bag(ctx, dest)
    entries = json.loads((dest / "data" / "release.json").read_text())["views"]
    assert [e["view"] for e in entries] == list(release_views.DEFAULT)
    by_view = {e["view"]: e for e in entries}
    assert by_view["datapackage"]["version"] == "2.0"
    assert "sha256" not in by_view["bagit"]  # a bag checks itself
    # Anyone can check a view from the manifest's lines alone.
    lines = (dest / "manifest-sha256.txt").read_text().splitlines()
    own = [
        (path, sha)
        for sha, path in (line.split("  ", 1) for line in lines)
        if path.startswith("data/tables/") or path == "data/datapackage.json"
    ]
    assert by_view["datapackage"]["sha256"] == release_views.view_hash(own)


def test_a_release_gives_only_the_views_it_offers(ctx, survey, tmp_path):
    ctx.release_svc.correct("v1", views=["civex"])
    ctx.commit()
    dest = tmp_path / "release-v1"
    _bag(ctx, dest)
    got = _files(dest)
    assert "data/bundle.civex.zip" in got and "data/release.json" in got
    assert not {"bagit.txt", "data/datapackage.json", "data/datacite.json"} & got
    assert not any(p.startswith("data/tables/") for p in got)
    entries = json.loads((dest / "data" / "release.json").read_text())["views"]
    assert [e["view"] for e in entries] == ["civex"]


def test_an_unknown_view_is_refused(ctx, survey):
    from civex.domain.exceptions import ValidationError

    with pytest.raises(ValidationError, match="Unknown view"):
        ctx.release_svc.correct("v1", views=["ro-crate"])


def test_datacite_without_a_publisher_is_left_out_and_says_why(ctx, survey, tmp_path):
    ctx.release_svc.correct("v1", citation={"publisher": None})
    ctx.commit()
    release = ctx.release_svc.get("v1")
    assert ctx.release_svc.view_problems(release) == {
        "datacite": ["DataCite needs a publisher"]
    }
    dest = tmp_path / "release-v1"
    _bag(ctx, dest)
    assert "data/datacite.json" not in _files(dest)
    bagit_lib.Bag(str(dest)).validate()


def test_views_are_made_once_and_again_when_the_citation_changes(
    ctx, survey, tmp_path, monkeypatch
):
    made = []
    real = release_package.write_datapackage

    def counting(*args, **kwargs):
        made.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(release_package, "write_datapackage", counting)
    _bag(ctx, tmp_path / "a")
    _bag(ctx, tmp_path / "b")
    assert len(made) == 1  # the second came from the cache
    assert (tmp_path / "a" / "data" / "datapackage.json").read_bytes() == (
        tmp_path / "b" / "data" / "datapackage.json"
    ).read_bytes()
    ctx.release_svc.correct("v1", citation={"publisher": "Other lab"})
    ctx.commit()
    _bag(ctx, tmp_path / "c")
    assert len(made) == 2
    record = json.loads((tmp_path / "c" / "data" / "datacite.json").read_text())
    assert record["publisher"]["name"] == "Other lab"
    # One cached copy per release.
    release_id = str(ctx.release_svc.get("v1").id)
    root = release_package._cache_root(ctx.release_svc.scratch, release_id)
    assert [p.name for p in root.parent.iterdir()] == [root.name]
