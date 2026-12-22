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
    ctx.record_svc.add(
        "north", "sample", {"season": "2024-06-03"}, parent_record_id=str(b.id)
    )
    ctx.commit()
    ctx.release_svc.update_project_citation(
        {
            "creators": [
                {"given": "Ada", "family": "Lovelace", "orcid": "0000-0002-1825-0097"}
            ],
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
        out = Path(result.dest)
        return ctx.release_svc.write_bag(
            "v1",
            out,
            plan,
            access=access,
            selection=selection,
            record=lambda made: access.add_to_export(out, made),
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
    assert (
        fields["season"]["type"] == "string"
        and "pattern" in fields["season"]["constraints"]
    )
    assert {
        "fields": ["parent_record_id"],
        "reference": {"resource": "site", "fields": ["id"]},
    } in sample["foreignKeys"]
    assert {
        "fields": ["near"],
        "reference": {"resource": "site", "fields": ["id"]},
    } in sample["foreignKeys"]
    site = by_name["site"]["schema"]
    assert {f["name"] for f in site["fields"]} >= {"where_lat", "where_lon"}
    assert site["uniqueKeys"] == [["name"]]
    photo = next(r for r in package["resources"] if r["path"].startswith("files/"))
    assert photo["hash"] == f"sha256:{survey['photo'].sha256}"
    assert photo["mediatype"] == "image/jpeg"
    # A field's description documents the data: it goes with it.
    assert fields_of(package, "site")["name"]["description"] == "kept back"
    # The export's marker is a tag file of the bag: listed, so checked.
    tags = (dest / "tagmanifest-sha256.txt").read_text()
    assert ".civex-export.json" in tags


def fields_of(package: dict, name: str) -> dict:
    (res,) = [r for r in package["resources"] if r["name"] == name]
    return {f["name"]: f for f in res["schema"]["fields"]}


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
    assert len([p for p in root.iterdir() if p.is_dir()]) == 1
    assert not list(root.glob("*.lease-*"))  # every export done with it


def test_leaving_descriptions_out_leaves_them_out_of_every_view(ctx, survey, tmp_path):
    import zipfile

    _bag(ctx, tmp_path / "with")
    ctx.release_svc.correct("v1", descriptions=False)
    ctx.commit()
    assert ctx.release_svc.get("v1").descriptions is False
    _bag(ctx, tmp_path / "without")
    for name, expected in (("with", True), ("without", False)):
        data = tmp_path / name / "data"
        texts = [
            (data / "datapackage.json").read_text(),
            (data / "datacite.json").read_text(),
        ]
        with zipfile.ZipFile(data / "bundle.civex.zip") as z:
            texts += [z.read("structure.json").decode(), z.read("bundle.json").decode()]
        for text in texts:
            assert ("kept back" in text) is expected, (name, text[:200])


def test_an_unknown_descriptions_value_is_refused(ctx, survey):
    from civex.domain.exceptions import ValidationError

    with pytest.raises(ValidationError, match="descriptions"):
        ctx.release_svc.correct("v1", descriptions="no")


def test_a_reference_outside_the_release_drops_its_foreign_key(tmp_path):
    """A reference to a record the release doesn't hold would make the
    package invalid: that key is not written, and the column says why."""
    from civex.domain.release import CitationFacts
    from civex.domain.citation import Citation

    data = tmp_path / "data"
    (data / "tables").mkdir(parents=True)
    a, b, c = (f"00000000-0000-4000-8000-00000000000{i}" for i in (1, 2, 3))
    (data / "tables" / "site.csv").write_text(f"id,name\n{a},A\n", "utf-8")
    (data / "tables" / "sample.csv").write_text(
        f"id,parent_record_id,near,far\n{b},{a},{a},{c}\n", "utf-8"
    )
    design = {
        "schemas": [
            {"name": "site", "fields": [{"name": "name", "type": "string"}]},
            {
                "name": "sample",
                "parent": "site",
                "fields": [
                    {"name": n, "type": "reference", "restrictions": {"schema": "site"}}
                    for n in ("near", "far")
                ],
            },
        ]
    }
    tables = [
        fl.Table("site", "tables/site.csv", ["id", "name"], 0, ""),
        fl.Table(
            "sample",
            "tables/sample.csv",
            ["id", "parent_record_id", "near", "far"],
            0,
            "",
        ),
    ]
    assert release_package._outside(tables, design, data) == {
        "sample": frozenset({"far"})
    }
    assert not (data / ".links.db").exists()
    doc = fl.ReleasePackage(
        facts=CitationFacts(
            name="v1",
            citation=Citation.from_dict({"title": "t"}),
            year="2026",
            date="2026-01-01",
            content_hash="sha256:x",
        ),
        design=design,
        tables=[
            dataclasses.replace(tables[1], outside=frozenset({"far"})),
            tables[0],
        ],
    )
    with open(data / "datapackage.json", "w", encoding="utf-8") as out:
        fl.write_package(doc, out)
    report = frictionless.validate(str(data / "datapackage.json"))
    assert report.valid, report.flatten(["type", "note"])
    sample = fields_of(json.loads((data / "datapackage.json").read_text()), "sample")
    assert sample["far"]["civex:outsideRelease"] is True
    assert "civex:outsideRelease" not in sample["near"]


def test_the_export_files_a_bag_lists_are_the_exports_own():
    from civex.services import file_access_service as fa

    assert release_package.EXPORT_TAGS == (fa.MARKER, fa.MISSING_NOTE)


def test_a_note_of_missing_files_is_a_listed_tag_file(tmp_path):
    from types import SimpleNamespace

    from civex.domain.crosswalk import bagit

    dest = tmp_path / "bag"
    (dest / "data").mkdir(parents=True)
    (dest / "data" / "release.json").write_text("{}", "utf-8")
    (dest / "MISSING.txt").write_text("These files could not be reached\n", "utf-8")
    payload = [
        release_package.generated("data/release.json", dest / "data" / "release.json")
    ]
    info = bagit.BagInfo("2026-01-01", 0, 0, None, None, None, None)
    release_package.write_bag(dest, SimpleNamespace(items=[]), payload, info)
    assert "MISSING.txt" in (dest / "tagmanifest-sha256.txt").read_text()
    bagit_lib.Bag(str(dest)).validate()


def _maker(calls: list[str]):
    def make(folder: Path, views: list[str]):
        calls.append("made")
        (folder / "data").mkdir(parents=True, exist_ok=True)
        path = folder / "data" / "x.txt"
        path.write_text(str(len(calls)), "utf-8")
        return {"civex": [release_package.generated("data/x.txt", path)]}, {}

    return make


def test_a_copy_an_export_is_reading_is_never_removed(tmp_path):
    calls: list[str] = []
    kw = dict(release_id="r", scratch=tmp_path, views=["civex"], make=_maker(calls))
    with release_package.generate(key="a" * 64, **kw) as first:
        # Another export, after the citation changed, makes a new copy ...
        with release_package.generate(key="b" * 64, **kw) as second:
            assert second.files[0].path.read_text() == "2"
        # ... and the one this export reads is still whole.
        assert first.files[0].path.read_text() == "1"
        # The same key at the same time: the copy there is used, not made.
        with release_package.generate(key="a" * 64, **kw) as again:
            assert again.files[0].path == first.files[0].path
    assert calls == ["made", "made"]
    with release_package.generate(key="b" * 64, **kw):
        pass
    root = release_package._cache_root(tmp_path, "r")
    # Once no export reads it, the old copy goes: one copy per release.
    assert [p.name for p in root.iterdir() if p.is_dir()] == ["b" * 32]


def test_a_broken_copy_is_made_again(tmp_path):
    calls: list[str] = []
    kw = dict(release_id="r", scratch=tmp_path, views=["civex"], make=_maker(calls))
    with release_package.generate(key="a" * 64, **kw) as made:
        made.files[0].path.unlink()
    with release_package.generate(key="a" * 64, **kw) as again:
        assert again.files[0].path.is_file()
    assert calls == ["made", "made"]


def test_the_least_recently_used_copies_go_past_the_budget(tmp_path):
    import os

    calls: list[str] = []
    kw = dict(scratch=tmp_path, views=["civex"], make=_maker(calls))
    with release_package.generate(key="a" * 64, release_id="r1", **kw):
        pass
    old = release_package._cache_root(tmp_path, "r1") / ("a" * 32)
    os.utime(old / "index.json", (1, 1))  # used long ago
    with release_package.generate(key="b" * 64, release_id="r2", **kw) as reading:
        # Under a budget for one copy, the older goes; the one being read stays.
        with release_package.generate(key="c" * 64, release_id="r3", budget=1, **kw):
            assert reading.files[0].path.is_file()
    assert not old.exists()
    assert (release_package._cache_root(tmp_path, "r2") / ("b" * 32)).exists()


def test_a_copy_being_made_keeps_its_lease_fresh(tmp_path, monkeypatch):
    import os
    import time

    monkeypatch.setattr(release_package, "LEASE_SECONDS", 0.2)
    seen: list[float] = []

    def make(folder: Path, views: list[str]):
        lease = next(folder.parent.glob(f"{folder.name}.lease-*"))
        os.utime(lease, (1, 1))  # as if it were old ...
        time.sleep(0.3)
        seen.append(lease.stat().st_mtime)  # ... renewed meanwhile
        return _maker([])(folder, views)

    kw = dict(release_id="r", scratch=tmp_path, views=["civex"], make=make)
    with release_package.generate(key="a" * 64, **kw):
        pass
    assert seen and seen[0] > time.time() - 5


def test_a_projects_cached_views_can_be_purged(ctx, survey, tmp_path):
    _bag(ctx, tmp_path / "a")
    root = release_package._cache_root(
        ctx.release_svc.scratch, str(ctx.release_svc.get("v1").id)
    )
    assert root.exists()
    ctx.release_svc.purge_views()
    # Under the lock, whose file stays for whoever waits on it.
    assert [p.name for p in root.iterdir()] == [".lock"]


def test_a_copy_left_half_made_counts_and_goes_once_its_lease_runs_out(tmp_path):
    import os

    calls: list[str] = []
    kw = dict(scratch=tmp_path, views=["civex"], make=_maker(calls))
    root = release_package._cache_root(tmp_path, "r1")
    crashed, making = root / ".making-crashed", root / ".making-live"
    for folder in (crashed, making):
        (folder / "data").mkdir(parents=True)
        (folder / "data" / "x.bin").write_bytes(b"x" * 10)
    lease = root / ".making-crashed.lease-1"
    lease.touch()
    os.utime(lease, (1, 1))  # its export died long ago
    (root / ".making-live.lease-1").touch()  # still being made
    with release_package.generate(key="a" * 64, release_id="r2", budget=1, **kw):
        pass
    assert not crashed.exists() and making.exists()
    # Under budget too: the release's next export tidies it away.
    (root / ".making-live.lease-1").unlink()
    with release_package.generate(key="b" * 64, release_id="r1", **kw):
        pass
    assert not making.exists()


def test_the_cache_key_names_the_files_not_how_many(ctx, survey):
    with ctx.release_svc.file_access("v1") as (access, selection):
        plan = access.plan(selection, fetch=True)
        before = release_package.files_digest(plan)
        moved = dataclasses.replace(
            plan,
            items=[
                dataclasses.replace(i, path="elsewhere/" + i.path) for i in plan.items
            ],
        )
        assert release_package.files_digest(moved) != before
