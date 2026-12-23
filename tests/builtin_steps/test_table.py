"""`civex/table`: reading CSV, TSV and other delimited text, one separator or
several the file may use."""

from __future__ import annotations

import pandas as pd
import pytest

from civex.domain.exceptions import StepExecutionError
from civex.workflows.builtins.table import (
    detect_delimiter,
    resolve_delimiter,
)
from civex.workflows.workflow_context import WorkflowContext
from builtin_steps._steps import run_step


@pytest.fixture()
def wf_ctx(ctx, make_collection, make_schema, make_record) -> WorkflowContext:
    dataset = make_collection("study")
    make_schema("trigger", fields=[])
    record = make_record("study", "trigger", {})
    return WorkflowContext(record=record, dataset=dataset, _app_ctx=ctx)


def _read(wf_ctx, raw: bytes, name: str = "table.csv", **config) -> pd.DataFrame:
    return _table(wf_ctx, {name: raw}, config)


def _table(wf_ctx, files, config=None) -> pd.DataFrame:
    types, rows = run_step(wf_ctx, "civex/table", config, files=files).table()
    return pd.DataFrame(rows, columns=list(types))


CSV = b"name,age\nAlice,30\nBob,25\n"
TSV = b"name\tage\nAlice\t30\nBob\t25\n"


def test_one_workflow_reads_both_csv_and_tsv(wf_ctx) -> None:
    for raw in (CSV, TSV):
        df = _read(wf_ctx, raw, delimiters=[",", "tab"])
        assert list(df.columns) == ["name", "age"]
        assert df["age"].tolist() == [30, 25]


def test_the_order_listed_does_not_matter_when_the_file_is_clear(wf_ctx) -> None:
    df = _read(wf_ctx, TSV, delimiters=["tab", ","])
    assert list(df.columns) == ["name", "age"]
    df = _read(wf_ctx, CSV, delimiters=["tab", ","])
    assert list(df.columns) == ["name", "age"]


def test_a_third_separator_can_be_allowed_too(wf_ctx) -> None:
    semi = b"name;age\nAlice;30\n"
    assert list(_read(wf_ctx, semi, delimiters=[",", "tab", ";"]).columns) == [
        "name",
        "age",
    ]


def test_commas_inside_quotes_do_not_fool_the_choice(wf_ctx) -> None:
    # A tab-separated file whose text fields are full of commas.
    raw = b'note\tcount\n"a, b, c, d"\t1\n"e, f, g"\t2\n'
    df = _read(wf_ctx, raw, delimiters=[",", "tab"])
    assert list(df.columns) == ["note", "count"]
    assert df["note"].tolist() == ["a, b, c, d", "e, f, g"]


def test_a_file_that_mentions_the_other_separator_in_a_field(wf_ctx) -> None:
    # CSV with one stray tab in a value: the commas are what is steady.
    raw = b"name,note\nAlice,a\tb\nBob,c\n"
    df = _read(wf_ctx, raw, delimiters=["tab", ","])
    assert list(df.columns) == ["name", "note"]


def test_a_single_column_file_uses_the_first_separator_listed(wf_ctx) -> None:
    df = _read(wf_ctx, b"name\nAlice\nBob\n", delimiters=[",", "tab"])
    assert list(df.columns) == ["name"]
    assert df["name"].tolist() == ["Alice", "Bob"]


def test_windows_line_endings_and_a_byte_order_mark(wf_ctx) -> None:
    raw = b"\xef\xbb\xbfname\tage\r\nAlice\t30\r\n"
    df = _read(wf_ctx, raw, delimiters=[",", "tab"])
    assert list(df.columns) == ["name", "age"]  # no BOM stuck to "name"
    assert df["age"].tolist() == [30]


def test_a_byte_order_mark_is_dropped_with_a_single_separator_too(wf_ctx) -> None:
    df = _read(wf_ctx, b"\xef\xbb\xbfname,age\nAlice,30\n")
    assert list(df.columns) == ["name", "age"]


def test_the_single_delimiter_setting_still_works_and_accepts_a_name(wf_ctx) -> None:
    assert list(_read(wf_ctx, CSV).columns) == ["name", "age"]  # the default, a comma
    assert list(_read(wf_ctx, TSV, delimiter="tab").columns) == ["name", "age"]
    assert list(_read(wf_ctx, TSV, delimiter="\t").columns) == ["name", "age"]
    assert list(_read(wf_ctx, TSV, delimiter="\\t").columns) == ["name", "age"]


def test_a_multi_character_delimiter_is_a_literal_string(wf_ctx) -> None:
    df = _read(wf_ctx, b"a||b\n1||2\n", delimiter="||")
    assert list(df.columns) == ["a", "b"]
    assert df["b"].tolist() == [2]


def test_delimiters_overrides_delimiter(wf_ctx) -> None:
    df = _read(wf_ctx, TSV, delimiter=",", delimiters=[",", "tab"])
    assert list(df.columns) == ["name", "age"]


def test_empty_and_undecodable_input_are_reported_plainly(wf_ctx) -> None:
    with pytest.raises(StepExecutionError, match="no data") as e:
        _read(wf_ctx, b"", delimiters=[",", "tab"])
    assert e.value.kind == "validation_error"
    with pytest.raises(StepExecutionError, match="decode") as e:
        _read(wf_ctx, b"\xff\xfe\x00bad", delimiters=[",", "tab"], encoding="ascii")
    assert e.value.kind == "validation_error"


def test_resolving_names_and_characters() -> None:
    assert resolve_delimiter("TAB") == "\t"
    assert resolve_delimiter("Comma") == ","
    assert resolve_delimiter("|") == "|"
    assert resolve_delimiter("\\t") == "\t"
    with pytest.raises(ValueError):
        resolve_delimiter("ab")


def test_detecting_prefers_the_steadiest_then_the_most_then_the_first() -> None:
    assert detect_delimiter("a,b\n1,2\n", [",", "\t"]) == ","
    assert detect_delimiter("a\tb\n1\t2\n", [",", "\t"]) == "\t"
    # Both appear equally on every line: the first listed wins.
    assert detect_delimiter("a,b\tc\n1,2\t3\n", ["\t", ","]) == "\t"
    # Only one is steady across lines.
    assert detect_delimiter("a,b\tc\n1,2,3\n", ["\t", ","]) == ","
    assert detect_delimiter("", [",", "\t"]) == ","


def test_it_reads_an_excel_file_and_a_named_sheet(wf_ctx, tmp_path) -> None:
    import openpyxl

    book = openpyxl.Workbook()
    book.active.title = "first"
    book.active.append(["name", "age"])
    book.active.append(["Alice", 30])
    other = book.create_sheet("second")
    other.append(["name", "age"])
    other.append(["Bob", 25])
    path = tmp_path / "t.xlsx"
    book.save(path)
    raw = path.read_bytes()
    assert _read(wf_ctx, raw, "t.xlsx")["name"].tolist() == ["Alice"]
    assert _read(wf_ctx, raw, "t.xlsx", sheet="second")["name"].tolist() == ["Bob"]


def test_several_files_are_put_one_after_another(wf_ctx) -> None:
    df = _table(wf_ctx, {"b.csv": b"name,age\nCy,9\n", "a.csv": CSV})
    assert df["name"].tolist() == ["Alice", "Bob", "Cy"]


def test_with_no_file_it_says_so(wf_ctx) -> None:
    with pytest.raises(StepExecutionError, match="no file to read a table from"):
        _table(wf_ctx, {})


def test_the_columns_types_go_with_the_table(wf_ctx) -> None:
    raw = b"id,n,x,ok,day\n007,1,1.5,true,2021-02-18\n008,,2,false,2021-02-19\n"
    ran = run_step(wf_ctx, "civex/table", files={"t.csv": raw})
    types, rows = ran.table()
    assert types["n"] == "integer" and types["x"] == "float" and rows[1]["n"] is None
    types, rows = run_step(
        wf_ctx, "civex/table", {"as_text": True}, files={"t.csv": raw}
    ).table()
    assert set(types.values()) == {"string"} and rows[0]["id"] == "007"


def test_two_columns_with_one_heading_are_refused_or_told_apart(wf_ctx) -> None:
    df = _read(wf_ctx, b"a,a\n1,2\n")
    assert df.columns.is_unique


def test_by_default_commas_tabs_and_semicolons_are_told_apart(wf_ctx) -> None:
    for raw in (CSV, TSV, b"name;age\nAlice;30\nBob;25\n"):
        df = _read(wf_ctx, raw)
        assert list(df.columns) == ["name", "age"]
        assert df["age"].tolist() == [30, 25]
