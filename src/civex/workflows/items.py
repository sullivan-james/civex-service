"""`for_each: <step>.<output>`: the items a step runs over, one run each.

An item is a row of a table output (`$CIVEX_OUT/<name>.csv` of an earlier
step), a file of a folder output (`$CIVEX_OUT/<name>/`), an element of a list,
or a line of a text output (`$CIVEX_OUT/<name>`; a text that is a JSON array is
that array).
The step sees its item as `$CIVEX_ITEM` (JSON), `$CIVEX_ITEM_INDEX` (from 0),
`$CIVEX_ITEM_COUNT`, and for a row each column as `$CIVEX_ITEM_<COLUMN>`
(upper case, only the columns whose names are shell-safe) or for a plain value
`$CIVEX_ITEM_VALUE`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from civex.workflows.io_convert import table_rows

#: The most items one `for_each` runs over; more is an error, not a cut.
MAX_ITEMS = 500
MAX_ITEM_CHARS = 64 * 1024
_COLUMN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ItemsError(ValueError):
    """What a `for_each` names isn't something to loop over."""


def env_name(prefix: str, name: str) -> str | None:
    """`<PREFIX><NAME>` for an environment variable, or None when `name` isn't
    shell-safe (letters, digits and `_`, not starting with a digit)."""
    return f"{prefix}{str(name).upper()}" if _COLUMN.match(str(name)) else None


def items_of(value: Any, ref: str) -> list[Any]:
    """The items of an earlier step's output `value` (named `ref` in the
    error), or ItemsError."""
    rows = table_rows(value)
    if rows is not None:
        items: list[Any] = rows
    elif isinstance(value, list):
        items = value
    elif isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except ValueError as e:
                raise ItemsError(f"'{ref}' looks like a list but isn't JSON: {e}")
            if not isinstance(parsed, list):
                raise ItemsError(f"'{ref}' isn't a list")
            items = parsed
        else:
            items = [line for line in text.splitlines() if line.strip()]
    else:
        raise ItemsError(
            f"'{ref}' is not a table, a list or text: nothing to loop over"
        )
    if len(items) > MAX_ITEMS:
        raise ItemsError(
            f"'{ref}' has {len(items)} items: a `for_each` runs over at most {MAX_ITEMS}"
        )
    return items


def item_env(item: Any, index: int, count: int) -> dict[str, str]:
    """The environment variables that hand `item` to a step."""
    whole = json.dumps(item, default=str)
    if len(whole) > MAX_ITEM_CHARS:
        raise ItemsError(f"item {index} is over {MAX_ITEM_CHARS // 1024} KB of JSON")
    env = {
        "CIVEX_ITEM": whole,
        "CIVEX_ITEM_INDEX": str(index),
        "CIVEX_ITEM_COUNT": str(count),
    }
    if isinstance(item, dict):
        for name, value in item.items():
            var = env_name("CIVEX_ITEM_", name)
            if var:
                env[var] = (
                    value if isinstance(value, str) else json.dumps(value, default=str)
                )
    else:
        env["CIVEX_ITEM_VALUE"] = item if isinstance(item, str) else json.dumps(item)
    return env
