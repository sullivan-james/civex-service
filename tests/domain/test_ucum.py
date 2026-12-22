"""UCUM codes are checked by their form; every unit civex knows has its code,
and a field's code is the table's for those, or the one given with a plain
label."""

from __future__ import annotations

import pytest

from civex.domain import ucum, units
from civex.domain.exceptions import ValidationError

GOOD = [
    "m",
    "/min",
    "10*3/uL",
    "10*-7",
    "{cells}/uL",
    "m/s2",
    "kg.m/s2",
    "mm[Hg]",
    "umol/kg",
    "Cel",
    "[degF]",
    "%",
    "mg/dL",
    "/[HPF]",
    "4.[pi].10*-7.N/A2",
    "m-1",
    "m+2",
    "(m/s)/h",
    "{rbc}",
    "kg{wet}/m3",
    "[in_i]2",
    "'",
    "1",
]
BAD = [
    "",
    "m//s",
    "m.",
    "/",
    "{x",
    "x}",
    "°C",
    "m s",
    "m-",
    "m/(s",
    "[in_i",
    "in_i]",
    "m/{a{b}}",
    "()",
    "a" * 65,
    None,
    3,
]


@pytest.mark.parametrize("code", GOOD)
def test_well_formed_codes_pass(code: str) -> None:
    assert ucum.check(code) == code and ucum.is_code(code)


@pytest.mark.parametrize("code", BAD)
def test_badly_formed_codes_are_refused(code) -> None:
    with pytest.raises(ValidationError):
        ucum.check(code)


def test_every_unit_civex_knows_has_a_well_formed_code() -> None:
    assert set(units.UCUM) == set(units.UNITS)
    for symbol, code in units.UCUM.items():
        assert ucum.is_code(code), symbol
    # The ones whose UCUM spelling differs from what people type.
    assert units.UCUM["°C"] == "Cel" and units.UCUM["°F"] == "[degF]"
    assert units.UCUM["fathom"] == "[fth_i]" and units.UCUM["nmi"] == "[nmi_i]"
    assert units.UCUM["kn"] == "[kn_i]" and units.UCUM["lb"] == "[lb_av]"
    assert units.UCUM["in"] == "[in_i]" and units.UCUM["ft"] == "[ft_i]"


def test_a_fields_code_is_the_tables_or_the_one_given() -> None:
    assert units.code_of({"unit": "degC"}) == "Cel"
    assert units.code_of({"unit": "umol/kg", "unit_code": "umol/kg"}) == "umol/kg"
    assert units.code_of({"unit": "ppt"}) is None
    assert units.code_of({}) is None


def test_a_code_is_normalised_against_the_table() -> None:
    rules = {"unit": "°C", "unit_code": "Cel"}
    units.normalise_code(rules)
    assert rules == {"unit": "°C"}  # the table's own: never stored
    with pytest.raises(ValidationError, match="Cel"):
        units.normalise_code({"unit": "°C", "unit_code": "K"})
    with pytest.raises(ValidationError, match="not a UCUM code"):
        units.normalise_code({"unit": "ppt", "unit_code": "parts per"})
    with pytest.raises(ValidationError, match="with a unit"):
        units.normalise_code({"unit_code": "m"})
    rules = {"unit": "ppt", "unit_code": "[ppth]"}
    units.normalise_code(rules)
    assert rules["unit_code"] == "[ppth]"
