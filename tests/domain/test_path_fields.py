"""The one path-reading engine: proposals from sample paths, rules applied by
`filename_extract`, the same reading the value_from_filename step does."""

from __future__ import annotations

import ast
import inspect
import re

import pytest

from civex.domain import filename_extract, path_fields as pf
from civex.workflows.builtins import save, value_from_filename

PATHS = [
    "site_A/2024-03-14/cam2_0412.tif",
    "site_A/2024-03-15/cam1_0001.tif",
    "site_B/2024-04-02/cam3_0950.tif",
    "site_B/2024-3-9/cam1_0002.tif",
    "site_A/2024-03-14/notes.txt",
]


def _main() -> pf.Proposal:
    return pf.propose(PATHS)[0]


def test_proposes_what_varies_named_by_the_word_before_it():
    p = _main()
    assert p.samples == 3
    assert p.shape == "site_*/<date>/cam*_*.tif"
    got = {f.rule.field: (f.rule.dtype, f.examples) for f in p.fields}
    assert got["site"] == ("string", ["A", "B"])
    assert got["date"][0] == "date"
    assert got["date"][1][0] == "2024-03-14"
    assert got["cam"] == ("integer", [2, 1, 3])
    # Zero-padded numbers stay text, as the spreadsheet import reads them.
    assert got["name_part_3"][0] == "string"


def test_shapes_are_counted_most_common_first():
    shapes = pf.propose(PATHS)
    assert [s.samples for s in shapes] == [3, 1, 1]


def test_rules_apply_to_paths_of_their_shape_only():
    rules = [f.rule for f in _main().fields]
    fits = pf.apply("site_C/2025-01-02/cam9_0003.tif", rules)
    assert fits.problem is None
    assert fits.values == {
        "site": "C",
        "date": "2025-01-02",
        "cam": 9,
        "name_part_3": "0003",
    }
    assert pf.apply("site_A/2024-03-14/notes.txt", rules).problem


def test_backslashes_and_leading_parts_read_the_same():
    rules = [f.rule for f in _main().fields]
    assert pf.apply(r"site_C\2025-01-02\cam9_0003.tif", rules).values["cam"] == 9
    assert pf.normalise("/a//b/./c.txt") == "a/b/c.txt"


def test_a_varying_extension_is_never_a_field():
    p = pf.propose(["r/a_1.jpg", "r/a_2.png"])[0]
    assert [f.rule.where for f in p.fields] == ["Name, part 2"]
    assert pf.apply("r/a_3.mp4", [p.fields[0].rule]).values == {"a": 3}


def test_dates_without_separators_and_with_times():
    p = pf.propose(["x/20240314_101500.wav", "x/20240315_093000.wav"])[0]
    (rule,) = [f.rule for f in p.fields]
    assert rule.dtype == "datetime"
    assert pf.read_one("x/20240316_120001.wav", rule) == "2024-03-16T12:00:01"


def test_check_names_bad_rules():
    bad = pf.FieldRule("when", "date", ("(\\d+)",))
    assert pf.check([bad])
    dup = pf.FieldRule("a", "string", ("(x)",))
    assert pf.check([dup, dup]) == ["Two rules fill 'a'. Keep one."]


def test_rules_round_trip():
    rule = _main().fields[0].rule
    assert pf.FieldRule.from_dict(rule.to_dict()) == rule


@pytest.mark.parametrize(
    "name,pattern,kind,fmt,want",
    [
        ("cam2_0412.tif", r"cam(\d+)", "integer", None, 2),
        ("cam2_0412.tif", r"_(\d+)", "float", None, 412.0),
        ("s_20240314.wav", r"_(\d{8})", "date", "YYYYMMDD", "2024-03-14"),
        ("plain.txt", r"(\w+)", "string", None, "plain"),
    ],
)
def test_the_step_reads_names_with_the_engine(name, pattern, kind, fmt, want):
    value, _ = filename_extract.read(name, pattern, kind, fmt)
    assert value == want


def test_the_step_and_key_reader_hold_no_parsing_of_their_own():
    """One engine: the step and the files half of Save read names
    only through `filename_extract`, never with their own regex search or
    number conversion."""
    for module in (value_from_filename, save):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert not (
                    isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "re"
                    and node.func.attr in ("search", "match", "fullmatch")
                ), f"{module.__name__} searches a name itself"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("float",), (
                    f"{module.__name__} converts a value itself"
                )
    src = inspect.getsource(value_from_filename.step)
    assert "filename_extract.read(" in src


def _survey() -> list[str]:
    return [
        f"{s}/{d}/{f}/sel_{n}{sep}{d}.wav"
        for s, d in (("s125", "20020814_115747"), ("s167", "20020820_101010"))
        for f, sep in (("clips", "_"), ("Clips", "_HICEAS_"), ("traced", "_"))
        for n in ("01", "02")
    ] + ["s125/20020814_115747/wav file/HICEAS020814-115747.wav"]


def _ways(part: pf.Part) -> dict:
    return {r.rule.dtype: r.examples[0] for r in part.readings}


def test_a_layout_is_the_folder_levels_and_the_files_by_type_and_folder():
    got = pf.layout(_survey())
    assert [_ways(f) for f in got.folders] == [
        {"integer": 125, "string": "s125"},
        {"datetime": "2002-08-14T11:57:47", "string": "20020814_115747"},
        {"string": "clips"},
    ]
    # Folders that differ in case are one.
    assert [(f.extension, f.folder, f.samples) for f in got.files] == [
        (".wav", "clips", 8),
        (".wav", "traced", 4),
        (".wav", "wav file", 1),
    ]


def test_names_written_differently_give_the_same_parts():
    clips = pf.layout(_survey()).files[0]
    parts = {p.name: p for p in clips.parts}
    number, when = parts["sel"].readings[0].rule, parts["date"].readings[0].rule
    for name in ("sel_7_20020814_115747.wav", "sel_7HICEAS-20020814_115747 (2).wav"):
        assert pf.read_one(f"new/x/clips/{name}", number) == 7
        assert pf.read_one(name, when) == "2002-08-14T11:57:47"
    assert pf.read_one("a/b/counsel_7.wav", number) is None


def test_a_group_of_files_is_told_by_its_pattern():
    paths = [*_survey(), "loose.wav"]
    groups = pf.layout(paths, ["traced", "HICEAS"]).files
    assert {(g.folder, g.text) for g in groups} == {
        ("clips", None),
        (None, "traced"),
        (None, "HICEAS"),
        ("", None),
    }
    for path in paths:
        of = [g for g in groups if re.search(g.pattern, path)]
        assert len(of) == 1, path
    assert sum(g.samples for g in groups) == len(paths)


def test_folders_that_are_values_are_not_sorts_of_file():
    (group,) = pf.layout(f"day {n}/img_{n}.jpg" for n in range(40)).files
    assert (group.folder, group.samples) == (None, 40)


def test_one_folder_named_wrongly_does_not_hide_what_the_level_is():
    paths = [f"2024-03-{d:02}/a.tif" for d in range(1, 9)] + ["misc/a.tif"]
    (level,) = pf.layout(paths).folders
    assert _ways(level)["date"] == "2024-03-01"
