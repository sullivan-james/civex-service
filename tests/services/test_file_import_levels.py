"""A folder whose levels are records inside records, and whose files go in
different kinds: encounters, their recordings, their selections."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from civex.context import AppContext
from civex.domain import file_import as fi
from civex.domain.path_fields import FieldRule
from civex.services import file_import_runs as runs

DAY = r"(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})_(?P<hour>\d{2})(?P<minute>\d{2})(?P<second>\d{2})"
FILES = {
    "s125/20020814_115547/clips/sel_01.wav": b"c1",
    "s125/20020814_115547/clips/sel_02.wav": b"c2",
    "s125/20020814_115547/whole/HICEAS.wav": b"w1",
    "s125/20020814_115747/clips/sel_01.wav": b"c3",
    "s167/20020814_115547/clips/sel_01.wav": b"c4",
    "s167/20020814_115547/contours/sel_01.csv": b"k1",
}


def _above(rest: str) -> list[FieldRule]:
    return [
        FieldRule("encounter.name", "string", (f"^([^/]+)/[^/]+/{rest}$",)),
        FieldRule("recording.start", "datetime", (f"^[^/]+/{DAY}/{rest}$",)),
    ]


def _spec(**kw) -> fi.FileImportSpec:
    clip, contour = r"clips/sel_\d+\.wav", r"contours/sel_\d+\.csv"
    return fi.FileImportSpec(
        name="Survey",
        collection="sea",
        kind="selection",
        file_field="clip",
        rules=[*_above(clip), FieldRule("number", "string", (r"clips/sel_(\d+)",))],
        extensions=[".wav"],
        also=[
            fi.Sort(
                "recording",
                "audio",
                [
                    FieldRule("encounter.name", "string", (r"^([^/]+)/[^/]+/whole/",)),
                    FieldRule("start", "datetime", (f"^[^/]+/{DAY}/whole/",)),
                ],
                [".wav"],
            ),
            fi.Sort(
                "selection",
                "contour",
                [
                    *_above(contour),
                    FieldRule("number", "string", (r"contours/sel_(\d+)",)),
                ],
                [".csv"],
            ),
        ],
        given={"encounter": {fi.ALL: {"values": {"place": "Hawaii"}}}},
        **kw,
    )


@pytest.fixture()
def sea(ctx: AppContext, tmp_path: Path) -> Path:
    s = ctx.schema_svc
    s.create("encounter")
    s.add_field("encounter", "name", "string", required=True)
    s.add_field("encounter", "place", "string", required=True)
    s.create("recording", parent="encounter")
    s.add_field("recording", "start", "datetime", required=True)
    s.add_field("recording", "audio", "file")
    s.create("selection", parent="recording")
    s.add_field("selection", "number", "integer", required=True)
    s.add_field("selection", "clip", "file")
    s.add_field("selection", "contour", "file")
    ctx.collection_svc.create("sea")
    ctx.commit()
    for rel, data in FILES.items():
        p = tmp_path / "drive" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return tmp_path / "drive"


def _run(ctx: AppContext, spec: fi.FileImportSpec, root: Path) -> runs.RunInfo:
    return ctx.file_import_svc.run(ctx.file_import_svc.start(spec, str(root)).id)


def _of(ctx: AppContext, kind: str) -> list:
    return ctx.record_svc.find("sea", schema_name=kind, limit=100)


def _tree(ctx: AppContext) -> dict:
    enc = {r.id: r.data["name"] for r in _of(ctx, "encounter")}
    rec = {
        r.id: (enc[r.parent_record_id], str(r.data["start"])[11:16])
        for r in _of(ctx, "recording")
    }
    return {
        (*rec[r.parent_record_id], r.data["number"]): sorted(
            f for f in ("clip", "contour") if r.data.get(f)
        )
        for r in _of(ctx, "selection")
    }


def test_files_go_in_their_kinds_inside_the_records_their_folders_name(ctx, sea):
    done = _run(ctx, _spec(), sea)
    assert done.status == runs.DONE, done.error
    assert _tree(ctx) == {
        ("s125", "11:55", 1): ["clip"],
        ("s125", "11:55", 2): ["clip"],
        ("s125", "11:57", 1): ["clip"],
        ("s167", "11:55", 1): ["clip", "contour"],
    }
    assert {r.data["place"] for r in _of(ctx, "encounter")} == {"Hawaii"}
    audio = [
        r.data["audio"]["filename"]
        for r in _of(ctx, "recording")
        if r.data.get("audio")
    ]
    assert audio == ["HICEAS.wav"]
    # The recording and selection were there by then: their files went in them.
    assert done.counts == {runs.ADDED: 4, runs.FILLED: 2}


def test_again_makes_nothing(ctx, sea):
    _run(ctx, _spec(), sea)
    again = _run(ctx, _spec(), sea)
    assert again.counts == {runs.SKIPPED: 6}
    assert [len(_of(ctx, k)) for k in ("encounter", "recording", "selection")] == [
        2,
        3,
        4,
    ]


def test_a_check_lists_the_records_above_and_what_new_ones_need(ctx, sea):
    bare = replace(_spec(), given={})
    check = ctx.file_import_svc.check(bare, str(sea))
    enc, rec = check.levels
    assert (enc.kind, enc.new, enc.there, enc.needs) == ("encounter", 2, 0, ["place"])
    assert [r.name for r in enc.records] == ["s125", "s167"]
    assert (rec.new, rec.needs) == (3, [])
    assert {r.inside for r in rec.records} == {r.key for r in enc.records}
    svc = ctx.file_import_svc
    assert svc.still_needs(bare, enc) == ["place"]
    assert svc.still_needs(_spec(), enc) == []
    one = {"encounter": {enc.records[0].key: {"values": {"place": "Oahu"}}}}
    assert svc.still_needs(replace(bare, given=one), enc) == ["place"]


def test_a_folder_can_be_a_record_already_there(ctx, sea):
    etwe = ctx.record_svc.add("sea", "encounter", {"name": "Etwe", "place": "Kauai"})
    ctx.commit()
    given = {
        "encounter": {
            fi.ALL: {"values": {"place": "Hawaii"}},
            json.dumps(["s125"]): {"id": str(etwe.id)},
            json.dumps(["s167"]): {"values": {"place": "Oahu"}},
        }
    }
    spec = replace(_spec(), given=given)
    assert ctx.file_import_svc.check(spec, str(sea)).levels[0].there == 1
    _run(ctx, spec, sea)
    assert {r.data["name"]: r.data["place"] for r in _of(ctx, "encounter")} == {
        "Etwe": "Kauai",
        "s167": "Oahu",
    }
    assert _run(ctx, spec, sea).counts == {runs.SKIPPED: 6}


def test_all_the_files_can_be_in_one_record(ctx, sea):
    """The level the folders say nothing of: the person chose its record."""
    etwe = ctx.record_svc.add("sea", "encounter", {"name": "Etwe", "place": "Kauai"})
    ctx.commit()
    spec = _spec()
    spec = replace(
        spec, also=[], rules=[r for r in spec.rules if r.field != "encounter.name"]
    )
    assert ctx.file_import_svc.check(spec, str(sea)).problems == [
        "Say which Encounter the files are in."
    ]
    spec = replace(spec, given={"encounter": {fi.ALL: {"id": str(etwe.id)}}})
    _run(ctx, spec, sea)
    assert {r.parent_record_id for r in _of(ctx, "recording")} == {etwe.id}


def test_another_file_for_a_filled_record_is_left_then_replaced(ctx, sea):
    _run(ctx, _spec(), sea)
    (sea / "s167/20020814_115547/contours/sel_01.csv").write_bytes(b"k2")
    again = _run(ctx, _spec(), sea)
    assert again.counts == {runs.SKIPPED: 5, runs.LEFT: 1}
    got = ctx.file_import_svc.decide(again.id, fi.SAME_VALUES_OTHER_FILE, fi.REPLACE)
    assert got == {runs.REPLACED: 1}
    assert len(_of(ctx, "selection")) == 4


def test_a_spec_round_trips():
    assert (
        fi.FileImportSpec.from_dict(json.loads(json.dumps(_spec().to_dict())))
        == _spec()
    )


def test_a_file_goes_by_the_shape_of_its_name_not_its_folders(ctx, sea):
    """Folders read alike in every sort: only the name tells a clip from the
    whole recording beside it."""
    svc = ctx.file_import_svc
    got = svc.layout(svc.scan(str(sea)).samples, [], [])
    shapes = {f.shape: f for f in got.files}
    clip, whole = shapes["sel_*.wav"], shapes["HICEAS.wav"]

    def levels(start: str) -> list[FieldRule]:
        text = next(r for r in got.folders[0].readings if r.rule.dtype == "string")
        when = got.folders[1].readings[0]
        return [
            replace(text.rule, field="encounter.name"),
            replace(when.rule, field=start),
        ]

    number = replace(clip.parts[0].readings[0].rule, field="number")
    spec = replace(
        _spec(),
        rules=[*levels("recording.start"), number],
        pattern=clip.pattern,
        also=[
            fi.Sort(
                "recording",
                "audio",
                levels("start"),
                [".wav"],
                pattern=whole.pattern,
            )
        ],
    )
    assert _run(ctx, spec, sea).counts == {runs.ADDED: 4, runs.FILLED: 1}
