"""The unit lock holds for a device's push: the authority judges a field's
unit change against the values it holds (the rule `SchemaService.update_field`
applies, `check_unit_lock`), since a device may not hold them all."""

from __future__ import annotations

from civex.testing.peers import join, push


def _authority(project):
    authority = project("authority")
    authority.schema_svc.create("cast")
    authority.schema_svc.add_field(
        "cast", "o2", "float", restrictions={"unit": "umol/kg"}
    )
    authority.collection_svc.create("sea")
    authority.commit()
    return authority


def _field(ctx):
    (field,) = ctx.schema_svc.get("cast").fields
    return field


def test_a_pushed_unit_change_is_refused_while_the_server_holds_values(project):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    # A value the laptop has not seen.
    authority.record_svc.add("sea", "cast", {"o2": 210.0})
    authority.commit()
    # Nothing here holds a value, so the laptop may change it locally...
    laptop.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    laptop.commit()
    (result,) = push(authority, laptop).results
    # ...but the server refuses it, and says why.
    assert result.status != "applied"
    assert "can't change" in (result.message or "")
    assert _field(authority).restrictions == {"unit": "umol/kg"}


def test_a_pushed_unit_change_goes_in_while_nothing_is_held(project):
    authority = _authority(project)
    laptop = project("laptop")
    join(authority, laptop)
    laptop.schema_svc.update_field("cast", "o2", restrictions={"unit": "mmol/kg"})
    laptop.commit()
    (result,) = push(authority, laptop).results
    assert result.status == "applied", result.message
    assert _field(authority).restrictions == {"unit": "mmol/kg"}


def test_a_code_given_to_a_plain_label_goes_in_with_values_held(project):
    authority = _authority(project)
    authority.record_svc.add("sea", "cast", {"o2": 210.0})
    authority.commit()
    laptop = project("laptop")
    join(authority, laptop)
    rules = {"unit": "umol/kg", "unit_code": "umol/kg"}
    laptop.schema_svc.update_field("cast", "o2", restrictions=rules)
    laptop.commit()
    (result,) = push(authority, laptop).results
    assert result.status == "applied", result.message
    assert _field(authority).restrictions == rules
