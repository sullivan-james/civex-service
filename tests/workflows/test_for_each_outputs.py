"""`for_each: <step>.<output>` runs a step once per item; `outputs:` declares
what a commands step gives."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from civex.domain.exceptions import StepExecutionError
from civex.workflows.definition import WorkflowDef
from civex.workflows.items import ItemsError, item_env, items_of
from workflows.test_step_cli import world  # noqa: F401

TABLE = (
    'mkdir -p "$CIVEX_OUT/tables"\n'
    "printf 'name,size\\nfoo,1\\nbar,2\\nbaz,3\\n' > \"$CIVEX_OUT/tables/rows.csv\"\n"
)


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
                "run": 'civex output seen="$CIVEX_ITEM_NAME-$CIVEX_ITEM_INDEX/$CIVEX_ITEM_COUNT"',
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
            {"id": "make", "run": TABLE},
            {
                "id": "each",
                "for_each": "make.rows",
                "run": '[ "$CIVEX_ITEM_NAME" != bar ] || exit 3\ncivex output n=$CIVEX_ITEM_NAME',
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
                {"id": "make", "run": TABLE},
                {"id": "each", "for_each": "make.rows", "run": "exit 1"},
            ]
        )


def test_a_declared_output_that_is_missing_fails_naming_it(world) -> None:  # noqa: F811
    go, _, _ = world
    with pytest.raises(StepExecutionError, match="declares output 'total'"):
        go([{"id": "a", "run": "civex output other=1", "outputs": ["total"]}])
    out, _ = go([{"id": "a", "run": "civex output total=1", "outputs": ["total"]}])
    assert out[0]["outputs"]["total"] == "1"


def test_items_run_side_by_side_and_gather_in_item_order(world) -> None:  # noqa: F811
    import time

    go, _, ctx = world
    ctx.config.workflows.item_parallel = 4
    started = time.monotonic()
    out, _ = go(
        [
            {"id": "make", "run": TABLE},
            {
                "id": "each",
                "for_each": "make.rows",
                "run": 'sleep 1.5\ncivex output n="$CIVEX_ITEM_NAME"',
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
            {"id": "make", "run": TABLE},
            {
                "id": "each",
                "for_each": "make.rows",
                "run": 'civex output n="$CIVEX_ITEM_NAME"',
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
                "run": 'mkdir -p "$CIVEX_OUT/sets/parts"\n'
                'echo one > "$CIVEX_OUT/sets/parts/a.txt"\n'
                'echo two > "$CIVEX_OUT/sets/parts/b.txt"\n',
            },
            {
                "id": "each",
                "for_each": "make.parts",
                "run": 'civex output got="$CIVEX_ITEM_NAME:$(cat "$CIVEX_ITEM_PATH")"',
            },
        ]
    )
    assert out[1]["outputs"]["got"] == ["a.txt:one", "b.txt:two"]
