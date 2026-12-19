"""The unit lock: a field's unit (its symbol or UCUM code) can't change or go
once a record (a deleted one too: it can be restored) holds a value for it,
because nothing stored is converted. Giving a unit or a code to a field that
had none is allowed. One check (`SchemaService.check_unit_lock`), which every
path goes through; a design change says so before it is applied."""

from __future__ import annotations

import pytest

from civex.context import AppContext
from civex.domain import design as d
from civex.domain.exceptions import ValidationError


@pytest.fixture()
def depth(ctx: AppContext) -> AppContext:
    ctx.schema_svc.create("sample")
    ctx.schema_svc.add_field("sample", "depth", "float", restrictions={"unit": "m"})
    ctx.schema_svc.add_field("sample", "note", "string")
    ctx.collection_svc.create("field")
    ctx.commit()
    return ctx


def test_an_empty_field_may_change_its_unit(depth: AppContext) -> None:
    depth.record_svc.add("field", "sample", {"note": "no depth yet"})
    depth.schema_svc.update_field("sample", "depth", restrictions={"unit": "ft"})
    (field,) = [f for f in depth.schema_svc.get("sample").fields if f.name == "depth"]
    assert field.restrictions == {"unit": "ft"}


@pytest.mark.parametrize(
    "rules",
    [
        {"unit": "ft"},
        {},  # removing it
        {"unit": "umol/kg", "unit_code": "umol/kg"},
    ],
)
def test_a_field_holding_a_value_keeps_its_unit(depth: AppContext, rules) -> None:
    depth.record_svc.add("field", "sample", {"depth": 3.5})
    depth.commit()
    with pytest.raises(ValidationError, match="can't change"):
        depth.schema_svc.update_field("sample", "depth", restrictions=rules)


def test_other_rules_and_the_same_unit_spelled_otherwise_still_change(
    ctx: AppContext,
) -> None:
    ctx.schema_svc.create("cast")
    ctx.schema_svc.add_field("cast", "temp", "float", restrictions={"unit": "°C"})
    ctx.collection_svc.create("sea")
    ctx.record_svc.add("sea", "cast", {"temp": 4.0})
    ctx.commit()
    # degC is °C, and Cel its own code (never stored): the unit is the same.
    ctx.schema_svc.update_field(
        "cast", "temp", restrictions={"unit": "degC", "unit_code": "Cel", "min": -2}
    )
    (temp,) = ctx.schema_svc.get("cast").fields
    assert temp.restrictions == {"unit": "°C", "min": -2}


def test_a_value_in_a_kind_below_counts(ctx: AppContext) -> None:
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "depth", "float", restrictions={"unit": "m"})
    ctx.schema_svc.create("station", parent="site")
    ctx.collection_svc.create("sea")
    site = ctx.record_svc.add("sea", "site", {})
    ctx.record_svc.add("sea", "station", {"depth": 10.0}, str(site.id))
    ctx.commit()
    with pytest.raises(ValidationError, match="can't change"):
        ctx.schema_svc.update_field("site", "depth", restrictions={"unit": "ft"})


def test_a_blank_holds_nothing(depth: AppContext) -> None:
    depth.record_svc.add("field", "sample", {"depth": None, "note": "x"})
    depth.commit()
    depth.schema_svc.update_field("sample", "depth", restrictions={"unit": "cm"})


def test_a_deleted_record_still_holds_its_value(depth: AppContext) -> None:
    # Deleted, it can be restored: its value would come back under the new
    # unit. Purged, it is gone and holds nothing.
    gone = depth.record_svc.add("field", "sample", {"depth": 1.0})
    depth.record_svc.delete(str(gone.id))
    depth.commit()
    with pytest.raises(ValidationError, match="can't change"):
        depth.schema_svc.update_field("sample", "depth", restrictions={"unit": "cm"})
    depth.record_svc.purge(str(gone.id))
    depth.commit()
    depth.schema_svc.update_field("sample", "depth", restrictions={"unit": "cm"})


def test_a_deleted_kind_below_still_holds_its_records(ctx: AppContext) -> None:
    ctx.schema_svc.create("site")
    ctx.schema_svc.add_field("site", "depth", "float", restrictions={"unit": "m"})
    ctx.schema_svc.create("station", parent="site")
    ctx.collection_svc.create("sea")
    site = ctx.record_svc.add("sea", "site", {})
    ctx.record_svc.add("sea", "station", {"depth": 10.0}, str(site.id))
    ctx.commit()
    ctx.schema_svc.delete("station")
    ctx.commit()
    with pytest.raises(ValidationError, match="can't change"):
        ctx.schema_svc.update_field("site", "depth", restrictions={"unit": "ft"})


def test_a_field_without_a_unit_may_be_given_one(ctx: AppContext) -> None:
    # Its values were in some unit all along: naming it converts nothing.
    ctx.schema_svc.create("cast")
    ctx.schema_svc.add_field("cast", "depth", "float")
    ctx.collection_svc.create("sea")
    ctx.record_svc.add("sea", "cast", {"depth": 12.0})
    ctx.commit()
    ctx.schema_svc.update_field("cast", "depth", restrictions={"unit": "m"})
    with pytest.raises(ValidationError, match="can't change"):
        ctx.schema_svc.update_field("cast", "depth", restrictions={"unit": "ft"})
    with pytest.raises(ValidationError, match="can't change"):
        ctx.schema_svc.update_field("cast", "depth", restrictions={})


def test_a_plain_label_may_gain_a_code_but_not_change_or_lose_it(
    ctx: AppContext,
) -> None:
    ctx.schema_svc.create("water")
    ctx.schema_svc.add_field("water", "o2", "float", restrictions={"unit": "umol/kg"})
    ctx.collection_svc.create("sea")
    ctx.record_svc.add("sea", "water", {"o2": 200.0})
    ctx.commit()
    # Giving it the code it lacked says the same thing in another form.
    coded = {"unit": "umol/kg", "unit_code": "umol/kg"}
    ctx.schema_svc.update_field("water", "o2", restrictions=dict(coded))
    for rules in ({"unit": "umol/kg", "unit_code": "mmol/kg"}, {"unit": "umol/kg"}):
        with pytest.raises(ValidationError, match="can't change"):
            ctx.schema_svc.update_field("water", "o2", restrictions=rules)
    (o2,) = ctx.schema_svc.get("water").fields
    assert o2.restrictions == coded


def test_a_design_that_only_adds_a_code_is_safe(ctx: AppContext) -> None:
    ctx.schema_svc.create("water")
    ctx.schema_svc.add_field("water", "o2", "float", restrictions={"unit": "umol/kg"})
    ctx.collection_svc.create("sea")
    ctx.record_svc.add("sea", "water", {"o2": 200.0})
    ctx.commit()
    wanted = d.normalise(ctx.design_svc.current())
    wanted["schemas"][0]["fields"][0]["restrictions"] = {
        "unit": "umol/kg",
        "unit_code": "umol/kg",
    }
    (change,) = ctx.design_svc.changes(None, wanted)
    assert change.safe and change.applicable
    assert not ctx.design_svc.apply(None, wanted, [change.key]).failed


def test_a_design_change_of_unit_is_harmful_and_not_applicable(
    depth: AppContext,
) -> None:
    depth.record_svc.add("field", "sample", {"depth": 3.5})
    depth.commit()
    wanted = d.normalise(depth.design_svc.current())
    (field,) = [f for f in wanted["schemas"][0]["fields"] if f["name"] == "depth"]
    field["restrictions"] = {"unit": "ft"}
    (change,) = depth.design_svc.changes(None, wanted)
    assert (change.attr, change.safe, change.applicable) == (
        "restrictions",
        False,
        False,
    )
    assert change.records == 1 and "can't change" in change.reason
    result = depth.design_svc.apply(None, wanted, [change.key])
    assert change.key in result.failed and not result.applied


def test_removing_a_unit_is_harmful_in_a_design_and_adding_one_is_not() -> None:
    safe, reason = d.restriction_change({"unit": "m", "max": 3}, {"max": 3})
    assert not safe and "nothing converted" in reason
    safe, _ = d.restriction_change({"max": 3}, {"unit": "m", "max": 3})
    assert safe
    # The same unit spelled otherwise is no change (one encoding: units).
    safe, _ = d.restriction_change({"unit": "°C"}, {"unit": "degC"})
    assert safe


def test_a_design_change_meets_the_lock_for_deleted_records(
    depth: AppContext,
) -> None:
    gone = depth.record_svc.add("field", "sample", {"depth": 3.5})
    depth.record_svc.delete(str(gone.id))
    depth.commit()
    wanted = d.normalise(depth.design_svc.current())
    (field,) = [f for f in wanted["schemas"][0]["fields"] if f["name"] == "depth"]
    field["restrictions"] = {"unit": "ft"}
    (change,) = depth.design_svc.changes(None, wanted)
    assert not change.applicable and "can't change" in change.reason
