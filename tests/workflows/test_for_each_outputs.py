"""`for_each: <step>.<output>` runs a step once per item; `outputs:` declares
what a commands step gives."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from civex.domain.exceptions import StepExecutionError
from civex.workflows.definition import WorkflowDef
from civex.workflows.items import ItemsError, item_env, items_of
from workflows.test_step_cli import world  # noqa: F401

TABLE = "printf 'name,size\\nfoo,1\\nbar,2\\nbaz,3\\n' > \"$CIVEX_OUT/rows.csv\"\n"


def _wf(steps):
    return WorkflowDef.model_validate({"name": "w", "steps": steps})


def test_items_of_tables_lists_and_text() -> None:
    assert items_of(["a", "b"], "x.y") == ["a", "b"]
    assert items_of("a\n\nb\n", "x.y") == ["a", "b"]
    assert items_of('["a", 2]', "x.y") == ["a", 2]
    rows = items_of(
        {
            "encoding": "inline",
            "columns": ["n"],
            "dtypes": {"n": "string"},
            "data": {"n": ["1", "2"]},
        },
        "x.y",
    )
    assert rows == [{"n": "1"}, {"n": "2"}]
    with pytest.raises(ItemsError):
        items_of(5, "x.y")
    with pytest.raises(ItemsError, match="at most"):
        items_of(list(range(10_000)), "x.y")


def test_item_env_names_columns_and_value() -> None:
    env = item_env({"name": "foo", "bad-col": "x"}, 1, 3)
    assert env["CIVEX_ITEM_NAME"] == "foo"
    assert "CIVEX_ITEM_BAD-COL" not in env
    assert (env["CIVEX_ITEM_INDEX"], env["CIVEX_ITEM_COUNT"]) == ("1", "3")
    assert item_env("a b", 0, 1)["CIVEX_ITEM_VALUE"] == "a b"


def test_for_each_needs_a_commands_step_and_a_reference() -> None:
    with pytest.raises(ValidationError):
        _wf([{"id": "a", "plugin": "civex.load_file", "for_each": "x.y"}])
    with pytest.raises(ValidationError, match="for_each"):
        _wf([{"id": "a", "run": "true", "for_each": "nothing"}])
    wf = _wf([{"id": "a", "run": "true", "for_each": "x.y", "outputs": ["z"]}])
    assert wf.steps[0].for_each == "x.y"
    assert wf.steps[0].run.outputs == ["z"]
    with pytest.raises(ValidationError, match="keeps for itself"):
        _wf([{"id": "a", "run": "true", "outputs": ["log"]}])


def test_a_step_runs_once_per_row_and_gathers_what_they_give(world) -> None:  # noqa: F811
    go, _, _ = world
    out, _ = go(
        [
            {"id": "make", "run": TABLE, "outputs": ["rows"]},
            {
                "id": "each",
                "for_each": "make.rows",
                "run": 'printf %s "$CIVEX_ITEM_NAME-$CIVEX_ITEM_INDEX/$CIVEX_ITEM_COUNT" > "$CIVEX_OUT/seen"',
                "outputs": ["seen"],
            },
        ]
    )
    each = out[1]["outputs"]
    assert each["seen"] == ["foo-0/3", "bar-1/3", "baz-2/3"]
    assert each["items"] == 3 and each["items_failed"] == 0


def test_an_item_that_fails_is_a_warning_the_rest_go_on(world) -> None:  # noqa: F811
    go, _, _ = world
    out, _ = go(
        [
            {"id": "make", "run": TABLE, "outputs": ["rows"]},
            {
                "id": "each",
                "for_each": "make.rows",
                "run": '[ "$CIVEX_ITEM_NAME" != bar ] || exit 3\nprintf %s "$CIVEX_ITEM_NAME" > "$CIVEX_OUT/n"',
                "outputs": ["n"],
            },
        ]
    )
    each = out[1]["outputs"]
    assert each["items_failed"] == 1
    assert each["n"] == ["foo", None, "baz"]
    assert "item 2 of 3" in each["warnings"][0]["message"]


def test_every_item_failing_fails_the_step(world) -> None:  # noqa: F811
    go, _, _ = world
    with pytest.raises(StepExecutionError):
        go(
            [
                {"id": "make", "run": TABLE, "outputs": ["rows"]},
                {"id": "each", "for_each": "make.rows", "run": "exit 1"},
            ]
        )


def test_a_declared_output_that_is_missing_fails_naming_it(world) -> None:  # noqa: F811
    go, _, _ = world
    with pytest.raises(StepExecutionError, match="declares output 'total'"):
        go([{"id": "a", "run": 'printf 1 > "$CIVEX_OUT/other"', "outputs": ["total"]}])
    out, _ = go(
        [{"id": "a", "run": 'printf 1 > "$CIVEX_OUT/total"', "outputs": ["total"]}]
    )
    assert out[0]["outputs"]["total"] == "1"


def test_items_run_side_by_side_and_gather_in_item_order(world) -> None:  # noqa: F811
    import time

    go, _, ctx = world
    ctx.config.workflows.item_parallel = 4
    started = time.monotonic()
    out, _ = go(
        [
            {"id": "make", "run": TABLE, "outputs": ["rows"]},
            {
                "id": "each",
                "for_each": "make.rows",
                "run": 'sleep 1.5\nprintf %s "$CIVEX_ITEM_NAME" > "$CIVEX_OUT/n"',
                "outputs": ["n"],
            },
        ]
    )
    # three items of 1.5 s each: one after another would take 4.5 s or more
    assert time.monotonic() - started < 4.0
    assert out[1]["outputs"]["n"] == ["foo", "bar", "baz"]


def test_one_at_a_time_when_asked(world) -> None:  # noqa: F811
    go, _, ctx = world
    ctx.config.workflows.item_parallel = 1
    out, _ = go(
        [
            {"id": "make", "run": TABLE, "outputs": ["rows"]},
            {
                "id": "each",
                "for_each": "make.rows",
                "run": 'printf %s "$CIVEX_ITEM_NAME" > "$CIVEX_OUT/n"',
                "outputs": ["n"],
            },
        ]
    )
    assert out[1]["outputs"]["n"] == ["foo", "bar", "baz"]


def test_a_failing_command_names_its_line(world) -> None:  # noqa: F811
    go, _, _ = world
    with pytest.raises(StepExecutionError, match=r"at line 3 of the commands"):
        go([{"id": "a", "run": "echo one\necho two\nfalse\necho four"}])
    # the marker is not left in a log that passed
    out, _ = go([{"id": "a", "run": "echo hi\nfalse || true"}])
    assert "civex:line" not in "".join(out[0]["outputs"]["log"])


def test_a_set_of_files_is_looped_over_with_each_files_path(world) -> None:  # noqa: F811
    go, _, ctx = world
    out, _ = go(
        [
            {
                "id": "make",
                "outputs": ["parts"],
                "run": 'mkdir -p "$CIVEX_OUT/parts"\n'
                'echo one > "$CIVEX_OUT/parts/a.txt"\n'
                'echo two > "$CIVEX_OUT/parts/b.txt"\n',
            },
            {
                "id": "each",
                "for_each": "make.parts",
                "run": 'printf %s "$CIVEX_ITEM_NAME:$(cat "$CIVEX_ITEM_PATH")" > "$CIVEX_OUT/got"',
                "outputs": ["got"],
            },
        ]
    )
    assert out[1]["outputs"]["got"] == ["a.txt:one", "b.txt:two"]


def test_a_step_gets_files_for_each_kind_of_input(world) -> None:  # noqa: F811
    go, _, _ = world
    out, _ = go(
        [
            {
                "id": "make",
                "outputs": ["rows", "n", "parts"],
                "run": TABLE
                + 'printf 42 > "$CIVEX_OUT/n"\n'
                + 'mkdir -p "$CIVEX_OUT/parts"\necho x > "$CIVEX_OUT/parts/a.txt"\n',
            },
            {
                "id": "use",
                "inputs": {"rows": "make.rows", "n": "make.n", "parts": "make.parts"},
                "outputs": ["seen"],
                "run": 'printf "%s|%s|%s|%s|%s" "$(head -1 "$CIVEX_IN/rows.csv")" '
                '"$(cat "$CIVEX_IN/n")" "$CIVEX_IN_N" "$(ls "$CIVEX_IN/parts")" '
                '"${CIVEX_IN_ROWS##*/}" > "$CIVEX_OUT/seen"',
            },
        ]
    )
    assert out[1]["outputs"]["seen"] == "name,size|42|42|a.txt|rows.csv"


def test_scratch_in_the_out_folder_is_named_not_given(world) -> None:  # noqa: F811
    go, _, _ = world
    out, _ = go([{"id": "a", "run": 'echo hi > "$CIVEX_OUT/scratch"', "outputs": []}])
    assert [u["name"] for u in out[0]["outputs"]["undeclared"]] == ["scratch"]
    assert out[0]["outputs"]["undeclared"][0]["kind"] == "value"


def test_a_result_is_named_with_its_kind_a_preview_and_a_size(world) -> None:  # noqa: F811
    go, _, _ = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": 'printf "n\\n1\\n2\\n" > "$CIVEX_OUT/calls.csv"\n'
                'mkdir "$CIVEX_OUT/parts"; echo x > "$CIVEX_OUT/parts/a"\n'
                'printf 42 > "$CIVEX_OUT/total"\n',
            }
        ]
    )
    found = {u["name"]: u for u in out[0]["outputs"]["undeclared"]}
    assert found["calls"]["kind"] == "table" and found["calls"]["preview"] == "2 rows"
    assert found["calls"]["columns"] == ["n"]
    assert found["parts"]["kind"] == "files" and found["parts"]["preview"] == "1 file"
    assert found["total"]["kind"] == "value" and found["total"]["preview"] == "42"
    assert all(u["adoptable"] for u in found.values())


def test_what_a_step_does_to_records_is_listed_with_old_and_new(world) -> None:  # noqa: F811
    go, recs, ctx = world
    out, _ = go(
        [
            {
                "id": "a",
                "run": 'printf \'{"%s": {"title": "new", "note": "n"}}\' "$CIVEX_RECORD_ID" > "$CIVEX_OUT/set.json"',
            }
        ]
    )
    up = out[0]["outputs"]["updates"]
    assert up["records"] == 1 and up["fields"] == ["title", "note"]
    first = up["preview"][0]
    assert (first["field"], first["old"], first["new"]) == ("title", "t0", "new")
    (group,) = up["kinds"]
    assert group["kind"] == recs[0].schema_name and group["updated"] == 1
    assert group["fields"] == ["title", "note"]
    (row,) = group["rows"]
    assert row["op"] == "update" and row["values"]["title"] == {"old": "t0", "new": "new"}


def test_a_csv_a_step_gives_is_read_with_the_types_a_file_table_gets(tmp_path) -> None:
    from civex.workflows.step_contract import _read_csv

    path = tmp_path / "t.csv"
    path.write_text("n,x,name\n1,1.5,a\n2,2.5,b\n")
    wire = _read_csv(path, None)
    assert wire["dtypes"]["n"].startswith("int") and wire["data"]["n"] == [1, 2]
    assert wire["dtypes"]["x"].startswith("float") and wire["data"]["x"] == [1.5, 2.5]
    assert wire["data"]["name"] == ["a", "b"]
