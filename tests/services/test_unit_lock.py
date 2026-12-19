"""The unit lock: a field's unit (its symbol or UCUM code) can't change once a
live record holds a value for it, because nothing stored is converted. One
check (`SchemaService.update_field`), which every path goes through; a design
change says so before it is applied."""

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


def test_a_deleted_record_or_a_blank_holds_nothing(depth: AppContext) -> None:
    gone = depth.record_svc.add("field", "sample", {"depth": 1.0})
    depth.record_svc.add("field", "sample", {"depth": None, "note": "x"})
    depth.record_svc.delete(str(gone.id))
    depth.commit()
    depth.schema_svc.update_field("sample", "depth", restrictions={"unit": "cm"})


def test_a_free_labels_code_is_locked_too(ctx: AppContext) -> None:
    ctx.schema_svc.create("water")
    ctx.schema_svc.add_field(
        "water", "o2", "float", restrictions={"unit": "umol/kg"}
    )
    ctx.collection_svc.create("sea")
    ctx.record_svc.add("sea", "water", {"o2": 200.0})
    ctx.commit()
    # Read literally: a code given where there was none is a change too.
    with pytest.raises(ValidationError, match="can't change"):
        ctx.schema_svc.update_field(
            "water", "o2", restrictions={"unit": "umol/kg", "unit_code": "umol/kg"}
        )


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


def test_removing_a_unit_is_harmful_in_a_design() -> None:
    safe, reason = d.restriction_change({"unit": "m", "max": 3}, {"max": 3})
    assert not safe and "nothing converted" in reason
