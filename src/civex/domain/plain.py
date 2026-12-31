"""What a dataclass that is only its fields is written as."""

from __future__ import annotations

import uuid
from dataclasses import fields
from datetime import datetime
from typing import Any, ClassVar


class Plain:
    """A dataclass that can be written as JSON: `to_dict` is its fields, ids and
    times as text, and the properties in `WORKED_OUT`, less those `OMITTED`."""

    OMITTED: ClassVar[tuple[str, ...]] = ()
    WORKED_OUT: ClassVar[tuple[str, ...]] = ()

    def to_dict(self) -> dict[str, Any]:
        names = [f.name for f in fields(self) if f.name not in self.OMITTED]  # type: ignore[arg-type]
        return {n: _written(getattr(self, n)) for n in (*names, *self.WORKED_OUT)}


def _written(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Plain):
        return value.to_dict()
    if isinstance(value, (list, tuple)):
        return [v.to_dict() if isinstance(v, Plain) else v for v in value]
    return value
