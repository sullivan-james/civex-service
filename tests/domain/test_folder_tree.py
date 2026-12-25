"""Saying what folders are, and the rules and counts that makes."""

from __future__ import annotations

import re

import pytest

from civex.domain import folder_tree as ft, path_fields


def field(kind: str, name: str, dtype: str = "string", **kw) -> dict:
    return {"goes": "field", "kind": kind, "field": name, "dtype": dtype, **kw}


def file(kind: str, name: str, **kw) -> dict:
    return {"goes": "file", "kind": kind, "field": name, **kw}


SKIP, FOLDER = {"goes": "skip"}, {"goes": "folder"}


def name(match: str, *parts: dict, **kw) -> dict:
    return {"how": "name", "match": match, "parts": list(parts), **kw}


def rest(*parts: dict) -> dict:
    return {"how": "all", "parts": list(parts)}


def pattern(match: str, *parts: dict | None) -> dict:
    return {"how": "pattern", "match": match, "parts": list(parts)}


ENC = field("encounter", "name", names=True)
START = field("recording", "start", "datetime", names=True)
AUDIO = file("recording", "audio")

# An encounter a level higher than the others, and one odd folder.
PATHS = [
    "Steno/H2002/s125/2002-08-14 11-55-47/wav files/a.wav",
    "Steno/H2002/s125/2002-08-14 11-56-47/wav file/b.wav",
    "Steno/H2002/s167/2002-09-02 08-14-22/wav files/c.wav",
    "Steno/H2002/maps/m.jpg",
    "Steno/Palmyra s88/2005-07-19 09-12-44/wav files/d.wav",
]
TREE = {
    "": [name("Steno", field("encounter", "species", ref="species"))],
    "encounter.species": [
        name("Palmyra s88", ENC),
        rest(field("encounter", "project")),
    ],
    "encounter.project": [name("maps", SKIP), rest(ENC)],
    "encounter.name": [rest(START)],
    "recording.start": [pattern("wav file*", AUDIO)],
}


def folder(paths: list[str]) -> ft.Folder:
    out = ft.Folder()
    for p in paths:
        out.add(p, "." + p.rsplit(".", 1)[1] if "." in p.rsplit("/", 1)[-1] else "")
    return out


def read(tree: dict, path: str) -> dict | None:
    """What the rules a tree makes read from a path; it goes one way only."""
    hits = [w for w in ft.ways(ft.tree_from(tree)) if re.search(w.pattern, path)]
    assert len(hits) <= 1, path
    if not hits:
        return None
    got = path_fields.apply(path, hits[0].rules)
    assert got.problem is None, got.problem
    return {**got.values, "->": hits[0].dest.id}


def test_folders_are_read_by_what_they_are_in_not_how_deep():
    assert [read(TREE, p) for p in PATHS] == [
        {
            "encounter.species": "Steno",
            "encounter.project": "H2002",
            "encounter.name": e,
            "recording.start": s,
            "->": "recording.audio",
        }
        for e, s in (
            ("s125", "2002-08-14T11:55:47"),
            ("s125", "2002-08-14T11:56:47"),
            ("s167", "2002-09-02T08:14:22"),
        )
    ] + [
        None,
        {
            "encounter.species": "Steno",
            "encounter.name": "Palmyra s88",
            "recording.start": "2005-07-19T09:12:44",
            "->": "recording.audio",
        },
    ]


def test_a_look_counts_records_and_what_is_not_placed():
    got = ft.look(folder([*PATHS, "Steno/H2002/s125/notes/n.txt"]), ft.tree_from(TREE))
    assert (got.placed, got.skipped, got.open) == (4, 1, 1)
    assert got.counts == {"encounter": 3, "recording": 4}
    assert got.refs == {"encounter.species": ["Steno"]}
    assert [g.key for g in got.groups][:3] == [
        "",
        "encounter.species",
        "encounter.project",
    ]
    first = next(m for m in got.records if m.name == "s125")
    assert (first.values, first.files) == ({"species": "Steno", "project": "H2002"}, 2)
    assert first.inside == {"recording": 2}
    (inside,) = [g for g in got.groups if g.key == "encounter.name"]
    assert "notes" in [i.name for i in inside.items]
    # Notes is no start time, so it is still to be said.
    assert {i.name: i.row for i in inside.items}["notes"] is None


def test_the_files_a_record_has_no_room_for_are_said():
    paths = [f"2002-08-14 11-55-47/wav/{n}.wav" for n in "abc"]
    tree = {"": [rest(START)], "recording.start": [rest(AUDIO)]}
    got = ft.look(folder(paths), ft.tree_from(tree))
    assert (got.placed, got.open, got.groups[1].rows[0].over) == (1, 2, 2)
    # A list holds them all, and with no folder naming it each file is one.
    tree["recording.start"] = [rest({**AUDIO, "many": True})]
    assert ft.look(folder(paths), ft.tree_from(tree)).placed == 3
    each = {"": [rest(FOLDER)], "/in": [rest(AUDIO)]}
    got = ft.look(folder(paths), ft.tree_from(each))
    assert (got.placed, got.counts) == (3, {"recording": 3})
    (way,) = ft.ways(ft.tree_from(each))
    assert way.each and re.search(way.pattern, paths[0])


def test_a_pattern_reads_several_values_from_one_name():
    parts = [ENC, None, field("encounter", "day", "date")]
    for written in ("{1}_{2}_{3}", r"/(s\d+)_([a-z]+)_(.*)/"):
        tree = {
            "": [pattern(written, *parts)],
            "encounter.name": [name(".jpg", file("encounter", "photo"), file=True)],
        }
        assert read(tree, "s125_steno_2002-08-14/x.JPG") == {
            "encounter.name": "s125",
            "encounter.day": "2002-08-14",
            "->": "encounter.photo",
        }
        assert read(tree, "other/x.jpg") is None


def test_a_name_said_for_itself_wins_and_the_first_pattern_after_it():
    tree = {
        "": [
            rest(file("a", "rest")),
            pattern("s*", file("a", "s")),
            pattern("*1", file("a", "one")),
            name("s1", SKIP),
        ]
    }
    to = {n: (read(tree, f"{n}/f.x") or {}).get("->") for n in ("s1", "S2", "x1", "y")}
    assert to == {"s1": None, "S2": "a.s", "x1": "a.one", "y": "a.rest"}


@pytest.mark.parametrize(
    ("text", "dtype", "value"),
    [
        ("20020814_115547", "datetime", "2002-08-14T11:55:47"),
        ("Rec 2002-08-14", "date", "2002-08-14"),
        ("2002-13-45", "date", None),
        ("maps", "datetime", None),
        ("s125", "integer", 125),
        ("a1b2", "integer", None),
    ],
)
def test_what_a_name_reads_as(text, dtype, value):
    assert ft.reads(text, dtype) == value


def test_a_bad_pattern_is_said():
    assert ft.check(ft.tree_from({"": [pattern("/(/", ENC)]}))
    assert not ft.check(ft.tree_from({"": [pattern("{a}(b*", ENC)]}))


def test_only_what_was_chosen_is_looked_at():
    got = folder([*PATHS, "Other/x.wav"]).only([".wav"], ["Steno"])
    assert (
        got.types() == {".wav": 4}
        and "maps" not in got.kids["Steno"].kids["H2002"].kids
    )


def test_files_of_a_type_the_field_does_not_take_stay_out():
    paths = ["clips/a.wav", "clips/b.WAV", "clips/c.csv"]
    tree = {"": [rest({**AUDIO, "only": [".wav"]})]}
    got = ft.look(folder(["clips/a.wav", "clips/c.csv"]), ft.tree_from(tree))
    assert (got.placed, got.open, got.groups[0].rows[0].other) == (1, 1, 1)
    assert [bool(read(tree, p)) for p in paths] == [True, True, False]
