"""Deleting and restoring a schema or a collection, with its records."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, ClassVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from civex.db.models import Dataset, Record, Schema
from civex.domain.exceptions import NotFoundError
from civex.repositories.local.record_repo import parent_allows_restore


class SoftDeletes:
    """`delete` stamps the row and every live record in it (of its kind, or in
    the collection) with one moment; `restore` brings back those stamped with
    it. A record deleted on its own before stays deleted."""

    _s: Session
    OWNER: ClassVar[type[Schema] | type[Dataset]]

    def _written(self, row: Any) -> Any:
        """The row as its DTO."""
        raise NotImplementedError

    def _sides(self) -> tuple[Any, Any, Any]:
        """The record's column for this, and the other thing it belongs to with
        the column for that."""
        if self.OWNER is Schema:
            return Record.schema_id, Dataset, Record.dataset_id
        return Record.dataset_id, Schema, Record.schema_id

    def _row(self, id: uuid.UUID) -> Any:
        return self._s.query(self.OWNER).filter_by(id=id).first()

    def delete(self, id: uuid.UUID, stamp: datetime | None = None) -> None:
        """Records of other schemas beneath one hidden by this stay visible,
        pointing at a deleted parent, until it is restored."""
        row = self._row(id)
        if row is None or row.deleted_at is not None:
            return
        now = stamp or datetime.now(timezone.utc)
        row.deleted_at = now
        # A delete is not an edit: the records keep the date they were last
        # changed (and so every copy of a synced project agrees on it).
        self._s.query(Record).filter(
            self._sides()[0] == id, Record.deleted_at.is_(None)
        ).update(
            {"deleted_at": now, "updated_at": Record.updated_at},
            synchronize_session=False,
        )
        self._s.flush()

    def restore(self, id: uuid.UUID, among: Any = None) -> Any:
        """A record whose other owner (its collection, or its kind) is deleted
        too stays with that: restoring that one brings it back.
        `among`: a condition on which records it may bring back."""
        row = self._row(id)
        if row is None:
            raise NotFoundError(f"{self.OWNER.__name__} '{id}' not found")
        cascade = self._cascade_query(id, row.deleted_at)
        stamp, row.deleted_at = row.deleted_at, None
        if cascade is not None:
            may = [] if among is None else [among]
            cascade.filter(*may).update(
                {"deleted_at": None, "updated_at": Record.updated_at},
                synchronize_session=False,
            )
            mine, other, theirs = self._sides()
            also = select(other.deleted_at).where(
                other.id == theirs, other.deleted_at.is_not(None)
            )
            self._s.query(Record).filter(
                mine == id, Record.deleted_at == stamp, also.exists(), *may
            ).update(
                {"deleted_at": also.scalar_subquery(), "updated_at": Record.updated_at},
                synchronize_session=False,
            )
        self._s.flush()
        return self._written(row)

    def cascade_count(self, id: uuid.UUID) -> int:
        """How many records restoring this would bring back."""
        row = self._row(id)
        cascade = self._cascade_query(id, row.deleted_at) if row else None
        return cascade.count() if cascade is not None else 0

    def _cascade_query(self, id: uuid.UUID, deleted_at: datetime | None) -> Any:
        """The records a restore brings back: deleted with it, not beneath one
        still deleted on its own (`parent_allows_restore`: a record can't come
        back under it), and whose other owner is live."""
        if deleted_at is None:
            return None
        mine, other, theirs = self._sides()
        return self._s.query(Record).filter(
            mine == id,
            Record.deleted_at == deleted_at,
            parent_allows_restore(Record, deleted_at),
            theirs.in_(select(other.id).where(other.deleted_at.is_(None))),
        )
