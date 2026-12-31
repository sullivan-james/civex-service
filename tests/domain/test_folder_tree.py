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


# -- file rules: any depth, whatever the folders between are called -----------

CLIP = file("selection", "clip", only=(".wav",))
CONTOUR = file("selection", "contour")


def rule(match: str, choice: dict, inside: str = "") -> dict:
    return {**pattern(match, choice), "file": True, "inside": inside}


DEEP = [
    "s1/a wav clips/sel_1.wav",
    "s1/b/Wav Clips/deeper/sel_2.WAV.wav",
    "s1/b/other/sel_3.wav",
    "s1/b/csv/sel_1.csv",
    "s1/b/csv/readme.txt",
    "s2/loose.csv",
]
RULED = {
    "": [rest(ENC)],
    "encounter.name": [
        rule("*.wav", CLIP, "*wav clips"),
        rule("*.csv", CONTOUR),
        name("b", FOLDER),
        rest(SKIP),
    ],
}


def _agrees(tree: dict, paths: list[str]) -> dict[str, str]:
    """Where each file goes, as the folder's view and the rules a run uses
    both say; and as many as a look counts."""
    got = ft.tree_from(tree)
    every = [p.rsplit("/", n)[0] for p in paths for n in range(1, p.count("/") + 1)]
    lines = ft.view(folder(paths), got, every)["lines"]
    goes = {x.path: next(iter(x.goes)) for x in lines if not x.folder}
    for path in paths:
        by_rule = read(tree, path)
        assert (by_rule["->"] if by_rule else None) == (
            goes[path] if "." in goes[path] else None
        ), path
    look = ft.look(folder(paths), got)
    values = list(goes.values())
    assert look.placed == sum("." in g for g in values)
    assert (look.skipped, look.open) == (values.count("skip"), values.count("open"))
    return goes


def test_a_file_rule_takes_files_however_deep():
    assert _agrees(RULED, DEEP) == {
        DEEP[0]: "selection.clip",
        DEEP[1]: "selection.clip",
        DEEP[2]: "open",
        DEEP[3]: "selection.contour",
        DEEP[4]: "open",
        DEEP[5]: "selection.contour",
    }


def test_file_rules_come_in_order_and_before_the_folders_inside():
    tree = {
        "": [rule("sel_1.*", SKIP), rule("*.wav", CLIP), rest(ENC)],
        "encounter.name": [rest(AUDIO)],
    }
    assert set(_agrees(tree, DEEP).values()) == {
        "skip",
        "selection.clip",
        "recording.audio",
        "open",  # a loose file: only the folders are said
    }


def test_a_type_the_field_does_not_take_is_still_to_place():
    tree = {"": [rule("sel_*", CLIP), rest(SKIP)]}
    got = _agrees(tree, DEEP)
    assert (got[DEEP[0]], got[DEEP[3]], got[DEEP[4]]) == (
        "selection.clip",
        "open",
        "skip",
    )


def test_folders_the_rules_empty_need_nothing_said():
    look = ft.look(folder(DEEP), ft.tree_from(RULED))
    group = next(g for g in look.groups if g.key == "encounter.name")
    assert [i.name for i in group.items] == ["b"]
    assert (group.taken, [t.files for t in group.rows][:2]) == (1, [2, 2])


def test_a_view_shows_only_what_is_asked():
    tree = ft.tree_from(RULED)
    got = ft.view(folder(DEEP), tree, show="open")
    assert [x.path for x in got["lines"] if not x.folder] == [DEEP[2], DEEP[4]]
    assert got["files"] == 2
    by_row = ft.view(folder(DEEP), tree, show="row:0:encounter.name")
    assert by_row["files"] == 2
    assert by_row["goes"] == {"selection.clip": 2, "selection.contour": 2, "open": 2}
    closed = ft.view(folder(DEEP), tree)["lines"]
    assert [(x.path, x.is_, x.files) for x in closed] == [
        ("s1", "encounter.name", 5),
        ("s2", "encounter.name", 1),
    ]


def test_files_whose_names_were_not_kept_are_still_counted():
    big = ft.Folder()
    for p in DEEP:
        big.add(p, "." + p.rsplit(".", 1)[1], named=False)
    look = ft.look(big, ft.tree_from({"": [rest(SKIP)]}))
    assert look.skipped == 6
    assert ft.view(big, ft.tree_from({"": [rest(SKIP)]}))["goes"] == {"skip": 6}


@pytest.mark.parametrize(
    ("shape", "part", "dtype", "want"),
    [
        ("sel_{1}_*", 0, "integer", 7),
        ("sel_{1}_*", 0, "string", "07"),
        ("sel_{1}_{2}.wav", 1, "string", "H020814"),
        (r"/sel_(\d+)_([A-Z]).*/", 1, "string", "H"),
        ("clip_{1}*", 0, "integer", None),
        ("sel_{1}_{2}", 1, "string", "H020814"),
        ("*_{1}", 0, "string", "H020814"),
    ],
)
def test_a_pattern_of_ones_own_reads_a_files_name(shape, part, dtype, want):
    regex = ft.name_patterns(shape, part, dtype)
    rules = [path_fields.FieldRule("f", dtype, regex)]
    got = path_fields.apply("s1/sel_99_x/sel_07_H020814.wav", rules)
    assert got.values.get("f") == want


def test_an_expression_of_ones_own_stays_within_a_name():
    """`.+`, `[^x]` and `\\S` would else run on over the folders inside, and a
    run would put files where the page never said."""
    station = field("encounter", "name", names=True)
    area = field("encounter", "area")
    paths = [
        "2022-07-01_camA/Images/a.wav",
        "2022-07-01_camA/processed/crops/b.wav",
        "2022-07-02_camB/Images/c.wav",
    ]
    for shape in (
        r"/([\d-]+)_(.+)/",
        r"/^([^_]+)_(\S+)$/",
        r"/([\d-]+)_([^x]+)/",
        r"/([\d-]+)_([ -~]+)/",
        r"/([\d-]+)_(.*)(?<!old)/",
    ):
        parts = [area, station]
        tree = {
            "": [{"how": "pattern", "match": shape, "parts": parts}],
            "encounter.name": [name("Images", AUDIO), name("processed", FOLDER)],
            "encounter.name/in": [rest(SKIP)],
        }
        got = _agrees(tree, paths)
        assert list(got.values()) == ["recording.audio", "skip", "recording.audio"]
        assert read(tree, paths[0])["encounter.name"] == "camA", shape


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("17Jul2022", "2022-07-17"),
        ("Set 3 May, 2021 B", "2021-05-03"),
        ("2020_September_09", "2020-09-09"),
        ("17Marsh2022", None),
        ("Mayfield 2022", None),
        ("31Feb2022", None),
        ("2022-07-17", "2022-07-17"),
    ],
)
def test_a_month_may_be_a_word(text, want):
    assert ft.reads(text, "date") == want


def test_a_name_that_cannot_be_what_its_rule_says_is_counted():
    tree = {"": [pattern("s*", field("recording", "start", "date", names=True))]}
    look = ft.look(folder(["s1/a.wav", "s2 2022-07-01/b.wav"]), ft.tree_from(tree))
    row = look.groups[0].rows[0]
    assert (row.folders, row.unread) == (1, 1)


def test_names_that_are_the_same_make_one_record():
    paths = ["River Bend/a.wav", "river_bend/b.wav", "Hill/c.wav"]
    tree = ft.tree_from({"": [rest(ENC)]})
    assert ft.look(folder(paths), tree).counts == {"encounter": 3}
    same = {"encounter.name": {"river_bend": "River Bend"}}
    look = ft.look(folder(paths), tree, same)
    assert look.counts == {"encounter": 2}
    assert look.texts == {"encounter.name": ["River Bend", "river_bend", "Hill"]}
