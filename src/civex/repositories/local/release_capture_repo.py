"""Release captures: the records a release asked for now will hold, copied as
they are (`ReleaseService.capture`), and read back a page at a time when the
release is made from them.

Every copy is one INSERT ... SELECT in the database: no record is loaded to
choose or copy it, however many there are. Which records is the bundle's own
rule (`BundleService._chosen_records` / `_pages`), here as set statements:
the live records of some collections, or those a query lists or exactly some
ids (live), with every record above them (whatever its state, as
`RecordService.ancestor_trails` finds them) and, when asked, every live record
beneath them (`RecordService.beneath`), each at most `depth` levels away."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Integer,
    Uuid,
    delete,
    func,
    insert,
    text,
    literal,
    select,
    tuple_,
    update,
)
from sqlalchemy.orm import Session, aliased

from civex.domain.chunks import chunks
from civex.db.models import (
    FileReference,
    Record,
    ReleaseCapture,
    ReleaseCaptureFile,
    ReleaseCaptureRecord,
)
from civex.domain.query import ResolvedQuery
from civex.repositories.local.record_repo import _base_query

_CHUNK = 500
_COPIED = (
    ReleaseCaptureRecord.capture_id,
    ReleaseCaptureRecord.level,
    ReleaseCaptureRecord.created_at,
    ReleaseCaptureRecord.record_id,
    ReleaseCaptureRecord.dataset_id,
    ReleaseCaptureRecord.schema_id,
    ReleaseCaptureRecord.parent_record_id,
    ReleaseCaptureRecord.data,
    ReleaseCaptureRecord.updated_at,
)
_PAGE_KEY = (
    ReleaseCaptureRecord.level,
    ReleaseCaptureRecord.created_at,
    ReleaseCaptureRecord.record_id,
)


def _row(capture_id: uuid.UUID, level: Any, rec: Any = Record) -> tuple[Any, ...]:
    """The columns a copied record is written with, read from `rec`."""
    return (
        literal(capture_id, Uuid()),
        level if not isinstance(level, int) else literal(level, Integer()),
        rec.created_at,
        rec.id,
        rec.dataset_id,
        rec.schema_id,
        rec.parent_record_id,
        rec.data,
        rec.updated_at,
    )


class LocalReleaseCaptureRepository:
    def __init__(self, session: Session, is_postgres: bool = False) -> None:
        self._s = session
        self._pg = is_postgres

    # -- the capture row -------------------------------------------------------

    def hold_tables(self) -> None:
        """PostgreSQL: the first statement of a capture's snapshot. Holds the
        tables it reads (ACCESS SHARE, which no reader or writer waits for)
        until it ends, so a table rebuilt meanwhile (`records` laid out in
        partitions: copied, dropped and renamed) can't be swapped under the
        snapshot, which would see the new table empty. A LOCK takes no
        snapshot itself, so the one taken next is from after it."""
        if self._pg:
            self._s.execute(
                text(
                    "LOCK TABLE records, schemas, fields, datasets, "
                    "file_references IN ACCESS SHARE MODE"
                )
            )

    def create(self, **values: Any) -> uuid.UUID:
        row = ReleaseCapture(**values)
        self._s.add(row)
        self._s.flush()
        return row.id

    def get(self, capture_id: uuid.UUID, lock: bool = False) -> ReleaseCapture | None:
        """The capture; with `lock`, held (FOR UPDATE on PostgreSQL) until
        the transaction ends, and read again as it is once held."""
        if not lock:
            return self._s.get(ReleaseCapture, capture_id)
        return self._s.scalars(
            select(ReleaseCapture)
            .where(ReleaseCapture.id == capture_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one_or_none()

    def update(self, capture_id: uuid.UUID, **values: Any) -> None:
        self._s.execute(
            update(ReleaseCapture)
            .where(ReleaseCapture.id == capture_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        self._s.expire_all()

    def delete(self, capture_id: uuid.UUID) -> bool:
        # The capture's own row first: deleting it waits for a release being
        # made from it (which holds it), and then finds it gone. Its records
        # go with it (ON DELETE CASCADE), said here as well so a database
        # without foreign keys enforced is left with none.
        gone = self._s.execute(
            delete(ReleaseCapture).where(ReleaseCapture.id == capture_id)
        ).rowcount  # type: ignore[attr-defined]
        if not gone:
            return False
        self._s.execute(
            delete(ReleaseCaptureFile).where(
                ReleaseCaptureFile.capture_id == capture_id
            )
        )
        self._s.execute(
            delete(ReleaseCaptureRecord).where(
                ReleaseCaptureRecord.capture_id == capture_id
            )
        )
        return True

    def ids_before(self, when: datetime) -> list[uuid.UUID]:
        return list(
            self._s.scalars(
                select(ReleaseCapture.id).where(ReleaseCapture.created_at < when)
            )
        )

    # -- copying records -------------------------------------------------------

    def copy_collections(
        self, capture_id: uuid.UUID, dataset_ids: list[uuid.UUID]
    ) -> None:
        """The live records of these collections, as they are."""
        if not dataset_ids:
            return
        self._insert(
            select(*_row(capture_id, 0)).where(
                Record.deleted_at.is_(None), Record.dataset_id.in_(dataset_ids)
            )
        )

    def copy_ids(self, capture_id: uuid.UUID, ids: list[uuid.UUID]) -> None:
        """These live records (each id once), as they are."""
        for part in chunks(ids, _CHUNK):
            self._insert(
                select(*_row(capture_id, 0)).where(
                    Record.id.in_(part), Record.deleted_at.is_(None)
                )
            )

    def copy_query(self, capture_id: uuid.UUID, query: ResolvedQuery) -> None:
        """The records a query lists (`RecordRepository.list_keyset`'s set)."""
        self._insert(
            _base_query(self._s, query, self._pg)
            .with_entities(*_row(capture_id, 0))
            .statement
        )

    def copy_above(self, capture_id: uuid.UUID, depth: int) -> None:
        """Every record above the chosen ones (level 0), deleted or not, up to
        `depth` levels (`RecordService.ancestor_trails`' reach); each at minus
        its farthest distance from a chosen one, so a record always comes
        before those beneath it. A chosen record above another chosen one
        moves up the same way (the bundle walk puts it among the ancestors)."""
        far = self._above(capture_id, depth)
        self._insert_new(
            capture_id,
            select(*_row(capture_id, -far.c.d)).join(far, Record.id == far.c.id),
        )
        far = self._above(capture_id, depth)
        self._s.execute(
            update(ReleaseCaptureRecord)
            .where(
                ReleaseCaptureRecord.capture_id == capture_id,
                # A chosen record, or one beneath a chosen one (with
                # `below`), that is also above a chosen one goes as far up.
                ReleaseCaptureRecord.level > -far.c.d,
                ReleaseCaptureRecord.record_id == far.c.id,
            )
            .values(level=-far.c.d)
            .execution_options(synchronize_session=False)
        )

    def _above(self, capture_id: uuid.UUID, depth: int) -> Any:
        """(id, d): each record above the chosen ones and its farthest
        distance from one of them, at most `depth`."""
        seed = select(
            ReleaseCaptureRecord.parent_record_id.label("id"),
            literal(1, Integer()).label("depth"),
        ).where(
            ReleaseCaptureRecord.capture_id == capture_id,
            ReleaseCaptureRecord.level == 0,
            ReleaseCaptureRecord.parent_record_id.is_not(None),
        )
        up = seed.cte("up", recursive=True)
        parent = aliased(Record)
        up = up.union(
            select(parent.parent_record_id, up.c.depth + 1)
            .join(up, parent.id == up.c.id)
            .where(parent.parent_record_id.is_not(None), up.c.depth < depth)
        )
        return (
            select(up.c.id, func.max(up.c.depth).label("d"))
            .group_by(up.c.id)
            .subquery()
        )

    def copy_below(self, capture_id: uuid.UUID, depth: int) -> None:
        """Every live record beneath the chosen ones (level 0), up to `depth`
        levels down, at its distance from them."""
        seed = select(
            ReleaseCaptureRecord.record_id.label("id"),
            literal(0, Integer()).label("depth"),
        ).where(
            ReleaseCaptureRecord.capture_id == capture_id,
            ReleaseCaptureRecord.level == 0,
        )
        down = seed.cte("down", recursive=True)
        child = aliased(Record)
        down = down.union(
            select(child.id, down.c.depth + 1)
            .join(down, child.parent_record_id == down.c.id)
            .where(child.deleted_at.is_(None), down.c.depth < depth)
        )
        near = (
            select(down.c.id, func.min(down.c.depth).label("d"))
            .where(down.c.depth > 0)
            .group_by(down.c.id)
            .subquery()
        )
        self._insert_new(
            capture_id,
            select(*_row(capture_id, near.c.d)).join(near, Record.id == near.c.id),
        )

    def _insert_new(self, capture_id: uuid.UUID, chosen: Any) -> None:
        """`chosen`, leaving out records the capture already holds (an
        anti-join, which both databases answer from one pass)."""
        held = aliased(ReleaseCaptureRecord)
        self._insert(
            chosen.outerjoin(
                held,
                (held.capture_id == capture_id) & (held.record_id == Record.id),
            ).where(held.record_id.is_(None))
        )

    def _insert(self, chosen: Any) -> None:
        self._s.execute(
            insert(ReleaseCaptureRecord).from_select([c.key for c in _COPIED], chosen)
        )

    def copy_files(self, capture_id: uuid.UUID) -> None:
        """The files the copied records cite (their reference rows), each
        once: what clean-up keeps while the capture is open."""
        cited = (
            select(literal(capture_id, Uuid()), FileReference.sha256)
            .join(
                ReleaseCaptureRecord,
                (ReleaseCaptureRecord.record_id == FileReference.record_id)
                & (ReleaseCaptureRecord.capture_id == capture_id),
            )
            .distinct()
        )
        self._s.execute(
            insert(ReleaseCaptureFile).from_select(["capture_id", "sha256"], cited)
        )

    # -- reading it back -------------------------------------------------------

    def count(self, capture_id: uuid.UUID) -> int:
        return int(
            self._s.scalar(
                select(func.count()).where(
                    ReleaseCaptureRecord.capture_id == capture_id
                )
            )
            or 0
        )

    def schema_ids(self, capture_id: uuid.UUID) -> list[uuid.UUID]:
        return list(
            self._s.scalars(
                select(ReleaseCaptureRecord.schema_id)
                .where(ReleaseCaptureRecord.capture_id == capture_id)
                .distinct()
            )
        )

    def dataset_ids(self, capture_id: uuid.UUID) -> set[uuid.UUID]:
        return set(
            self._s.scalars(
                select(ReleaseCaptureRecord.dataset_id)
                .where(ReleaseCaptureRecord.capture_id == capture_id)
                .distinct()
            )
        )

    def page(
        self, capture_id: uuid.UUID, after: tuple[Any, ...] | None, limit: int
    ) -> list[ReleaseCaptureRecord]:
        """Up to `limit` records in the order a bundle reads them, strictly
        after the key `after` (level, created_at, record id) of the last one
        read."""
        q = select(ReleaseCaptureRecord).where(
            ReleaseCaptureRecord.capture_id == capture_id
        )
        if after is not None:
            q = q.where(tuple_(*_PAGE_KEY) > tuple_(*after))
        rows = list(self._s.scalars(q.order_by(*_PAGE_KEY).limit(limit)))
        for row in rows:
            self._s.expunge(row)
        return rows
