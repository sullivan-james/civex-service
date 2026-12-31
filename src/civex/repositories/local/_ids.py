"""Id helpers shared by the local repositories."""

from __future__ import annotations

import uuid
from typing import Any


def prefix_span(prefix: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """The lowest and highest ids that start with `prefix` (hex, dashes
    optional), or None when nothing can: not hex, or longer than an id."""
    digits = prefix.lower().replace("-", "")
    if (
        not digits
        or len(digits) > 32
        or any(c not in "0123456789abcdef" for c in digits)
    ):
        return None
    pad = 32 - len(digits)
    return uuid.UUID(digits + "0" * pad), uuid.UUID(digits + "f" * pad)


def one_by_prefix(session, model, prefix: str) -> Any:
    """The row of `model` whose id is `prefix` or starts with it (4 hex digits
    at least), when exactly one does."""
    try:
        return session.get(model, uuid.UUID(prefix))
    except ValueError:
        pass
    span = prefix_span(prefix)
    if span is None or len(prefix.replace("-", "")) < 4:
        return None
    rows = session.query(model).filter(model.id.between(*span)).limit(2).all()
    return rows[0] if len(rows) == 1 else None


def id_if_free(session, model, wanted: uuid.UUID | None) -> uuid.UUID | None:
    """`wanted`, unless a row of `model` (deleted or not, seen by the caller or
    not) already has it: then None, and a new id is made. How a bundle read in
    keeps the ids of what it names wherever it can."""
    from sqlalchemy import select

    from civex.db import read_scope

    if wanted is None:
        return None
    with read_scope.unscoped(session):
        taken = session.scalar(select(model.id).where(model.id == wanted))
    return None if taken is not None else wanted


def kept_id(session, model, wanted: uuid.UUID | None) -> dict[str, uuid.UUID]:
    """`{"id": wanted}` for a new row of `model` when that id is free, else
    nothing (the model's own default makes one)."""
    kept = id_if_free(session, model, wanted)
    return {"id": kept} if kept is not None else {}
