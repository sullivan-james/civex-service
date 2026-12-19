"""`civex.save_records@1` (rows) matches rows to the records already there.

Running the same table twice once made every record twice: the step only ever
inserted. With a key (Match rows by, else the kind's unique key) a row updates
the record holding its key's values, a second run changes nothing, and rows it
can't place (no key value, a key repeated in the table) are skipped and named.
"""

from __future__ import annotations

import pandas as pd
import pytest

from civex.workflows.workflow_context import WorkflowContext
from builtin_steps._steps import get_plugin


@pytest.fixture()
def place(ctx, make_collection, make_schema, make_record):
    dataset = make_collection("study")
    make_schema("recording", fields=[])
    parent = make_record("study", "recording", {})
    ctx.schema_svc.create("selection", parent="recording")
    for name, dtype in (
        ("number", "integer"),
        ("channel", "integer"),
        ("label", "string"),
        ("note", "string"),
    ):
        ctx.schema_svc.add_field("selection", name, dtype)
    ctx.commit()
    return WorkflowContext(record=parent, dataset=dataset, _app_ctx=ctx), parent


def _run(wf_ctx, rows, plugin="civex.save_records@1", **config):
    registration = get_plugin(plugin)
    model = registration.config_model(schema="selection", **config)
    return registration.invoke({"rows": pd.DataFrame(rows)}, model, wf_ctx, 60.0)


def _selections(ctx, parent):
    return ctx.record_svc.find(
        "study", schema_name="selection", parent_record_id=str(parent.id)
    )


def _history(ctx) -> int:
    return len(ctx.audit_svc.list_audit(limit=10_000))


TABLE = [
    {"number": 1, "channel": 1, "note": "a"},
    {"number": 2, "channel": 1, "note": "b"},
    {"number": 3, "channel": 2, "note": "c"},
]


def test_running_the_same_table_again_changes_nothing(ctx, place):
    wf_ctx, parent = place
    first = _run(wf_ctx, TABLE, match_on=["number"])
    ctx.commit()
    assert first.outputs["created"] == 3
    entries = _history(ctx)
    wf_ctx.affected_records.clear()

    again = _run(wf_ctx, TABLE, match_on=["number"])
    ctx.commit()

    assert {k: v for k, v in again.outputs.items() if k != "records_saved"} == {
        "saved": 0,
        "created": 0,
        "updated": 0,
        "unchanged": 3,
        "skipped": 0,
        "skipped_rows": [],
        "not_saved": [],
    }
    assert [r["action"] for r in again.outputs["records_saved"]] == ["unchanged"] * 3
    assert len(_selections(ctx, parent)) == 3
    assert _history(ctx) == entries  # no history, so nothing triggered either
    assert wf_ctx.affected_records == []


def test_a_changed_row_updates_only_its_columns(ctx, place):
    wf_ctx, parent = place
    _run(wf_ctx, TABLE, match_on=["number"])
    (two,) = [r for r in _selections(ctx, parent) if r.data["number"] == 2]
    ctx.record_svc.patch(str(two.id), {"label": "kept"})

    result = _run(wf_ctx, [{"number": 2, "channel": 7}], match_on=["number"])

    assert result.outputs["updated"] == 1 and result.outputs["created"] == 0
    after = ctx.record_svc.get(str(two.id)).data
    assert after["channel"] == 7 and after["note"] == "b" and after["label"] == "kept"


def test_without_a_key_the_kinds_unique_key_is_used(ctx, place):
    wf_ctx, parent = place
    ctx.schema_svc.set_unique_keys("selection", [["number", "channel"]])
    ctx.commit()
    _run(wf_ctx, TABLE)

    result = _run(wf_ctx, [{"number": 1, "channel": 1, "note": "changed"}])

    assert result.outputs["updated"] == 1 and result.outputs["created"] == 0
    assert len(_selections(ctx, parent)) == 3


def test_without_a_key_or_a_unique_key_every_row_is_new(ctx, place):
    wf_ctx, parent = place
    _run(wf_ctx, TABLE)
    result = _run(wf_ctx, TABLE)

    assert result.outputs["created"] == 3
    assert len(_selections(ctx, parent)) == 6


def test_a_key_of_several_fields_needs_all_of_them_to_agree(ctx, place):
    wf_ctx, parent = place
    _run(wf_ctx, TABLE, match_on=["number", "channel"])

    result = _run(
        wf_ctx,
        [{"number": 1, "channel": 1, "note": "x"}, {"number": 1, "channel": 2}],
        match_on=["number", "channel"],
    )

    assert result.outputs["updated"] == 1 and result.outputs["created"] == 1
    assert len(_selections(ctx, parent)) == 4


def test_numbers_match_as_a_unique_key_compares_them(ctx, place):
    """A column with a blank cell reaches the step as floats: 12.0 is the
    record holding 12."""
    wf_ctx, parent = place
    _run(wf_ctx, [{"number": 12, "label": "12"}], match_on=["number"])

    floats = _run(
        wf_ctx,
        [{"number": 12.0, "note": "x"}, {"number": float("nan"), "note": "y"}],
        match_on=["number"],
    )
    assert floats.outputs["updated"] == 1 and floats.outputs["created"] == 0

    # A number given for a text field is its text: 12 (or 12.0, from a
    # column with a blank) is the record whose label is "12", and is
    # written as "12".
    by_text = _run(
        wf_ctx,
        [{"label": 12.0, "note": "z"}, {"label": 7, "note": "new"}],
        match_on=["label"],
    )
    assert by_text.outputs["updated"] == 1 and by_text.outputs["created"] == 1
    labels = sorted(r.data["label"] for r in _selections(ctx, parent))
    assert labels == ["12", "7"]


def test_blank_and_repeated_keys_are_skipped_and_named(ctx, place):
    wf_ctx, parent = place
    result = _run(
        wf_ctx,
        [
            {"number": 1, "note": "first"},
            {"number": None, "note": "no key"},
            {"number": 1.0, "note": "again"},
        ],
        match_on=["number"],
    )

    assert result.outputs["created"] == 1 and result.outputs["skipped"] == 2
    assert result.outputs["skipped_rows"] == [
        "Row 2: no number to match it by",
        "Row 3: number 1.0 is also row 1, which was saved",
    ]
    (only,) = _selections(ctx, parent)
    assert only.data["note"] == "first"  # the repeat didn't overwrite it


def test_columns_to_fields_applies_before_matching(ctx, place):
    wf_ctx, parent = place
    mapping = {"Selection": "number", "Ch": "channel"}
    rows = [{"Selection": 1, "Ch": 1}, {"Selection": 2, "Ch": 3}]
    _run(wf_ctx, rows, match_on=["number"], field_mapping=mapping)

    result = _run(
        wf_ctx,
        [{"Selection": 2, "Ch": 4}],
        match_on=["number"],
        field_mapping=mapping,
    )

    assert result.outputs["updated"] == 1
    assert sorted(r.data["channel"] for r in _selections(ctx, parent)) == [1, 4]


def test_matching_stays_inside_the_record(ctx, place, make_record):
    wf_ctx, parent = place
    _run(wf_ctx, TABLE, match_on=["number"])
    other = make_record("study", "recording", {})

    result = _run(wf_ctx, TABLE, match_on=["number"], parent_record_id=str(other.id))

    assert result.outputs["created"] == 3  # the same numbers in another recording


def test_an_unknown_or_unmatchable_field_stops_the_step(ctx, place):
    wf_ctx, _ = place
    with pytest.raises(Exception, match="has no such field"):
        _run(wf_ctx, TABLE, match_on=["nope"])


def test_skip_leaves_matching_records_alone_and_add_new_never_matches(ctx, place):
    wf_ctx, parent = place
    _run(wf_ctx, TABLE, match_on=["number"])

    changed = [{"number": 1, "channel": 99}, {"number": 9, "channel": 5}]
    skipped = _run(wf_ctx, changed, match_on=["number"], if_exists="skip")
    assert skipped.outputs["created"] == 1 and skipped.outputs["skipped"] == 1
    assert "already exists, left as it is" in skipped.outputs["skipped_rows"][0]
    (one,) = [r for r in _selections(ctx, parent) if r.data["number"] == 1]
    assert one.data["channel"] != 99

    added = _run(wf_ctx, TABLE, match_on=["number"], if_exists="add_new")
    assert added.outputs["created"] == 3
    assert len(_selections(ctx, parent)) == 7


def test_several_records_with_the_key_are_not_guessed_between(ctx, place):
    wf_ctx, parent = place
    for _ in range(2):
        ctx.record_svc.add(
            "study", "selection", {"number": 5}, parent_record_id=str(parent.id)
        )

    result = _run(wf_ctx, [{"number": 5, "note": "?"}], match_on=["number"])

    assert result.outputs["skipped_rows"] == [
        "Row 1: several records already have number 5"
    ]
    assert all("note" not in r.data for r in _selections(ctx, parent))


def test_a_missing_mapped_column_fails_by_name_unless_optional(ctx, place):
    wf_ctx, parent = place
    mapping = {"No": "number", "Remark": "note"}
    rows = [{"No": 1}, {"No": 2}]
    with pytest.raises(Exception, match="no column 'Remark'"):
        _run(wf_ctx, rows, match_on=["number"], field_mapping=mapping)
    out = _run(
        wf_ctx,
        rows,
        match_on=["number"],
        field_mapping=mapping,
        optional_columns=["Remark"],
    )
    assert out.outputs["created"] == 2


@pytest.fixture()
def annotated(ctx, make_collection, make_schema, make_record):
    dataset = make_collection("study")
    make_schema("recording", fields=[])
    parent = make_record("study", "recording", {})
    ctx.schema_svc.create("selection", parent="recording")
    ctx.schema_svc.add_field("selection", "number", "integer")
    ctx.schema_svc.add_field(
        "selection", "grade", "string", restrictions={"choices": ["Y", "M", "N"]}
    )
    ctx.commit()
    return WorkflowContext(record=parent, dataset=dataset, _app_ctx=ctx), parent


_NOTES = [
    {"n": 1, "Annotation": "yes"},
    {"n": 2, "Annotation": " Y "},
    {"n": 3, "Annotation": "maybe"},
    {"n": 4, "Annotation": "N"},
    {"n": 5, "Annotation": "banana"},
]
_MAP = {
    "Annotation": {"values": {"yes": "Y", "y": "Y", "maybe": "M", "n": "N", "no": "N"}}
}


def _grades(ctx, parent):
    got = _selections(ctx, parent)
    return {r.data["number"]: r.data.get("grade") for r in got}


def test_values_are_matched_to_the_choices_ignoring_case_and_spaces(ctx, annotated):
    wf_ctx, parent = annotated
    mapping = {"n": "number", "Annotation": "grade"}
    rows = _NOTES[:4]
    _run(wf_ctx, rows, match_on=["number"], field_mapping=mapping, value_maps=_MAP)
    ctx.commit()
    assert _grades(ctx, parent) == {1: "Y", 2: "Y", 3: "M", 4: "N"}


def test_a_value_that_still_does_not_fit_follows_other(ctx, annotated):
    wf_ctx, parent = annotated
    mapping = {"n": "number", "Annotation": "grade"}

    def go(other):
        maps = {
            "Annotation": {**_MAP["Annotation"], **({"other": other} if other else {})}
        }
        return lambda: _run(
            wf_ctx, _NOTES, match_on=["number"], field_mapping=mapping, value_maps=maps
        )

    with pytest.raises(Exception, match="banana"):  # choices: fail by default
        go(None)()
    out = go("skip_row")()
    ctx.commit()
    assert out.outputs["skipped"] == 1 and 5 not in _grades(ctx, parent)
    out = go("empty")()
    ctx.commit()
    assert _grades(ctx, parent)[5] is None


def test_text_cells_from_a_commands_csv_become_the_field_types(ctx, place):
    wf_ctx, parent = place
    out = _run(
        wf_ctx,
        [
            {"number": "1", "channel": "2.0", "label": "x", "note": ""},
            {"number": "2", "channel": "", "label": "y", "note": "n"},
        ],
        match_on=["number"],
    )
    assert out.outputs["created"] == 2 and out.outputs["skipped"] == 0
    got = {r.data["number"]: r.data for r in _selections(ctx, parent)}
    assert got[1]["channel"] == 2 and got[1]["label"] == "x"
    assert "channel" not in got[2] or got[2]["channel"] is None


def test_a_text_cell_that_is_not_a_number_skips_the_row_and_warns(ctx, place):
    wf_ctx, _ = place
    out = _run(
        wf_ctx,
        [{"number": f"x{n}", "channel": 1} for n in range(5)],
        match_on=["number"],
    )
    from civex.workflows.executor import _with_skip_warning

    assert out.outputs["skipped"] == 5 and out.outputs["created"] == 0
    (warning,) = _with_skip_warning(out.outputs)["warnings"]
    assert warning["level"] == "warn"
    assert warning["message"] == (
        "5 rows not saved: number: … is not a whole number:"
        + "".join(f"\n  row {n + 1} ('x{n}')" for n in range(5))
    )


def test_an_update_from_a_row_is_held_to_unique_keys(ctx, place):
    """A row that would give the record it matches another record's unique
    values is skipped and named; the record is left as it was."""
    wf_ctx, parent = place
    ctx.schema_svc.set_unique_keys("selection", [["label"]])
    ctx.commit()
    _run(wf_ctx, [{"number": 1, "label": "x"}, {"number": 2, "label": "y"}])
    ctx.commit()

    result = _run(wf_ctx, [{"number": 2, "label": "x"}], match_on=["number"])
    ctx.commit()
    assert result.outputs["updated"] == 0 and result.outputs["skipped"] == 1
    assert "must be unique" in result.outputs["skipped_rows"][0]
    labels = {r.data["number"]: r.data["label"] for r in _selections(ctx, parent)}
    assert labels == {1: "x", 2: "y"}
