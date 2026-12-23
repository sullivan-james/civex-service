"""`civex/save` given a table: rows matched to the records already there.

Saving the same table twice once made every record twice, and an update once
replaced a whole record with the row (58 fields became 9). With a key a row
changes only what it brings to the record holding its key; a second run changes
nothing; and rows it can't place are left out and named, never guessed at.
"""

from __future__ import annotations

import pytest

from builtin_steps._steps import SAVE, about, reasons, run_step
from civex.domain.exceptions import StepExecutionError, ValidationError
from civex.workflows import executor
from civex.workflows.definition import WorkflowDef


@pytest.fixture()
def place(ctx, make_collection, make_schema, make_record):
    make_collection("study")
    make_schema("recording", fields=[])
    parent = make_record("study", "recording", {})
    make_schema(
        "selection",
        parent="recording",
        fields=[
            ("number", "integer"),
            ("channel", "integer"),
            ("label", "string"),
            ("note", "string"),
            ("duration", "float"),
            ("contour", "file"),
        ],
    )
    return about(ctx, parent)


def _save(wf_ctx, rows, **config):
    typed = config.pop("types", None)
    return run_step(
        wf_ctx, SAVE, {"schema": "selection", **config}, rows=rows, types=typed
    ).outputs


def _selections(wf_ctx) -> list:
    found = wf_ctx._app_ctx.record_svc.find(
        "study",
        schema_name="selection",
        parent_record_id=str(wf_ctx.record.id),
        limit=500,
    )
    return sorted(found, key=lambda r: r.data.get("number") or 0)


def _history(wf_ctx) -> int:
    return len(wf_ctx._app_ctx.audit_svc.list_audit(limit=10_000))


def _counts(out) -> tuple[int, int, int, int]:
    return out["created"], out["updated"], out["unchanged"], out["skipped"]


TABLE = [
    {"number": 1, "channel": 1, "note": "a"},
    {"number": 2, "channel": 1, "note": "b"},
    {"number": 3, "channel": 2, "note": "c"},
]


def test_saving_the_same_table_again_changes_nothing(place) -> None:
    assert _counts(_save(place, TABLE, match_on=["number"])) == (3, 0, 0, 0)
    entries = _history(place)
    place.affected_records.clear()

    again = _save(place, TABLE, match_on=["number"])

    assert _counts(again) == (0, 0, 3, 0) and again["not_saved"] == []
    assert [r["action"] for r in again["records_saved"]] == ["unchanged"] * 3
    assert _history(place) == entries  # no history, so nothing triggered either
    assert place.affected_records == []


def test_an_update_keeps_what_the_table_does_not_bring(place) -> None:
    """Columns it lacks, and blank cells: neither clears a field."""
    svc = place._app_ctx.record_svc
    file = {"sha256": "a" * 64, "filename": "contour.csv", "size": 10}
    whole = {
        "number": 1,
        "channel": 1,
        "label": "orca",
        "duration": 0.341,
        "contour": file,
    }
    rid = str(
        svc.add("study", "selection", whole, parent_record_id=str(place.record.id)).id
    )

    out = _save(
        place, [{"number": 1, "channel": 2, "label": None}], match_on=["number"]
    )

    assert _counts(out) == (0, 1, 0, 0)
    after = svc.get(rid).data
    assert (after["channel"], after["label"], after["duration"]) == (2, "orca", 0.341)
    assert after["contour"]["sha256"] == "a" * 64
    assert not any(v is None for v in after.values())
    assert [a["action"] for a in place.affected_records] == ["updated"]


def test_a_new_record_holds_only_the_values_given(place) -> None:
    _save(place, [{"number": 5, "channel": 3, "label": ""}], match_on=["number"])
    (one,) = _selections(place)
    assert one.data["channel"] == 3 and "label" not in one.data


def test_without_match_on_the_kinds_unique_key_is_used(ctx, place) -> None:
    ctx.schema_svc.set_unique_keys("selection", [["number", "channel"]])
    _save(place, TABLE)
    out = _save(place, [{"number": 1, "channel": 1, "note": "changed"}])
    assert _counts(out) == (0, 1, 0, 0) and len(_selections(place)) == 3


def test_with_no_key_at_all_every_row_is_new(place) -> None:
    _save(place, TABLE)
    assert _counts(_save(place, TABLE)) == (3, 0, 0, 0)
    assert len(_selections(place)) == 6


NOT_ONE = (
    "no selection record in '%s' has the id in its 'id' column; if that column "
    "isn't Civex's own, choose what to match records by"
)


def test_an_id_column_names_the_record(place) -> None:
    _save(place, TABLE)
    one, two, _ = _selections(place)
    rows = [
        {"id": str(one.id), "note": "x"},
        {"id": "", "number": 9},
        {"id": "00000000-0000-0000-0000-000000000000", "note": "gone"},
        {"id": "not an id", "note": "?"},
    ]
    out = _save(place, rows)

    assert _counts(out) == (1, 1, 0, 2)
    assert reasons(out) == {NOT_ONE % "study": 2}
    after = {r.data["number"]: r.data.get("note") for r in _selections(place)}
    assert after == {1: "x", 2: "b", 3: "c", 9: None}


def test_an_id_only_names_a_record_of_the_collection_saved_in(
    ctx, make_collection, make_schema, make_record
) -> None:
    make_schema("dive", fields=[("note", "string")])
    a, b = (make_collection(n) and make_record(n, "dive", {}) for n in "ab")
    rows = [{"id": str(r.id), "note": "x"} for r in (a, b)]

    def notes() -> list:
        return [ctx.record_svc.get(str(r.id)).data.get("note") for r in (a, b)]

    settings = {"schema": "dive", "collection": "a"}
    out = run_step(about(ctx), SAVE, settings, rows=rows).outputs
    assert _counts(out) == (0, 1, 0, 1) and notes() == ["x", None]
    assert list(reasons(out)) == [NOT_ONE.replace("selection", "dive") % "a"]
    assert "in 'a' has the id" in out["warnings"][0]["message"]
    # With none chosen, that is the one the run was made from, even when the run
    # is about records of others too.
    both = about(ctx, records=[a, b])
    for r in rows:
        r["note"] = "z"
    out = run_step(both, SAVE, {"schema": "dive"}, rows=rows).outputs
    assert _counts(out) == (0, 1, 0, 1) and notes() == ["z", None]
    # With no table there is no id to go by: the run's own records are saved.
    out = run_step(both, SAVE, {"fields": {"note": "y"}}).outputs
    assert _counts(out) == (0, 2, 0, 0) and notes() == ["y", "y"]


def test_match_on_wins_over_a_tables_own_id_column(place) -> None:
    _save(place, TABLE)
    foreign = [{"id": "17", "number": 1, "note": "new"}]
    out = _save(place, foreign)  # nothing is guessed: left out, and said
    assert _counts(out) == (0, 0, 0, 1) and list(reasons(out)) == [NOT_ONE % "study"]
    out = _save(place, foreign, match_on=["number"])
    assert _counts(out) == (0, 1, 0, 0) and _selections(place)[0].data["note"] == "new"


def test_a_key_of_several_fields_needs_all_of_them_to_agree(place) -> None:
    both = ["number", "channel"]
    _save(place, TABLE, match_on=both)
    rows = [{"number": 1, "channel": 1, "note": "x"}, {"number": 1, "channel": 2}]
    assert _counts(_save(place, rows, match_on=both)) == (1, 1, 0, 0)


def test_a_number_matches_however_a_table_writes_it(place) -> None:
    """A column with a blank reaches a step as 12.0: it is the 12 of a number
    field and the "12" of a text one."""
    _save(place, [{"number": 12, "label": "12"}], match_on=["number"])
    out = _save(
        place,
        [{"number": 12.0, "note": "x"}, {"number": None, "note": "y"}],
        match_on=["number"],
        types={"number": "float"},
    )
    assert out["updated"] == 1 and reasons(out) == {"no number to match it by": 1}

    out = _save(
        place,
        [{"label": 12.0, "note": "z"}, {"label": 7.0, "note": "new"}],
        match_on=["label"],
        types={"label": "float"},
    )
    assert _counts(out) == (1, 1, 0, 0)
    assert sorted(r.data["label"] for r in _selections(place)) == ["12", "7"]


def test_text_that_looks_like_a_number_is_kept_as_it_is_written(place) -> None:
    _save(place, [{"number": 1, "label": "007.0"}], match_on=["number"])
    assert _selections(place)[0].data["label"] == "007.0"


def test_blank_and_repeated_keys_are_left_out_and_named(place) -> None:
    rows = [
        {"number": 1, "note": "first"},
        {"number": None, "note": "no key"},
        {"number": "1.0", "note": "again"},
    ]
    out = _save(place, rows, match_on=["number"])

    assert _counts(out) == (1, 0, 0, 2)
    assert out["not_saved"] == [
        {"reason": "no number to match it by", "count": 1, "examples": ["row 2"]},
        {
            "reason": "an earlier row has the same number",
            "count": 1,
            "examples": ["row 3"],
        },
    ]
    (only,) = _selections(place)
    assert only.data["note"] == "first"  # the repeat didn't overwrite it
    (warning,) = out["warnings"]
    assert warning["message"].startswith("2 rows not saved:\n")


def test_several_records_with_the_key_are_not_guessed_between(ctx, place) -> None:
    for _ in range(2):
        ctx.record_svc.add(
            "study", "selection", {"number": 5}, parent_record_id=str(place.record.id)
        )
    out = _save(place, [{"number": 5, "note": "?"}], match_on=["number"])
    assert reasons(out) == {"several records already have its number": 1}
    assert all("note" not in r.data for r in _selections(place))


def test_columns_go_in_the_fields_named_for_them(place) -> None:
    config = {
        "match_on": ["number"],
        "columns": {"Selection": "number", "Ch": "channel"},
    }
    _save(place, [{"Selection": 1, "Ch": 1}, {"Selection": 2, "Ch": 3}], **config)
    out = _save(place, [{"Selection": 2, "Ch": 4}], **config)
    assert _counts(out) == (0, 1, 0, 0)
    assert [r.data["channel"] for r in _selections(place)] == [1, 4]


def test_a_named_column_that_is_missing_is_an_error_unless_optional(place) -> None:
    config = {"match_on": ["number"], "columns": {"No": "number", "Remark": "note"}}
    with pytest.raises(StepExecutionError, match="no column 'Remark'"):
        _save(place, [{"No": 1}], **config)
    out = _save(place, [{"No": 1}], optional_columns=["Remark"], **config)
    assert out["created"] == 1


def test_a_column_no_field_takes_is_said(place) -> None:
    out = _save(place, [{"number": 1, "colour": "red"}], match_on=["number"])
    (warning,) = out["warnings"]
    assert out["created"] == 1 and "'colour'" in warning["message"]


def test_matching_stays_inside_the_record(ctx, place, make_record) -> None:
    _save(place, TABLE, match_on=["number"])
    other = make_record("study", "recording", {})
    out = _save(place, TABLE, match_on=["number"], inside=str(other.id))
    assert out["created"] == 3  # the same numbers in another recording


def test_a_run_about_several_records_says_which_each_row_goes_in(
    ctx, place, make_record
) -> None:
    other = make_record("study", "recording", {})
    many = about(ctx, records=[place.record, other])
    rows = [
        {"parent_record_id": str(place.record.id), "number": 1},
        {"parent_record_id": str(other.id), "number": 1},
    ]
    assert _counts(_save(many, rows, match_on=["number"])) == (2, 0, 0, 0)
    assert _counts(_save(many, rows, match_on=["number"])) == (0, 0, 2, 0)

    # Without the column a new record has no place, and two have number 1.
    out = _save(many, [{"number": 1}, {"number": 2}], match_on=["number"])
    assert _counts(out) == (0, 0, 0, 2)
    assert any("parent_record_id" in reason for reason in reasons(out))


@pytest.mark.parametrize("field, why", [("nope", "no such field"), ("contour", "file")])
def test_a_field_rows_cant_be_matched_by_stops_the_step(place, field, why) -> None:
    with pytest.raises(StepExecutionError, match=why):
        _save(place, TABLE, match_on=[field])


def test_skip_leaves_records_alone_and_add_new_never_matches(place) -> None:
    _save(place, TABLE, match_on=["number"])
    rows = [{"number": 1, "channel": 99}, {"number": 9, "channel": 5}]
    out = _save(place, rows, match_on=["number"], if_exists="skip")
    assert _counts(out) == (1, 0, 0, 1)
    assert reasons(out) == {"a record with its number already exists, left as it is": 1}
    assert _selections(place)[0].data["channel"] == 1

    out = _save(place, TABLE, match_on=["number"], if_exists="add_new")
    assert _counts(out) == (3, 0, 0, 0)


def test_cells_become_what_their_fields_hold(place) -> None:
    rows = [{"number": "1", "channel": "2.0", "label": "x"}, {"number": "2"}]
    assert _counts(_save(place, rows, match_on=["number"])) == (2, 0, 0, 0)
    one, two = _selections(place)
    assert one.data["channel"] == 2 and "channel" not in two.data


def test_a_cell_its_field_cant_hold_leaves_the_row_out_and_warns(place) -> None:
    out = _save(
        place,
        [{"number": f"x{n}", "channel": 1} for n in range(5)],
        match_on=["number"],
    )
    assert _counts(out) == (0, 0, 0, 5)
    (warning,) = out["warnings"]
    assert warning["level"] == "warn" and warning["message"] == (
        "5 rows not saved: number: … is not a whole number:"
        + "".join(f"\n  row {n + 1} ('x{n}')" for n in range(5))
    )


def test_a_row_a_unique_key_refuses_is_left_out(ctx, place) -> None:
    ctx.schema_svc.set_unique_keys("selection", [["label"]])
    _save(place, [{"number": 1, "label": "x"}, {"number": 2, "label": "y"}])
    rows = [
        {"number": 2, "label": "x"},
        {"number": 3, "label": "y"},
        {"number": 4, "label": "z"},
    ]
    out = _save(place, rows, match_on=["number"])
    assert _counts(out) == (1, 0, 0, 2)
    assert all("must be unique" in r for r in reasons(out))
    assert {r.data["number"]: r.data["label"] for r in _selections(place)} == {
        1: "x",
        2: "y",
        4: "z",
    }


def test_a_row_without_a_required_value_is_left_out(ctx, place) -> None:
    ctx.schema_svc.add_field("selection", "why", "string", required=True)
    out = _save(place, [{"number": 1, "why": "ok"}, {"number": 2}], match_on=["number"])
    assert _counts(out) == (1, 0, 0, 1)


def test_a_line_that_stops_short_has_blank_cells(ctx, place) -> None:
    """A step's own csv may leave the last cells of a line out."""
    wf = WorkflowDef.model_validate(
        {
            "format": 2,
            "name": "w",
            "steps": [
                {
                    "id": "make",
                    "run": "printf 'number,channel\\n1,2\\n3\\n' > out/t.csv",
                    "gives": {"t": {"kind": "table"}},
                },
                {
                    "id": "keep",
                    "uses": SAVE,
                    "gets": {"rows": "t"},
                    "config": {"schema": "selection", "match_on": ["number"]},
                },
            ],
        }
    )
    row = executor.run(wf, place)[-1]
    assert _counts(row["outputs"]) == (2, 0, 0, 0)
    assert [r.data.get("channel") for r in _selections(place)] == [2, None]


def test_more_rows_than_are_looked_up_at_once(place) -> None:
    rows = [{"number": n, "channel": n % 7} for n in range(450)]
    assert _counts(_save(place, rows, match_on=["number"])) == (450, 0, 0, 0)
    out = _save(place, rows, match_on=["number"])
    assert _counts(out) == (0, 0, 450, 0) and len(out["records_saved"]) == 200


# -- match values -------------------------------------------------------------------


@pytest.fixture()
def grades(ctx, place):
    ctx.schema_svc.add_field(
        "selection", "grade", "string", restrictions={"choices": ["Y", "M", "N"]}
    )

    def go(texts, other=None):
        spec = {"values": {"yes": "Y", "y": "Y", "maybe": "M", "n": "N"}}
        out = _save(
            place,
            [{"n": n, "Annotation": t} for n, t in enumerate(texts, start=1)],
            match_on=["number"],
            columns={"n": "number", "Annotation": "grade"},
            value_maps={"Annotation": {**spec, **({"other": other} if other else {})}},
        )
        return out, {r.data["number"]: r.data.get("grade") for r in _selections(place)}

    return go


def test_values_are_matched_ignoring_case_and_spaces(grades) -> None:
    _, held = grades(["yes", " Y ", "maybe", "N"])
    assert held == {1: "Y", 2: "Y", 3: "M", 4: "N"}


def test_a_value_that_matches_none_follows_other(grades) -> None:
    with pytest.raises(ValidationError, match="banana"):  # choices: fail by default
        grades(["yes", "banana"])
    out, held = grades(["yes", "banana"], "skip_row")
    assert out["skipped"] == 1 and held == {1: "Y"}
    _, held = grades(["yes", "banana"], "empty")
    assert held == {1: "Y", 2: None}


# -- without a table ------------------------------------------------------------------


def test_fields_and_a_value_are_set_on_every_record_of_the_run(
    ctx, make_collection, make_schema, make_record
) -> None:
    make_collection("study")
    make_schema("subject", fields=[("a", "string"), ("b", "string"), ("n", "integer")])
    made = [make_record("study", "subject", {"a": "1", "b": "orig"}) for _ in range(2)]
    out = run_step(
        about(ctx, records=made),
        SAVE,
        {"fields": {"a": "2", "b": None}, "value_field": "n"},
        value="7",
    ).outputs
    assert _counts(out) == (0, 2, 0, 0)
    for r in made:
        after = ctx.record_svc.get(str(r.id)).data
        # An empty value never clears a field.
        assert (after["a"], after["b"], after["n"]) == ("2", "orig", 7)


def test_nothing_to_save_and_a_value_with_no_field_are_errors(place) -> None:
    with pytest.raises(StepExecutionError, match="nothing to save"):
        run_step(place, SAVE)
    with pytest.raises(StepExecutionError, match="value_field"):
        run_step(place, SAVE, value="7")
