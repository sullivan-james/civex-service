"""The one rule for a file already in the collection, and the saved import's
own checks."""

from __future__ import annotations

import pytest

from civex.domain import file_import as fi
from civex.domain.path_fields import FieldRule

A = ("a",)
B = ("b",)


@pytest.mark.parametrize(
    "key,content_holders,value_holders,want",
    [
        (A, [], [], fi.NEW),
        (A, [A], [], fi.SAME_FILE_SAME_VALUES),
        (A, [B], [], fi.SAME_FILE_OTHER_VALUES),
        (A, [B, A], [], fi.SAME_FILE_SAME_VALUES),
        (A, [], ["other"], fi.SAME_VALUES_OTHER_FILE),
        (A, [], ["me"], fi.NEW),  # same content found by value only: not changed
        # No fields to compare: only content decides.
        (None, [None], [], fi.SAME_FILE_SAME_VALUES),
        (None, [], ["other"], fi.NEW),
    ],
)
def test_classify(key, content_holders, value_holders, want):
    assert fi.classify(key, content_holders, value_holders, "me") == want


def test_defaults_never_overwrite_or_add_a_flagged_file():
    spec = fi.FileImportSpec("x", "c", "k", "file")
    assert fi.action(spec, fi.NEW) == fi.ADD
    assert fi.action(spec, fi.SAME_FILE_SAME_VALUES) == fi.SKIP
    assert fi.action(spec, fi.SAME_FILE_OTHER_VALUES) == fi.LEAVE
    assert fi.action(spec, fi.SAME_VALUES_OTHER_FILE) == fi.LEAVE


def test_values_compare_numbers_by_value():
    n = {"n": "integer"}
    assert fi.values_key({"n": "01"}, n) == fi.values_key({"n": 1}, n)
    assert fi.values_key({"n": 1}, {}) is None
    # Text is compared as text; a datetime as the instant it stands for.
    t = {"t": "string"}
    assert fi.values_key({"t": "007"}, t) != fi.values_key({"t": "7"}, t)
    d = {"d": "datetime"}
    assert fi.values_key({"d": "2024-03-14T10:20:30"}, d) == fi.values_key(
        {"d": "2024-03-14T10:20:30+00:00"}, d
    )
    assert fi.values_key({"d": "2024-03-14T10:20:30"}, d, "Europe/Paris") == (
        fi.values_key({"d": "2024-03-14T09:20:30Z"}, d)
    )
    # A path read only in part is compared by its content alone.
    assert fi.values_key({"n": 1}, {"n": "integer", "t": "string"}) is None


def test_tracking_is_refused_until_it_is_built():
    spec = fi.FileImportSpec("x", "c", "k", "file", keep=fi.TRACK)
    assert any("not available yet" in p for p in fi.problems(spec))
    assert fi.problems(fi.FileImportSpec("x", "c", "k", "file")) == []


def test_problems():
    spec = fi.FileImportSpec(
        "x",
        "c",
        "k",
        "file",
        rules=[FieldRule("file", "string", ("(x)",))],
        extensions=["tif"],
        folders=["a/b"],
        duplicates={fi.SAME_FILE_SAME_VALUES: fi.REPLACE},
    )
    got = fi.problems(spec)
    assert len(got) == 4


def test_round_trip():
    spec = fi.FileImportSpec(
        "Survey",
        "c",
        "k",
        "file",
        rules=[FieldRule("site", "string", ("^site_(\\w+)/",))],
        extensions=[".tif"],
        folders=["site_A"],
    )
    assert fi.FileImportSpec.from_dict(spec.to_dict()) == spec
