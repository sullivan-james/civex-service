"""Units for numeric fields.

A field has exactly one unit and every stored value is in it. Conversion only
happens at the edges where data enters (CSV import, CLI, the record form):
``convert()`` turns "1024 ft" into the metres a depth field stores. The
service layer never converts; it only checks the unit symbol.

The table covers units that can be converted. A field may also carry any other
symbol (say ``umol/kg``) as a plain label: it is shown but nothing can be
converted to or from it, so entry in that field is always in the stated unit.

Each unit of the table has its code in UCUM (`UCUM`), the machine-readable
name other tools understand (`Cel` for °C, `[ft_i]` for a foot). A field
whose unit is a plain label may carry one in `restrictions.unit_code`, checked
for its form (`civex.domain.ucum`); a table unit's code is always the
table's, never stored. `code_of` is the one way to read a field's code.

A field's unit (its symbol, or a code it has) can't change or go once it holds
a value (`unit_changes`, applied by `SchemaService.check_unit_lock`): nothing
stored is converted, so the values would silently change meaning. Giving a
field a unit, or a plain label a code, it lacked is allowed.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from civex.domain import ucum
from civex.domain.exceptions import ValidationError


class Unit(NamedTuple):
    dimension: str
    factor: float  # value in the dimension's base unit = value * factor + offset
    offset: float = 0.0


UNITS: dict[str, Unit] = {
    # length, base m
    "m": Unit("length", 1.0),
    "mm": Unit("length", 0.001),
    "cm": Unit("length", 0.01),
    "km": Unit("length", 1000.0),
    "in": Unit("length", 0.0254),
    "ft": Unit("length", 0.3048),
    "fathom": Unit("length", 1.8288),
    "nmi": Unit("length", 1852.0),
    # temperature, base °C
    "°C": Unit("temperature", 1.0),
    "K": Unit("temperature", 1.0, -273.15),
    "°F": Unit("temperature", 5.0 / 9.0, -160.0 / 9.0),
    # pressure, base dbar (depth in the sea is about 1 dbar per metre)
    "dbar": Unit("pressure", 1.0),
    "Pa": Unit("pressure", 0.0001),
    "hPa": Unit("pressure", 0.01),
    "kPa": Unit("pressure", 0.1),
    "bar": Unit("pressure", 10.0),
    # time, base s
    "s": Unit("time", 1.0),
    "min": Unit("time", 60.0),
    "h": Unit("time", 3600.0),
    "d": Unit("time", 86400.0),
    # speed, base m/s
    "m/s": Unit("speed", 1.0),
    "km/h": Unit("speed", 1000.0 / 3600.0),
    "kn": Unit("speed", 1852.0 / 3600.0),
    # mass, base kg
    "g": Unit("mass", 0.001),
    "kg": Unit("mass", 1.0),
    "lb": Unit("mass", 0.45359237),
}

# Each table unit's code in UCUM (https://ucum.org/ucum): the customary units
# are UCUM's international ones (`_i`), the pound avoirdupois.
UCUM: dict[str, str] = {
    "m": "m",
    "mm": "mm",
    "cm": "cm",
    "km": "km",
    "in": "[in_i]",
    "ft": "[ft_i]",
    "fathom": "[fth_i]",
    "nmi": "[nmi_i]",
    "°C": "Cel",
    "K": "K",
    "°F": "[degF]",
    "dbar": "dbar",
    "Pa": "Pa",
    "hPa": "hPa",
    "kPa": "kPa",
    "bar": "bar",
    "s": "s",
    "min": "min",
    "h": "h",
    "d": "d",
    "m/s": "m/s",
    "km/h": "km/h",
    "kn": "[kn_i]",
    "g": "g",
    "kg": "kg",
    "lb": "[lb_av]",
}

# Typed variants people actually write.
ALIASES = {
    "degC": "°C",
    "C": "°C",
    "degF": "°F",
    "F": "°F",
    "knot": "kn",
    "knots": "kn",
}

MAX_SYMBOL_LENGTH = 24


def canonical(symbol: str) -> str:
    """The table's spelling of *symbol* (aliases resolved), else as given."""
    s = symbol.strip()
    return ALIASES.get(s, s)


def validate_symbol(symbol: object) -> str:
    """Check a `unit` restriction value; returns the canonical symbol."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValidationError("unit must be a non-empty text symbol such as 'm'")
    s = canonical(symbol)
    if len(s) > MAX_SYMBOL_LENGTH or re.search(r"\s", s):
        raise ValidationError(
            f"unit '{symbol}' must be a short symbol with no spaces, e.g. 'm' or 'umol/kg'"
        )
    return s


def normalise(restrictions: dict) -> None:
    """Check a field's unit and its code (in place): the symbol made
    canonical (`validate_symbol`), the code as `normalise_code` keeps it. The
    one check for every path that saves a field, a device's push included."""
    if "unit" in restrictions:
        restrictions["unit"] = validate_symbol(restrictions["unit"])
    normalise_code(restrictions)


def normalise_code(restrictions: dict) -> None:
    """Check `restrictions`' `unit_code` (in place): a unit of the table has
    its own code, so one given with it must be that code and is dropped; a
    plain label's code must be UCUM by its form; a code needs a unit."""
    if "unit_code" not in restrictions:
        return
    code = restrictions["unit_code"]
    if code is None or code == "":
        del restrictions["unit_code"]
        return
    unit = restrictions.get("unit")
    if not unit:
        raise ValidationError("A UCUM code goes with a unit: set the unit too")
    known = UCUM.get(canonical(str(unit)))
    if known is not None:
        if code != known:
            raise ValidationError(
                f"The UCUM code of {unit} is '{known}', not '{code}': "
                "civex knows the codes of its own units"
            )
        del restrictions["unit_code"]
        return
    restrictions["unit_code"] = ucum.check(code)


def code_of(restrictions: dict | None) -> str | None:
    """A field's unit's UCUM code: the table's for a unit it has, else the
    code given with a plain label, else None."""
    rules = restrictions or {}
    unit = rules.get("unit")
    if not unit:
        return None
    return UCUM.get(canonical(str(unit))) or rules.get("unit_code") or None


def unit_of(restrictions: dict | None) -> tuple[str | None, str | None]:
    """What a field's unit is, as the unit lock compares it: the canonical
    symbol and the UCUM code."""
    rules = restrictions or {}
    unit = rules.get("unit")
    return (canonical(str(unit)) if unit else None, code_of(rules))


def unit_changes(before: dict | None, after: dict | None) -> bool:
    """Whether going from `before` to `after` restrictions changes what a
    field's values mean: the rule the unit lock applies wherever a field
    changes (an edit here, a design change, a device's push). Changing or
    removing a unit or a code does; giving a unit (or a code) to a field that
    had none says what its values already were, and does not, nor does the
    same unit spelled otherwise."""
    (was_unit, was_code), (now_unit, now_code) = unit_of(before), unit_of(after)
    if was_unit is not None and was_unit != now_unit:
        return True
    return was_code is not None and was_code != now_code


def stamp_differs(stamp: list | tuple | None, restrictions: dict | None) -> bool:
    """Whether a value entered under `stamp` (a device's [symbol, code] for
    the field, None for no unit: `SyncEntry.units`) would be read in another
    unit under `restrictions`. The lock's rule (`unit_changes`), and more: a
    value entered with no unit is not taken where the field now has one. A
    unit given to values already held says what they were; a value entered
    without one says nothing, and could be in any unit. A code given to the
    same plain label is the same unit."""
    was_unit, was_code = (stamp or (None, None))[:2]
    now_unit, now_code = unit_of(restrictions)
    if was_unit != now_unit:
        return True
    return was_code is not None and was_code != now_code


def stamp_of(restrictions: dict | None) -> list[str | None] | None:
    """A field's unit as a device stamps it (`SyncEntry.units`): [canonical
    symbol, UCUM code or None], None for no unit."""
    symbol, code = unit_of(restrictions)
    return [symbol, code] if symbol is not None else None


def shown(stamp: list | tuple | None) -> str:
    """A unit stamp (`stamp_of`) as a person reads it: 'm', 'umol/kg
    (umol/kg)', 'no unit'."""
    symbol, code = (stamp or (None, None))[:2]
    if symbol is None:
        return "no unit"
    return f"{symbol} ({code})" if code and code != symbol else symbol


def moved_message(field: str, was: list | tuple | None, now: dict | None) -> str:
    """Why a value entered under one unit (a stamp, `stamp_of`) is not taken
    where the field now has another."""

    def show(symbol: str | None, code: str | None) -> str:
        return shown([symbol, code] if symbol else None)

    then, here = shown(was), show(*unit_of(now))
    return (
        f"'{field}' is in {here} here, but this value was entered in {then}, "
        f"and nothing stored is converted: enter it again in {here}."
    )


def locked_message(field: str) -> str:
    """Why a field's unit can't change (the unit lock)."""
    return (
        f"The unit of '{field}' can't change: records hold values in it, and "
        "nothing stored is converted. Add a new field for another unit."
    )


def dimension_of(symbol: str) -> str | None:
    unit = UNITS.get(canonical(symbol))
    return unit.dimension if unit else None


def convert(value: float, source: str, target: str) -> float:
    """Convert *value* from unit *source* to *target*.

    Raises ValidationError if either unit is unknown to the table or they
    measure different things.
    """
    src, dst = canonical(source), canonical(target)
    if src == dst:
        return value
    a, b = UNITS.get(src), UNITS.get(dst)
    if a is None or b is None:
        unknown = source if a is None else target
        raise ValidationError(
            f"Can't convert between '{source}' and '{target}': "
            f"'{unknown}' is not a convertible unit"
        )
    if a.dimension != b.dimension:
        raise ValidationError(
            f"Can't convert {source} ({a.dimension}) to {target} ({b.dimension})"
        )
    base = value * a.factor + a.offset
    return (base - b.offset) / b.factor


_QUANTITY_RE = re.compile(
    r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(\S.*?)?\s*$"
)


def parse_quantity(text: str) -> tuple[float, str | None]:
    """Split "1024 ft" into (1024.0, "ft"); a bare number has no unit.
    Raises ValueError for anything else."""
    m = _QUANTITY_RE.match(text)
    if not m:
        raise ValueError(f"not a number or quantity: {text!r}")
    unit = canonical(m.group(2)) if m.group(2) else None
    return float(m.group(1)), unit


def to_field_unit(text: str, field_unit: str | None) -> float:
    """Read typed or imported text for a field stored in *field_unit*.

    A bare number is taken to already be in the field's unit. "1024 ft"
    is converted. A unit on a field that has none is an error rather than
    being dropped: the number would silently change meaning.
    """
    value, given = parse_quantity(text)
    if given is None:
        return value
    if field_unit is None:
        raise ValidationError(
            f"'{text}' has a unit but this field has none; enter just the number"
        )
    return convert(value, given, field_unit)
