"""`civex.table` splits on one or several separators, quote-aware."""

from __future__ import annotations

import pytest

from civex.workflows.builtins import table as t


class _Cfg:
    def __init__(self, delimiters=None, delimiter="auto", merge=None):
        self.delimiters, self.delimiter, self.merge_delimiters = (
            delimiters,
            delimiter,
            merge,
        )


def _read(tmp_path, text, **kw):
    import pandas as pd

    path = tmp_path / "t.txt"
    path.write_text(text, encoding="utf-8")
    delims, merge = t.resolve_delimiters(_Cfg(**kw), text)
    with t.unified_source(path, "utf-8", delims, merge) as (source, sep):
        return pd.read_csv(source, sep=sep, dtype=str, keep_default_na=False)


def test_one_separator_is_the_one_element_case(tmp_path):
    df = _read(tmp_path, "a,b\n1,2\n")
    assert list(df.columns) == ["a", "b"] and df.iloc[0].tolist() == ["1", "2"]
    df = _read(tmp_path, "a\tb\n1\t2\n", delimiter="tab")
    assert df.iloc[0].tolist() == ["1", "2"]


def test_several_separators_all_split(tmp_path):
    df = _read(tmp_path, "a,b;c\n1;2,3\n", delimiters=[",", ";"])
    assert list(df.columns) == ["a", "b", "c"]
    assert df.iloc[0].tolist() == ["1", "2", "3"]


def test_a_separator_inside_quotes_does_not_split(tmp_path):
    df = _read(tmp_path, 'a;b,c\n"x,1;y";2,3\n', delimiters=[",", ";"])
    assert df.iloc[0].tolist() == ["x,1;y", "2", "3"]


def test_runs_of_spaces_count_as_one_by_default(tmp_path):
    df = _read(tmp_path, "  a   b  c\n 1  2   3  \n", delimiters=["space"])
    assert list(df.columns) == ["a", "b", "c"]
    assert df.iloc[0].tolist() == ["1", "2", "3"]


def test_repeats_count_separately_when_asked(tmp_path):
    df = _read(tmp_path, "a,,c\n1,,3\n", delimiters=[","], merge=False)
    assert list(df.columns) == ["a", "Unnamed: 1", "c"]
    merged = _read(tmp_path, "a,,c\n1,,3\n", delimiters=[","], merge=True)
    assert list(merged.columns) == ["a", "c"]


def test_a_multi_character_separator(tmp_path):
    df = _read(tmp_path, "a||b\n1||2\n", delimiter="||")
    assert df.iloc[0].tolist() == ["1", "2"]


def test_auto_picks_the_separator_the_lines_use(tmp_path):
    df = _read(tmp_path, "a|b\n1|2\n3|4\n")
    assert list(df.columns) == ["a", "b"]


def test_an_empty_separator_is_refused():
    with pytest.raises(ValueError):
        t.Step.Config(delimiters=[""])


def test_a_workflow_folder_takes_source_and_build_files_but_not_binaries():
    from civex.domain.library import SCRIPT, name_problem

    for name in (
        "main.c",
        "util.h",
        "App.java",
        "go.mod.lock",
        "Makefile",
        "CMakeLists.txt",
        "src/lib.rs",
    ):
        assert name_problem(SCRIPT, f"steps/w/{name}") is None, name
    for name in ("a.exe", "a.so", "a.png", "a.o"):
        assert name_problem(SCRIPT, f"steps/w/{name}") is not None, name
