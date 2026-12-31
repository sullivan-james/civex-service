"""An import made by saying what each folder is (`spec.tree`), run on real
folders: references, unique keys, details, uneven depths."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from civex.context import AppContext
from civex.domain import file_import as fi
from civex.services import file_import_runs as runs

PATHS = [
    "Steno/North/s125/2002-08-14 11-55-47/wav files/a.wav",
    "Steno/North/s125/2002-08-14 11-56-47/wav file/b.wav",
    "Steno/North/s167/2002-09-02 08-14-22/wav files/c.wav",
    "tursiops/South s88/2005-07-19 09-12-44/wav files/d.wav",
    "tursiops/notes/n.txt",
]


def _is(kind: str, field: str, dtype: str = "string", **kw: Any) -> dict:
    return {"goes": "field", "kind": kind, "field": field, "dtype": dtype, **kw}


SPECIES = _is("encounter", "species", ref="species")
ENC = _is("encounter", "name", names=True)
START = _is("recording", "start", "datetime", names=True)
AUDIO = {"goes": "file", "kind": "recording", "field": "audio"}


def _all(*parts: dict) -> dict:
    return {"how": "all", "parts": list(parts)}


def _name(match: str, part: dict) -> dict:
    return {"how": "name", "match": match, "parts": [part]}


TREE = {
    "": [_all(SPECIES)],
    "encounter.species": [
        _name("South s88", ENC),
        _name("notes", {"goes": "skip"}),
        _all(_is("encounter", "area")),
    ],
    "encounter.area": [_all(ENC)],
    "encounter.name": [_all(START)],
    "recording.start": [{"how": "pattern", "match": "wav file*", "parts": [AUDIO]}],
}


def _spec(**kw: Any) -> fi.FileImportSpec:
    raw = {"name": "Survey", "collection": "sea", "tree": TREE, **kw}
    return fi.FileImportSpec.from_dict(raw)


@pytest.fixture()
def sea(ctx: AppContext, tmp_path: Path) -> Path:
    s = ctx.schema_svc
    s.create("species")
    s.add_field("species", "latin", "string", required=True)
    s.create("encounter")
    s.add_field("encounter", "name", "string", required=True)
    s.add_field("encounter", "area", "string")
    s.add_field("encounter", "place", "string", required=True)
    s.add_field("encounter", "species", "reference", restrictions={"schema": "species"})
    s.set_unique_keys("encounter", [["name", "place"]])
    s.create("recording", parent="encounter")
    s.add_field("recording", "start", "datetime", required=True)
    s.add_field("recording", "audio", "file")
    s.set_unique_keys("recording", [["start"]])
    ctx.collection_svc.create("sea")
    ctx.record_svc.add("sea", "species", {"latin": "Steno"})
    ctx.commit()
    for rel in PATHS:
        p = tmp_path / "drive" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(rel.encode())
    return tmp_path / "drive"


GIVEN = {"encounter": {fi.ALL: {"values": {"place": "Hawaii"}}}}
NEW = {"encounter.species": {"tursiops": {"new": True}}}


def _run(ctx: AppContext, spec: fi.FileImportSpec, root: Path) -> runs.RunInfo:
    return ctx.file_import_svc.run(ctx.file_import_svc.start(spec, str(root)).id)


def _of(ctx: AppContext, kind: str) -> list:
    return ctx.record_svc.find("sea", schema_name=kind, limit=100)


def _look(ctx: AppContext, spec: fi.FileImportSpec, root: Path):
    return ctx.file_import_svc.look(ctx.file_import_svc.scan(str(root)), spec)


def test_a_name_is_the_one_record_called_that_else_it_is_asked(ctx, sea):
    (steno,) = _of(ctx, "species")
    got = _look(ctx, _spec(), sea)
    assert got.links == {
        "encounter.species": {
            "Steno": {"id": str(steno.id), "name": "Steno"},
            "tursiops": None,
        }
    }
    assert (got.found.placed, got.found.skipped, got.found.open) == (4, 1, 0)
    assert got.found.counts == {"encounter": 3, "recording": 4}
    assert got.naming["encounter"] == "name" and got.unplaced == []
    # Nobody said what tursiops is, so its files don't come in unsaid.
    check = ctx.file_import_svc.check(_spec(given=GIVEN), str(sea))
    assert (check.files, check.unfit) == (3, 1)
    assert "encounter.species" in check.unfit_groups[0].reason


def test_the_folders_come_in_as_records_with_their_details(ctx, sea):
    done = _run(ctx, _spec(given=GIVEN, links=NEW), sea)
    assert (done.status, done.counts) == (runs.DONE, {runs.ADDED: 4}), done.error
    species = {str(r.id): r.data["latin"] for r in _of(ctx, "species")}
    assert sorted(species.values()) == ["Steno", "tursiops"]
    assert {
        r.data["name"]: (species[r.data["species"]], r.data.get("area"))
        for r in _of(ctx, "encounter")
    } == {
        "s125": ("Steno", "North"),
        "s167": ("Steno", "North"),
        "South s88": ("tursiops", None),
    }
    assert len(_of(ctx, "recording")) == 4
    again = _run(ctx, _spec(given=GIVEN, links=NEW), sea)
    assert again.counts == {runs.SKIPPED: 4}
    assert [len(_of(ctx, k)) for k in ("species", "encounter", "recording")] == [
        2,
        3,
        4,
    ]


def test_a_record_there_is_found_by_its_key_and_gains_only_what_it_lacks(ctx, sea):
    there = ctx.record_svc.add("sea", "encounter", {"name": "s125", "place": "Hawaii"})
    kept = ctx.record_svc.add(
        "sea", "encounter", {"name": "s167", "place": "Hawaii", "area": "West"}
    )
    ctx.record_svc.add("sea", "encounter", {"name": "South s88", "place": "Fiji"})
    ctx.commit()
    spec = _spec(given=GIVEN, links=NEW)
    check = ctx.file_import_svc.check(spec, str(sea))
    (enc,) = [x for x in check.levels if x.kind == "encounter"]
    assert (enc.new, enc.there) == (1, 2)
    assert any("s167" in w and "area" in w for w in check.warnings)
    _run(ctx, spec, sea)
    by_id = {r.id: r.data for r in _of(ctx, "encounter")}
    assert len(by_id) == 4  # South s88 of another place is another encounter
    assert by_id[there.id]["area"] == "North" and by_id[there.id]["species"]
    assert by_id[kept.id]["area"] == "West" and by_id[kept.id]["species"]


def test_one_encounter_in_two_folders_that_disagree_is_said(ctx, sea):
    extra = sea / "Steno/West/s125/2003-01-01 00-00-00/wav files/e.wav"
    extra.parent.mkdir(parents=True)
    extra.write_bytes(b"e")
    check = ctx.file_import_svc.check(_spec(given=GIVEN, links=NEW), str(sea))
    assert any("s125" in w and "area" in w for w in check.warnings)
    (enc,) = [x for x in check.levels if x.kind == "encounter"]
    assert enc.new == 3


def test_a_saved_import_keeps_what_was_said(ctx, sea):
    svc = ctx.file_import_svc
    key = svc.save(_spec(given=GIVEN, links=NEW))
    kept = svc.get_saved(key)
    assert kept.tree == _spec().tree and kept.links == NEW
    (sea / "Steno/North/s125/2002-08-14 11-55-47/pics").mkdir()
    (sea / "Steno/North/s125/2002-08-14 11-55-47/pics/p.jpg").write_bytes(b"p")
    got = _look(ctx, kept, sea)
    inside = next(g for g in got.found.groups if g.key == "recording.start")
    assert [i.name for i in inside.items if i.row is None] == ["pics"]
    assert got.found.open == 1


def test_files_with_no_folder_to_name_them_are_told_apart_by_their_names(ctx, sea):
    for day in (1, 2, 3):
        p = sea.parent / "flat" / "s9" / f"rec_2004010{day}_000000.wav"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(bytes([day]))
    wav = {"how": "all", "match": ".wav", "file": True, "parts": [AUDIO]}
    spec = _spec(tree={"": [_all(ENC)], "encounter.name": [wav]}, given=GIVEN)
    look = _look(ctx, spec, sea.parent / "flat")
    assert look.found.placed == 3
    (when,) = [
        r.rule
        for part in look.names["recording"]
        for r in part.readings
        if r.rule.dtype == "datetime"
    ]
    spec = _spec(
        tree={"": [_all(ENC)], "encounter.name": [wav]},
        given=GIVEN,
        names={"recording": [{**when.to_dict(), "field": "start"}]},
    )
    done = _run(ctx, spec, sea.parent / "flat")
    assert done.counts == {runs.ADDED: 3}, done.error
    assert len({str(r.data["start"]) for r in _of(ctx, "recording")}) == 3


def test_a_kind_that_reads_its_files_names_does_so_here(ctx, sea):
    rule = {"from_filename": {"field": "audio", "pattern": ["YYYYMMDD_HHmmSS"]}}
    ctx.schema_svc.update_field("recording", "start", restrictions=rule)
    ctx.commit()
    root = sea.parent / "flat"
    for day in (1, 2):
        # The folder's own date isn't the file's.
        p = root / "s9" / "wav 20010101_000000" / f"2004010{day}_000000.wav"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(bytes([day]))
    tree = {"": [_all(ENC)], "encounter.name": [_all(AUDIO)]}
    done = _run(ctx, _spec(tree=tree, given=GIVEN), root)
    assert done.counts == {runs.ADDED: 2}, done.error
    days = sorted(str(r.data["start"])[:10] for r in _of(ctx, "recording"))
    assert days == ["2004-01-01", "2004-01-02"]
    assert _run(ctx, _spec(tree=tree, given=GIVEN), root).counts == {runs.SKIPPED: 2}


def test_what_one_record_lacks_is_said_of_it_and_finds_it_again(ctx, sea):
    """An encounter outside an area folder: its area is given, and is part of
    what tells encounters apart."""
    ctx.schema_svc.set_unique_keys("encounter", [["name", "area"]])
    ctx.schema_svc.update_field("encounter", "area", required=True)
    ctx.commit()
    check = ctx.file_import_svc.check(_spec(given=GIVEN, links=NEW), str(sea))
    needs = {
        r.name.split(" · ")[-1]: "area" in r.needs
        for level in check.levels
        if level.kind == "encounter"
        for r in level.records
    }
    assert needs == {"s125": False, "s167": False, "South s88": True}
    # The recordings are counted though their files go straight in them.
    assert {x.kind: x.new for x in check.levels} == {"encounter": 3, "recording": 4}
    values = {"place": "Hawaii", "area": "West"}
    spec = _spec(given={"encounter": {fi.ALL: {"values": values}}}, links=NEW)
    for _ in range(2):
        assert _run(ctx, spec, sea).status == runs.DONE
        areas = {r.data["name"]: r.data["area"] for r in _of(ctx, "encounter")}
        assert len(_of(ctx, "encounter")) == 3
    assert areas == {"s125": "North", "s167": "North", "South s88": "West"}


def test_two_files_for_one_record_are_said_before_the_run(ctx, sea):
    twice = sea / "Steno/North/s125/2002-08-14 11-55-47/wav files/again.wav"
    twice.write_bytes(b"again")
    spec = _spec(given=GIVEN, links=NEW)
    check = ctx.file_import_svc.check(spec, str(sea))
    assert any(w.startswith("1 file is for a record") for w in check.warnings)
    assert _run(ctx, spec, sea).counts == {runs.ADDED: 4, runs.LEFT: 1}
