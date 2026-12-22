"""The one coercion: a cell's text as the value a field of a civex dtype holds.

Every data move that turns text into field values goes through here: the
spreadsheet import wizard, the Table step's rows and the ports a workflow step
reads and gives (`civex.workflows.ports`). Text goes straight to the target
dtype; there is no intermediate typed form to convert twice.

Not here yet (C7): the unit text, partial-date and geo parsing in
`RecordService.coerce_value` move into this module later.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

#: The types a cell can be coerced to. Others pass through unchanged.
CELL_DTYPES = (
    "string",
    "longtext",
    "integer",
    "float",
    "boolean",
    "date",
    "datetime",
    "url",
)

#: The types a cell holds as JSON text (`domain.tables.cell` writes them so).
JSON_DTYPES = ("tags", "reference_list", "file_list", "geo")

#: A whole number is only taken for an integer when it is safe in JSON/JS.
MAX_INT = 2**53

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MIDNIGHT = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T]00:00(:00(\.0+)?)?$")
_DATETIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$"
)
TRUE = frozenset({"true", "yes"})
FALSE = frozenset({"false", "no"})


def is_date(text: str) -> bool:
    if not DATE.match(text):
        return False
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def is_datetime(text: str) -> bool:
    if not _DATETIME.match(text):
        return False
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        return False
    return True


def coerce_cell(value: Any, dtype: str) -> Any:
    """The value a field of `dtype` holds for a cell. Raises ValueError with a
    plain reason ("'abc' is not a whole number") when it can't be one. A cell
    that is already a number, boolean or other value (a table read without
    "as written") is accepted where it fits; types this doesn't know are
    passed on unchanged, for the record's own checks."""
    if dtype in JSON_DTYPES and isinstance(value, str) and value.strip()[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return value
    if dtype not in CELL_DTYPES:
        return value
    if isinstance(value, bool):
        if dtype == "boolean":
            return value
        value = str(value).lower()
    text = str(value).strip()
    if dtype in ("string", "longtext", "url"):
        return value if isinstance(value, str) else text
    if dtype == "integer":
        try:
            number = float(text)
        except ValueError:
            raise ValueError(f"'{text}' is not a whole number") from None
        if not number.is_integer() or abs(number) >= MAX_INT:
            raise ValueError(f"'{text}' is not a whole number")
        return int(number)
    if dtype == "float":
        try:
            number = float(text)
        except ValueError:
            raise ValueError(f"'{text}' is not a number") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError(f"'{text}' is not a number")
        return number
    if dtype == "boolean":
        low = text.lower()
        if low in TRUE or low in ("1", "1.0"):
            return True
        if low in FALSE or low in ("0", "0.0"):
            return False
        raise ValueError(f"'{text}' is not yes or no")
    if dtype == "date":
        m = MIDNIGHT.match(text)
        day = m.group(1) if m else text
        if not is_date(day):
            raise ValueError(f"'{text}' is not a date (use year-month-day)")
        return day
    # datetime
    if is_date(text):
        return f"{text}T00:00:00"
    if not is_datetime(text):
        raise ValueError(f"'{text}' is not a date and time (year-month-day hh:mm)")
    return text.replace(" ", "T", 1)
