from __future__ import annotations

import io
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    ColumnElement,
    exists,
    false,
    insert,
    String,
    Table,
    and_,
    case,
    cast,
    bindparam,
    delete,
    func,
    null,
    update,
    not_,
    or_,
    select,
    text,
)
from sqlalchemy.orm import aliased, Session

from contextlib import contextmanager
from collections.abc import Callable, Iterable, Mapping
from typing import Iterator

from civex.db import newest_stamp
from civex.db.live_notes import note_change
from civex.db.models import (
    SyncOp,
    _STILL_WHOLE,
    AuditBatch,
    AuditLog,
    Dataset,
    Field,
    Record,
    RecordNote,
    Schema,
    SyncMeta,
)
from civex.domain.audit_diff import (
    SLIM,
    THINNED,
    TOMBSTONE_KEYS,
    identity,
    tombstone,
    written_form,
)
from civex.domain.hlc import tick as hlc_tick
from civex.domain.ids import row_id
from civex.domain.audit_filter import AuditFilter
from civex.domain.exceptions import ValidationError
from civex.domain.filters import FilterCondition, FilterGroup, FilterNode
from civex.repositories.local import _versions
from civex.repositories.local._dates import utc
from civex.domain.dtos import AuditBatchDTO, AuditEventDTO, AuditLogDTO
from civex.repositories.local._bucketing import day_bucket
from civex.repositories.local._ids import prefix_span
from civex.repositories.protocols import AuditEventRow


def _mentions(text: str):
    """Entries whose stored values name this id: a child's parent, a record's
    collection, a reference. Finds records since purged, which are no longer
    rows to list by id. A delta entry holds a changed value in `delta`."""
    return or_(
        cast(AuditLog.old_data, String).contains(text),
        cast(AuditLog.new_data, String).contains(text),
        cast(AuditLog.delta, String).contains(text),
    )


def _names_schema(text: str):
    """Snapshots whose `schema_id` is this schema: its records, fields, views."""
    needle = f'"schema_id": "{text}"'
    return or_(
        cast(AuditLog.old_data, String).contains(needle),
        cast(AuditLog.new_data, String).contains(needle),
    )


def _how():
    """How a change came about: on its own, or as part of what kind of batch."""
    kind = (
        select(AuditBatch.kind)
        .where(AuditBatch.id == AuditLog.batch_id)
        .correlate(AuditLog)
        .scalar_subquery()
    )
    return case((AuditLog.batch_id.is_(None), "single"), else_=kind)


def _now_is(state: str):
    """The record, collection, schema or field a change is about is live,
    deleted (restorable) or gone. Changes to anything else (a view) are none of
    these, so a filter on it leaves them out."""
    parts = []
    for entity_type, table in (
        ("record", Record),
        ("dataset", Dataset),
        ("schema", Schema),
        ("field", Field),
    ):
        about = AuditLog.entity_type == entity_type
        # Correlated EXISTS, not `IN (SELECT ...)`: the planner turns it into a
        # probe of the table's key whatever the statistics say. `IN` with stale
        # statistics (just after a bulk delete) was planned as a scan of the
        # subquery per history row, minutes on a large log.
        test: ColumnElement[bool]
        if state == "live":
            test = exists().where(
                table.id == AuditLog.entity_id, table.deleted_at.is_(None)
            )
        elif state == "deleted":
            test = exists().where(
                table.id == AuditLog.entity_id, table.deleted_at.is_not(None)
            )
        else:
            test = ~exists().where(table.id == AuditLog.entity_id)
        parts.append(and_(about, test))
    return or_(*parts)


def _is_in(column, op: str, value: Any):
    """eq / ne / in over one column, as the filter builder offers them."""
    match op:
        case "eq":
            return column == value
        case "ne":
            return column != value
        case "in":
            return column.in_(value)
    raise ValidationError(f"Unsupported operator '{op}'")


def _scoped(op: str, values: list, one):
    """A condition built per value (`one(value)`), for the fields whose test is
    not one column: in any of them (eq/in), or in none (ne)."""
    found = or_(*[one(v) for v in values])
    return not_(found) if op == "ne" else found


def _condition(leaf: FilterCondition):
    field, op, value = leaf.field, leaf.op, leaf.value
    match field:
        case "when":
            return _is_when(op, utc(value))
        case "kind":
            return _is_in(AuditLog.entity_type, op, value)
        case "change":
            return _is_in(AuditLog.action, op, value)
        case "how":
            return _is_in(_how(), op, value)
        case "collection":
            # Values are collection ids by now: AuditService turns the names a
            # person picks into ids, so a rename can't lose their history.
            return _scoped(
                op,
                value if isinstance(value, list) else [value],
                lambda cid: or_(
                    AuditLog.entity_id == uuid.UUID(str(cid)), _mentions(str(cid))
                ),
            )
        case "schema":
            # Values are schema ids by now (AuditService resolves the names). A
            # record, a field and a view each carry their schema's id; the
            # schema's own entries are found by their own id.
            return _scoped(
                op,
                value if isinstance(value, list) else [value],
                lambda sid: or_(
                    AuditLog.entity_id == uuid.UUID(str(sid)),
                    _names_schema(str(sid)),
                ),
            )
        case "under":
            # The value is the record's id followed by every record beneath it,
            # resolved by AuditService.
            ids = [uuid.UUID(str(v)) for v in value]
            return or_(AuditLog.entity_id.in_(ids), _mentions(str(ids[0])))
        case "now":
            return _scoped(op, value if isinstance(value, list) else [value], _now_is)
    raise ValidationError(f"Unknown history field '{field}'")


def _is_when(op: str, when: datetime):
    match op:
        case "gt":
            return AuditLog.timestamp > when
        case "gte":
            return AuditLog.timestamp >= when
        case "lt":
            return AuditLog.timestamp < when
        case "lte":
            return AuditLog.timestamp <= when
    raise ValidationError(f"Unsupported operator '{op}'")


def _tree(node: FilterNode):
    if isinstance(node, FilterGroup):
        parts = [_tree(c) for c in node.conditions]
        return and_(*parts) if node.op == "and" else or_(*parts)
    return _condition(node)


# How many ids one query is asked about (SQLite caps the variables in one).
# The same text as the WHERE of `ix_audit_log_unsettled` (db/models.py), so the
# database can see that the index covers a query (SQLite only recognises a
# partial index whose condition is written out in the query, not bound).
UNSETTLED = text("audit_log.apply_state NOT IN ('applied', 'superseded')")

_ID_CHUNK = 500
_AUDIT_TABLE: Table = AuditLog.__table__  # type: ignore[assignment]
# History entries written to the database in one statement.
_LOG_CHUNK = 2000
# An entry of a record that took it from one collection to another.
_MOVED = and_(
    AuditLog.entity_type == "record",
    or_(
        AuditLog.delta[("dataset_id", "before")].as_string().is_not(None),
        func.coalesce(
            AuditLog.old_data["dataset_id"].as_string()
            != AuditLog.new_data["dataset_id"].as_string(),
            false(),
        ),
    ),
)


def _unsent(entry: Any) -> Any:
    """Waiting to be sent, or (the authority's own) to be numbered."""
    return and_(entry.hub_seq.is_(None), entry.sync_state == "pending")


_COPY_CHUNK = 20000
_COPY_COLUMNS = (
    "id",
    "action",
    "entity_type",
    "entity_id",
    "old_data",
    "new_data",
    "delta",
    "format",
    "op_id",
    "timestamp",
    "batch_id",
    "actor",
    "device_id",
    "hlc",
    "base_seq",
)
_COPY_JSON = frozenset({"old_data", "new_data", "delta"})


_COPY_ESCAPES = str.maketrans({"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"})


def _copy_json(value: Any) -> str:
    """A stored document as COPY text (None is the JSON null, as an insert
    stores it)."""
    return json.dumps(value, default=str).translate(_COPY_ESCAPES)


def _copy_value(column: str, value: Any) -> str:
    """One value as a line of COPY text takes it: NULL as \\N, a stored
    document as JSON (None is the JSON null, as an insert stores it), a tab, a
    newline or a backslash escaped."""
    if column in _COPY_JSON:
        text_ = json.dumps(value, default=str)
    elif value is None:
        return "\\N"
    elif isinstance(value, datetime):
        text_ = value.isoformat()
    else:
        text_ = str(value)
    return text_.translate(_COPY_ESCAPES)


_Bases = Callable[[uuid.UUID], int]


def _slim(action: str, entity_type: str) -> bool:
    """Whether `written_form` keeps only identity (a record's delete)."""
    return action == "delete" and entity_type == "record"


class LocalAuditRepository:
    def __init__(
        self,
        session: Session,
        actor: str | None = None,
        device_id: uuid.UUID | None = None,
        follows: Callable[[], bool] = lambda: False,
    ) -> None:
        self._s = session
        # Whether this copy follows an authority, which then says what a
        # purge took (`forget_records_in`).
        self._follows = follows
        # What a purge about to be logged had not seen (`_kept_for`).
        self._unseen: dict[uuid.UUID, int] = {}
        # Who is writing: stamped on every entry made through this repository.
        self._actor = actor
        # Which device, once this project syncs: stamped with a clock value that
        # sorts in causal order (see domain/hlc).
        self._device_id = device_id
        self._last_hlc: str | None = None
        # The batch the next writes belong to. A batch opened with `batch()` is
        # only created once something is written into it, so one that turns out
        # to touch nothing leaves no trace.
        self._batch_id: uuid.UUID | None = None
        # The action being recorded (`operation`), shared by its entries.
        self._op_id: uuid.UUID | None = None
        self._batch_spec: tuple[str, str | None, str | None] | None = None

    # ------------------------------------------------------------------
    # Batches
    # ------------------------------------------------------------------

    @contextmanager
    def operation(self) -> Iterator[None]:
        """Everything logged inside is one action: an authority takes all of
        it or none (a field renamed with the templates it rewrote). Inside
        another operation it joins that one. Unlike a batch, which is how
        history shows a bulk change, this is about what may not be split."""
        if self._op_id is not None:
            yield
            return
        self._op_id = uuid.uuid4()
        try:
            yield
        finally:
            self._op_id = None

    @contextmanager
    def batch(
        self, kind: str, label: str | None = None, ref: str | None = None
    ) -> Iterator[None]:
        """Everything logged inside belongs to one batch. Inside another batch
        (or one joined with `join_batch`) it simply joins that one, so a
        workflow run that deletes a tree is still the run's one event."""
        if self._batch_id is not None or self._batch_spec is not None:
            yield
            return
        self._batch_spec = (kind, label, ref)
        try:
            yield
        finally:
            self._batch_spec = None
            self._batch_id = None

    def open_batch(
        self, kind: str, label: str | None = None, ref: str | None = None
    ) -> AuditBatchDTO:
        """Create a batch now, for a caller that does its work over several
        requests (a browser import) and sends the id with each."""
        row = AuditBatch(
            kind=kind, label=label, ref=ref, created_at=datetime.now(timezone.utc)
        )
        self._s.add(row)
        self._s.flush()
        return _batch_dto(row)

    def join_batch(self, batch_id: uuid.UUID) -> bool:
        """Log everything that follows into an existing batch. False, and
        nothing changes, if there is no such batch."""
        if self._s.get(AuditBatch, batch_id) is None:
            return False
        self._batch_id = batch_id
        return True

    def get_batch(self, batch_id: uuid.UUID) -> AuditBatchDTO | None:
        row = self._s.get(AuditBatch, batch_id)
        return _batch_dto(row) if row else None

    def batch_by_ref(self, kind: str, ref: str) -> AuditBatchDTO | None:
        """The batch a thing started (`ref`: a workflow run's id), if it wrote."""
        row = (
            self._s.query(AuditBatch)
            .filter(AuditBatch.kind == kind, AuditBatch.ref == ref)
            .order_by(AuditBatch.created_at.desc())
            .first()
        )
        return _batch_dto(row) if row else None

    def batches_by_refs(self, kind: str, refs: list[str]) -> list[AuditBatchDTO]:
        """The batches these things started (`refs`: workflow run ids), oldest
        first, a chunk of refs per query."""
        rows: list[AuditBatch] = []
        for i in range(0, len(refs), _ID_CHUNK):
            rows += (
                self._s.query(AuditBatch)
                .filter(
                    AuditBatch.kind == kind, AuditBatch.ref.in_(refs[i : i + _ID_CHUNK])
                )
                .all()
            )
        rows.sort(key=lambda r: (r.created_at, str(r.id)))
        return [_batch_dto(r) for r in rows]

    def records_changed(
        self, batch_ids: list[uuid.UUID]
    ) -> set[tuple[uuid.UUID, uuid.UUID]]:
        """(batch id, record id) of every record these batches changed, a
        chunk of batches per query."""
        out: set[tuple[uuid.UUID, uuid.UUID]] = set()
        for i in range(0, len(batch_ids), _ID_CHUNK):
            rows = (
                self._s.query(AuditLog.batch_id, AuditLog.entity_id)
                .filter(
                    AuditLog.batch_id.in_(batch_ids[i : i + _ID_CHUNK]),
                    AuditLog.entity_type == "record",
                )
                .distinct()
                .all()
            )
            out.update((b, e) for b, e in rows if b is not None)
        return out

    def record_counts(
        self, batch_ids: list[uuid.UUID]
    ) -> list[tuple[str | None, str, int]]:
        """How many record entries these batches hold, by the record's kind
        (None: the record is gone for good) and action, a chunk of batches per
        query."""
        totals: dict[tuple[str | None, str], int] = {}
        for i in range(0, len(batch_ids), _ID_CHUNK):
            rows = (
                self._s.query(Schema.name, AuditLog.action, func.count(AuditLog.id))
                .select_from(AuditLog)
                .outerjoin(Record, Record.id == AuditLog.entity_id)
                .outerjoin(Schema, Schema.id == Record.schema_id)
                .filter(
                    AuditLog.batch_id.in_(batch_ids[i : i + _ID_CHUNK]),
                    AuditLog.entity_type == "record",
                )
                .group_by(Schema.name, AuditLog.action)
                .all()
            )
            for name, action, n in rows:
                totals[(name, action)] = totals.get((name, action), 0) + n
        return [(k, a, n) for (k, a), n in totals.items()]

    def batch_entries(
        self, batch_id: uuid.UUID
    ) -> list[tuple[uuid.UUID, str, str, uuid.UUID]]:
        """(id, entity type, action, entity id) of every entry in a batch, in
        the order of `batch_entry_ids`: the columns only, never the stored
        copies, so a batch of tens of thousands is a few megabytes."""
        return [
            (i, t, a, e)
            for i, t, a, e in self._s.query(
                AuditLog.id, AuditLog.entity_type, AuditLog.action, AuditLog.entity_id
            )
            .filter(AuditLog.batch_id == batch_id)
            .order_by(
                AuditLog.local_seq.desc().nullslast(),
                AuditLog.timestamp.desc(),
                AuditLog.id,
            )
        ]

    def entries_after(
        self, anchor_id: uuid.UUID, f: AuditFilter
    ) -> tuple[list[tuple[uuid.UUID, str, str, uuid.UUID]], list[tuple[str, str, int]]]:
        """What was written after one entry (not it), narrowed by `f`: the
        record changes as `batch_entries` gives them, newest first, columns
        only; and, for everything else, how many there are by (entity type,
        action). Newer is by write order here, falling back to the time for
        an entry written before write order was kept."""
        anchor = self._s.get(AuditLog, anchor_id)
        if anchor is None:
            return [], []
        q = self._audit_query(f)
        if anchor.local_seq is not None:
            q = q.filter(AuditLog.local_seq > anchor.local_seq)
        else:
            q = q.filter(
                or_(
                    AuditLog.local_seq.is_not(None),
                    AuditLog.timestamp > anchor.timestamp,
                )
            )
        records = [
            (i, t, a, e)
            for i, t, a, e in q.filter(AuditLog.entity_type == "record")
            .with_entities(
                AuditLog.id, AuditLog.entity_type, AuditLog.action, AuditLog.entity_id
            )
            .order_by(
                AuditLog.local_seq.desc().nullslast(),
                AuditLog.timestamp.desc(),
                AuditLog.id,
            )
        ]
        others = [
            (t, a, n)
            for t, a, n in q.filter(AuditLog.entity_type != "record")
            .with_entities(AuditLog.entity_type, AuditLog.action, func.count())
            .group_by(AuditLog.entity_type, AuditLog.action)
            .order_by(AuditLog.entity_type, AuditLog.action)
        ]
        return records, others

    def deletes_since_restore(
        self, entity_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, set[uuid.UUID]]:
        """For each record, the ids of its delete entries newer than its latest
        restore entry (all of them when it was never restored): two queries
        per chunk of ids, columns only."""
        out: dict[uuid.UUID, set[uuid.UUID]] = {}
        ids = list(dict.fromkeys(entity_ids))
        for at in range(0, len(ids), 5000):
            chunk = ids[at : at + 5000]
            restored = dict(
                self._s.query(AuditLog.entity_id, func.max(AuditLog.timestamp))
                .filter(
                    AuditLog.entity_type == "record",
                    AuditLog.action == "restore",
                    AuditLog.entity_id.in_(chunk),
                )
                .group_by(AuditLog.entity_id)
                .all()
            )
            for entry_id, entity_id, stamp in self._s.query(
                AuditLog.id, AuditLog.entity_id, AuditLog.timestamp
            ).filter(
                AuditLog.entity_type == "record",
                AuditLog.action == "delete",
                AuditLog.entity_id.in_(chunk),
            ):
                back = restored.get(entity_id)
                if back is None or utc(stamp) > utc(back):
                    out.setdefault(entity_id, set()).add(entry_id)
        return out

    def batch_entry_ids(self, batch_id: uuid.UUID) -> list[uuid.UUID]:
        """The ids of every entry in a batch, newest first (ties by id), in one
        query however many there are."""
        return [
            r[0]
            for r in self._s.query(AuditLog.id)
            .filter(AuditLog.batch_id == batch_id)
            .order_by(
                AuditLog.local_seq.desc().nullslast(),
                AuditLog.timestamp.desc(),
                AuditLog.id,
            )
            .all()
        ]

    def get_audit_many(self, ids: list[uuid.UUID]) -> list[AuditLogDTO]:
        """These entries (those that exist), in no particular order: one query
        per chunk of ids."""
        return [
            _audit_dto(r)
            for start in range(0, len(ids), _ID_CHUNK)
            for r in self._s.query(AuditLog).filter(
                AuditLog.id.in_(ids[start : start + _ID_CHUNK])
            )
        ]

    def _next_hlc(self) -> str | None:
        """The clock stamp for the next entry: None until this project syncs."""
        if self._device_id is None:
            return None
        if self._last_hlc is None:
            self._last_hlc = newest_stamp.newest(self._s)
        wall_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        self._last_hlc = hlc_tick(self._last_hlc, wall_ms)
        newest_stamp.note(self._s, self._last_hlc)
        return self._last_hlc

    def _base_seqs(self, action: str, entity_type: str) -> _Bases | None:
        """How far into the authority's feed this copy had applied everything
        about a thing, for the changes that carry it (`SyncEntry.base_seq`: a
        record's delete, any create or purge): its cursor, lowered below a change to the
        thing it holds but has not applied. The authority refuses the change
        when anyone else changed the thing after it (a create: when they deleted
        it for good, `SyncRepository.purged_after`). What takes others with it
        is held to a change to any of them. 0 when this copy follows none."""
        if action not in ("purge", "create") and not _slim(action, entity_type):
            return None
        cursor = self._s.scalar(select(SyncMeta.cursor).where(SyncMeta.id == 1)) or 0
        # (As the index of the unsettled says it, and not grouped, or the whole
        # numbered history is read for each thing deleted.)
        waiting = self._s.execute(
            select(AuditLog.entity_id, AuditLog.hub_seq).where(
                AuditLog.hub_seq.is_not(None), UNSETTLED
            )
        )
        below: dict[uuid.UUID, int] = {}
        for thing, seq in waiting:
            before = (seq or 1) - 1
            below[thing] = min(below.get(thing, before), before)
        if action == "purge" and entity_type != "record" and below:
            cursor = min(cursor, *below.values())

        def base(thing: uuid.UUID) -> int:
            # (What a purge erased is that purge's to own up to, and not a
            # later change's: another's purge, applied here, logs none.)
            erased = self._unseen.pop(thing, cursor)
            if action != "purge":
                erased = cursor
            return max(min(cursor, below.get(thing, cursor), erased), 0)

        return base

    def _current_batch(self) -> uuid.UUID | None:
        if self._batch_id is None and self._batch_spec is not None:
            kind, label, ref = self._batch_spec
            self._batch_id = self.open_batch(kind, label, ref).id
        return self._batch_id

    # ------------------------------------------------------------------
    # Write-side (satisfies AuditRepository protocol — called by services)
    # ------------------------------------------------------------------

    def log_change(
        self,
        action: str,
        entity_type: str,
        entity_id: uuid.UUID,
        old_data: dict[str, Any] | None,
        new_data: dict[str, Any] | None,
        timestamp: datetime | None = None,
        op: uuid.UUID | None = None,
        applied: bool = True,
    ) -> None:
        """`applied`: False for a change only asked of the authority, made here
        once it takes it (one sent again after a refusal).

        `op` names the action it belongs to, when the caller groups entries
        itself (a delete of several record trees, one action per tree); else the
        enclosing `operation`, if any.

        `timestamp` is when it happened, now unless the caller says: a delete
        passes the moment it stamps what it deletes with, so the entry and the
        stamp are one instant and every device that applies the entry stamps
        exactly the same."""
        note_change(self._s, entity_type, entity_id, old_data, new_data)
        old_data, new_data, delta, form = written_form(
            action, entity_type, old_data, new_data
        )
        base = self._base_seqs(action, entity_type)
        self._s.add(
            AuditLog(
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                old_data=old_data,
                new_data=new_data,
                delta=delta,
                format=form,
                op_id=op or self._op_id,
                timestamp=timestamp or datetime.now(timezone.utc),
                batch_id=self._current_batch(),
                actor=self._actor,
                device_id=self._device_id,
                hlc=self._next_hlc(),
                base_seq=base(entity_id) if base else None,
                apply_state="applied" if applied else "held",
            )
        )

    def log_changes(
        self,
        action: str,
        entity_type: str,
        changes: Iterable[
            tuple[uuid.UUID, dict[str, Any] | None, dict[str, Any] | None]
        ],
        timestamp: datetime | None = None,
        op: uuid.UUID | None = None,
        ops: Mapping[uuid.UUID, uuid.UUID] | None = None,
    ) -> int:
        """`log_change` for many things at once: the same entry each (stored
        form, batch, actor, device, op, a clock stamp in turn), in the order
        given, so what must come first is written first; a statement per
        chunk instead of one per entry. `ops` gives the action of particular
        things (a tree deleted together); the rest take `op`, else the
        enclosing `operation`."""
        # Entries are numbered in the order they are written: anything the
        # session holds (a `log_change` before this call) goes first.
        self._s.flush()
        when = timestamp or datetime.now(timezone.utc)
        batch_id = self._current_batch()
        op_id = op or self._op_id
        copy = self._s.get_bind().dialect.name == "postgresql"
        if copy:
            return self._copy_changes(
                action, entity_type, changes, when, batch_id, op_id, ops
            )
        total = 0
        rows: list[dict[str, Any]] = []
        base = self._base_seqs(action, entity_type)
        for entity_id, old_data, new_data in changes:
            note_change(self._s, entity_type, entity_id, old_data, new_data)
            old_data, new_data, delta, form = written_form(
                action, entity_type, old_data, new_data
            )
            rows.append(
                {
                    "id": row_id(),
                    "action": action,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "old_data": old_data,
                    "new_data": new_data,
                    "delta": delta,
                    "format": form,
                    "op_id": (ops.get(entity_id) if ops else None) or op_id,
                    "timestamp": when,
                    "batch_id": batch_id,
                    "actor": self._actor,
                    "device_id": self._device_id,
                    "hlc": self._next_hlc(),
                    "base_seq": base(entity_id) if base else None,
                }
            )
            total += 1
            if len(rows) >= _LOG_CHUNK:
                self._s.execute(insert(_AUDIT_TABLE), rows)
                rows.clear()
        if rows:
            self._s.execute(insert(_AUDIT_TABLE), rows)
        return total

    def _copy_changes(
        self,
        action: str,
        entity_type: str,
        changes: Iterable[
            tuple[uuid.UUID, dict[str, Any] | None, dict[str, Any] | None]
        ],
        when: datetime,
        batch_id: uuid.UUID | None,
        op_id: uuid.UUID | None,
        ops: Mapping[uuid.UUID, uuid.UUID] | None,
    ) -> int:
        """`log_changes` on PostgreSQL: each entry is made straight into a line
        of COPY text (the parts every entry shares are escaped once) and the
        lines go in a chunk at a time: the fastest way in, several times a
        multi-row INSERT's rate. Same rows, same defaults (every column left
        out has one), in the transaction the session is in."""
        fixed = {
            name: _copy_value(name, value)
            for name, value in (
                ("action", action),
                ("entity_type", entity_type),
                ("timestamp", when),
                ("batch_id", batch_id),
                ("actor", self._actor),
                ("device_id", self._device_id),
            )
        }
        shared_op = _copy_value("op_id", op_id)
        base = self._base_seqs(action, entity_type)
        head = f"{fixed['action']}\t{fixed['entity_type']}\t"
        tail = (
            f"\t{fixed['timestamp']}\t{fixed['batch_id']}\t{fixed['actor']}\t"
            f"{fixed['device_id']}\t"
        )
        total = 0
        lines: list[str] = []
        for entity_id, old_data, new_data in changes:
            note_change(self._s, entity_type, entity_id, old_data, new_data)
            old_data, new_data, delta, form = written_form(
                action, entity_type, old_data, new_data
            )
            op_text = (
                _copy_value("op_id", ops[entity_id])
                if ops and entity_id in ops
                else shared_op
            )
            hlc = _copy_value("hlc", self._next_hlc())
            seen = _copy_value("base_seq", base(entity_id) if base else None)
            lines.append(
                f"{row_id()}\t{head}{entity_id}\t{_copy_json(old_data)}\t"
                f"{_copy_json(new_data)}\t{_copy_json(delta)}\t{form}\t{op_text}"
                f"{tail}{hlc}\t{seen}\n"
            )
            total += 1
            if len(lines) >= _COPY_CHUNK:
                self._copy(lines)
                lines.clear()
        if lines:
            self._copy(lines)
        return total

    def _copy(self, lines: list[str]) -> None:
        """Send these lines of COPY text (columns in `_COPY_COLUMNS` order)."""
        sql = f"COPY {AuditLog.__tablename__} ({', '.join(_COPY_COLUMNS)}) FROM STDIN"
        cursor = self._s.connection().connection.cursor()
        try:
            if hasattr(cursor, "copy_expert"):  # psycopg 2
                cursor.copy_expert(sql, io.StringIO("".join(lines)))
            else:  # psycopg 3
                with cursor.copy(sql) as copy:
                    copy.write("".join(lines))
        finally:
            cursor.close()

    def event_counts_by_period(
        self,
        start: datetime | None,
        end: datetime | None,
        entity_type: str | None = None,
        action: str | None = None,
    ) -> list[AuditEventRow]:
        """Audit entries per day, broken out by action and entity_type --
        backs the activity-over-time widget. `entity_type`/`action` narrow
        to a single value each; the breakdown itself is never collapsed."""
        day = day_bucket(AuditLog.timestamp)
        q = self._s.query(
            day, AuditLog.action, AuditLog.entity_type, func.count(AuditLog.id)
        )
        if start is not None:
            q = q.filter(AuditLog.timestamp >= start)
        if end is not None:
            q = q.filter(AuditLog.timestamp < end)
        if entity_type is not None:
            q = q.filter(AuditLog.entity_type == entity_type)
        if action is not None:
            q = q.filter(AuditLog.action == action)
        rows = (
            q.group_by(day, AuditLog.action, AuditLog.entity_type).order_by(day).all()
        )
        return [
            (d, action, entity_type, count) for d, action, entity_type, count in rows
        ]

    def get_audit(self, audit_id: uuid.UUID) -> AuditLogDTO | None:
        row = self._s.get(AuditLog, audit_id)
        return _audit_dto(row) if row else None

    def find_audit(self, prefix: str) -> list[AuditLogDTO]:
        """Entries whose id starts with `prefix`, at most two: enough to tell
        none, one and ambiguous apart."""
        span = prefix_span(prefix)
        if span is None:
            return []
        rows = self._s.query(AuditLog).filter(AuditLog.id.between(*span)).limit(2)
        return [_audit_dto(r) for r in rows]

    def list_audit(
        self,
        limit: int = 50,
        offset: int = 0,
        sort: str | None = None,
        **filters: Any,
    ) -> list[AuditLogDTO]:
        """Entries matching `AuditFilter(**filters)`, newest first unless `sort`
        (`timestamp` or `action`, then `:asc` / `:desc`) says otherwise."""
        q = self._audit_query(AuditFilter(**filters))
        name, _, direction = (sort or "").partition(":")
        col = {"timestamp": AuditLog.timestamp, "action": AuditLog.action}.get(name)
        terms = [] if col is None else [col.asc() if direction == "asc" else col.desc()]
        return [
            _audit_dto(r)
            for r in q.order_by(*terms, AuditLog.timestamp.desc())
            .offset(offset)
            .limit(limit)
            .all()
        ]

    def count_audit(self, **filters: Any) -> int:
        return self._audit_query(AuditFilter(**filters)).count()

    def list_events(
        self,
        f: AuditFilter,
        limit: int = 25,
        offset: int = 0,
        newest_first: bool = True,
    ) -> tuple[list[AuditEventDTO], int]:
        """History as events: a batch is one event however many entries it
        holds, any other entry is its own. Filters match entries; an event is
        listed when any of its entries match, with how many did."""
        base = self._audit_query(f)
        group = func.coalesce(AuditLog.batch_id, AuditLog.id)
        latest = func.max(AuditLog.timestamp)
        unfiltered = base.whereclause is None
        if unfiltered:
            # Entries outside a batch, plus the batches holding any: two index
            # counts, not a pass over every entry grouping them.
            singles = (
                self._s.query(func.count())
                .select_from(AuditLog)
                .filter(AuditLog.batch_id.is_(None))
                .scalar()
            )
            held = (
                self._s.query(func.count())
                .select_from(AuditBatch)
                .filter(exists().where(AuditLog.batch_id == AuditBatch.id))
                .scalar()
            )
            total = (singles or 0) + (held or 0)
        else:
            total = base.with_entities(func.count(func.distinct(group))).scalar() or 0
        if newest_first:
            rows = self._newest_events(base, offset, limit)
        else:
            rows = (
                base.with_entities(group, latest, func.count(AuditLog.id))
                .group_by(group)
                .order_by(latest.asc(), group)
                .offset(offset)
                .limit(limit)
                .all()
            )
        keys = [r[0] for r in rows]
        batches = {
            b.id: _batch_dto(b)
            for b in self._s.query(AuditBatch).filter(AuditBatch.id.in_(keys))
        }
        entries = {
            e.id: _audit_dto(e)
            for e in self._s.query(AuditLog).filter(
                AuditLog.id.in_([k for k in keys if k not in batches])
            )
        }
        parts = self._parts(base, list(batches))
        done = self._already_done(base, keys)
        counts = {key: n for key, _, n in rows}
        for key in batches:
            if key in done:
                counts[key] -= done[key]["count"]
                _take_off(parts.get(key, []), done[key]["count"])
        # A batch is made in one go by one person: any of its entries' actors.
        batch_actor: dict[uuid.UUID | None, tuple[str | None, str | None]] = {}
        if batches:
            for bid, who, via in (
                self._s.query(
                    AuditLog.batch_id,
                    func.min(AuditLog.actor),
                    func.min(AuditLog.device),
                )
                .filter(AuditLog.batch_id.in_(list(batches)))
                .group_by(AuditLog.batch_id)
            ):
                batch_actor[bid] = (who, via)
        events = [
            AuditEventDTO(
                id=key,
                timestamp=ts,
                count=counts[key],
                entry=entries.get(key),
                batch=batches.get(key),
                parts=parts.get(key, []),
                actor=(
                    entries[key].actor
                    if key in entries
                    else batch_actor.get(key, (None, None))[0]
                ),
                device=(
                    entries[key].device
                    if key in entries
                    else batch_actor.get(key, (None, None))[1]
                ),
                already_done=done.get(key),
            )
            for key, ts, n in rows
        ]
        return events, total

    # How many entries one step of `_newest_events` reads.
    _EVENT_STEP = 2000

    def _newest_events(
        self, base, offset: int, limit: int
    ) -> list[tuple[uuid.UUID, Any, int]]:
        """The page of events, newest first: (event id, its latest entry's
        time, matching entries), ordered by that time, then id, as grouping
        every entry would order them. It walks the entries newest first along
        the time index and stops once the page's last event is known (and any
        event tied with it on time), so a page costs the entries it shows, not
        the whole history. Entries of a batch already met are skipped."""
        want = offset + limit
        latest: dict[uuid.UUID, Any] = {}
        batches: set[uuid.UUID] = set()
        boundary = None
        after: tuple[Any, uuid.UUID] | None = None
        while True:
            q = base.with_entities(
                AuditLog.timestamp, AuditLog.id, AuditLog.batch_id
            ).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
            if after is not None:
                ts, eid = after
                q = q.filter(
                    or_(
                        AuditLog.timestamp < ts,
                        and_(AuditLog.timestamp == ts, AuditLog.id < eid),
                    )
                )
            if boundary is not None:
                q = q.filter(AuditLog.timestamp >= boundary)
            if batches:
                q = q.filter(
                    or_(
                        AuditLog.batch_id.is_(None),
                        AuditLog.batch_id.not_in(list(batches)),
                    )
                )
            step = q.limit(self._EVENT_STEP).all()
            for ts, eid, bid in step:
                key = bid or eid
                if key not in latest:
                    latest[key] = ts
                    if bid is not None:
                        batches.add(bid)
                    if boundary is None and len(latest) >= want:
                        boundary = ts
            if len(step) < self._EVENT_STEP:
                break
            after = (step[-1][0], step[-1][1])
        page = sorted(latest.items(), key=lambda kv: (-_stamp(kv[1]), kv[0]))
        page = page[offset:want]
        counts = {key: 1 for key, _ in page}
        in_batches = [key for key, _ in page if key in batches]
        if in_batches:
            for bid, n in (
                base.filter(AuditLog.batch_id.in_(in_batches))
                .with_entities(AuditLog.batch_id, func.count(AuditLog.id))
                .group_by(AuditLog.batch_id)
            ):
                counts[bid] = n
        return [(key, ts, counts[key]) for key, ts in page]

    # ------------------------------------------------------------------
    # Forgetting records that were permanently deleted
    # ------------------------------------------------------------------

    def _holds_values(self) -> list:
        """An entry that is not a tombstone: it is still a record's history."""
        marker = '"tombstone": true'
        return [
            not_(func.coalesce(cast(AuditLog.old_data, String), "").contains(marker)),
            not_(func.coalesce(cast(AuditLog.new_data, String), "").contains(marker)),
        ]

    def _is_tombstone(self):
        marker = '"tombstone": true'
        return or_(
            func.coalesce(cast(AuditLog.old_data, String), "").contains(marker),
            func.coalesce(cast(AuditLog.new_data, String), "").contains(marker),
        )

    def _forget(self, *conditions) -> int:
        """Delete every record entry matching `conditions` that is not a
        tombstone, then any batch left with nothing in it. The notes left on
        those records go with them, and so does every entry about the notes.

        The record's tombstone tells every device that may read the collection
        it was last in. One that may read only a collection it left earlier is
        told by the move alone (which holds no value): one still to be sent or
        numbered stays, and one forgotten raises the feed's floor, so a device
        that had not read it copies the project again."""
        _versions.fold(self._s)
        records = select(AuditLog.entity_id).where(
            AuditLog.entity_type == "record", *conditions
        )
        self._s.execute(
            delete(AuditLog)
            .where(
                AuditLog.entity_type == "note",
                AuditLog.entity_id.in_(
                    select(RecordNote.id).where(RecordNote.record_id.in_(records))
                ),
            )
            .execution_options(synchronize_session=False)
        )
        self._raise_floor(
            self._s.scalar(
                select(func.max(AuditLog.hub_seq)).where(_MOVED, *conditions)
            )
        )
        entries = self._s.execute(
            delete(AuditLog)
            .where(
                AuditLog.entity_type == "record",
                *self._holds_values(),
                not_(self._move_to_send()),
                *conditions,
            )
            .execution_options(synchronize_session=False)
        ).rowcount  # type: ignore[attr-defined]
        if entries:
            self._drop_empty_batches()
        self._s.expire_all()
        return entries or 0

    @staticmethod
    def _move_to_send():
        """A move no other copy has heard of, of a record they may hold."""
        made = aliased(AuditLog)
        return and_(
            _MOVED,
            _unsent(AuditLog),
            ~select(made.id)
            .where(
                made.entity_id == AuditLog.entity_id,
                made.action == "create",
                _unsent(made),
            )
            .exists(),
        )

    def _drop_empty_batches(self) -> int:
        # NOT EXISTS, never NOT IN (SELECT ...): PostgreSQL can't turn NOT IN
        # into an anti-join, and past `work_mem` it rescans the subquery for
        # every row (`tests/test_db_limits.py`).
        used = select(AuditLog.id).where(AuditLog.batch_id == AuditBatch.id)
        return (
            self._s.execute(
                delete(AuditBatch)
                .where(~used.exists())
                .execution_options(synchronize_session=False)
            ).rowcount  # type: ignore[attr-defined]
            or 0
        )

    def forget_records(self, ids: list[uuid.UUID]) -> int:
        """Delete every entry about these records: all the history there is of
        them, once they are permanently deleted. The caller then logs a
        tombstone for each (a `purge` entry holding only who they were)."""
        gone = 0
        for start in range(0, len(ids), 500):
            these = ids[start : start + 500]
            self._unseen.update(self._kept_for(these))
            gone += self._forget(AuditLog.entity_id.in_(these))
        return gone

    def _kept_for(self, records: Any) -> dict[uuid.UUID, int]:
        """How far this copy had applied everything about each of these records
        and the notes on it, where a change is kept here and not applied. Asked
        before their history goes: the purge logged after says what it had not
        seen (`_base_seqs`), and by then nothing here is left to tell."""
        waits = (AuditLog.hub_seq.is_not(None), UNSETTLED)
        rows = [
            *self._s.execute(
                select(AuditLog.entity_id, AuditLog.hub_seq).where(
                    *waits, AuditLog.entity_id.in_(records)
                )
            ),
            *self._s.execute(
                select(RecordNote.record_id, AuditLog.hub_seq)
                .join(AuditLog, AuditLog.entity_id == RecordNote.id)
                .where(*waits, RecordNote.record_id.in_(records))
            ),
        ]
        out: dict[uuid.UUID, int] = {}
        for record, seq in rows:
            out[record] = min(out.get(record, seq), seq - 1)
        return out

    def forget_records_in(
        self,
        *,
        dataset_id: uuid.UUID | None = None,
        schema_id: uuid.UUID | None = None,
        elsewhere: bool = False,
    ) -> int:
        """Delete the history of the records in this collection (or of this
        kind) now, as it is permanently deleted and they go with it: the
        records it holds, by id, never one that was there once and has moved
        on (its history is a live record's). Each leaves its own tombstone, so
        every copy is told what went, whatever it holds itself; a copy that
        follows an authority leaves that to it. Call before the records go, and
        log the collection's or kind's own purge after.

        `elsewhere`: the purge was made on another copy, and this one applies
        it. It leaves no tombstone (the feed brings them), and what this one
        did to those records and has not sent stays: sent, it is refused, and
        the person is told."""
        container = dataset_id or schema_id
        if container is None or (dataset_id and schema_id):
            raise ValueError("forget_records_in takes a collection or a kind")
        members = select(Record.id).where(
            Record.dataset_id == dataset_id
            if dataset_id is not None
            else Record.schema_id == schema_id
        )
        theirs = AuditLog.entity_id.in_(members)
        if elsewhere:
            return self._forget(theirs, not_(_unsent(AuditLog)))
        if unseen := self._kept_for(members):
            self._unseen[container] = min(unseen.values())
        stones = [] if self._follows() else self._s.scalars(members).all()
        kept = [getattr(Record, key) for key in TOMBSTONE_KEYS]
        gone = self._forget(theirs)
        for at in range(0, len(stones), _ID_CHUNK):
            chunk = Record.id.in_(stones[at : at + _ID_CHUNK])
            self.log_changes(
                "purge",
                "record",
                [
                    (r.id, tombstone(_as_json(r)), None)
                    for r in self._s.execute(select(*kept).where(chunk))
                ],
            )
        return gone

    def _raise_floor(self, top: int | None) -> None:
        """The feed no longer says all that happened up to number `top`: a
        device that had not read that far copies the project again."""
        meta = self._s.get(SyncMeta, 1) if top else None
        if meta is not None and top and (meta.feed_floor or 0) < top:
            meta.feed_floor = top
            self._s.flush()

    def _orphaned(self):
        return (
            AuditLog.entity_type == "record",
            # NOT EXISTS: an anti-join. NOT IN (SELECT ...) rescans `records`
            # for every history row once it outgrows `work_mem` (hours, on a
            # project with a million entries).
            ~select(Record.id).where(Record.id == AuditLog.entity_id).exists(),
        )

    def count_orphaned_records(self) -> int:
        """Entries still holding values of records that no longer exist: what
        permanently deleting them used to leave behind."""
        return (
            self._s.query(AuditLog)
            .filter(*self._orphaned(), *self._holds_values())
            .count()
        )

    def forget_orphaned_records(self) -> int:
        """Delete the entries `count_orphaned_records` counts, leaving each
        record one tombstone made from what its history held of who it was."""
        _versions.fold(self._s)
        removed = 0
        while True:
            rows = (
                self._s.query(AuditLog)
                .filter(*self._orphaned(), *self._holds_values())
                .order_by(AuditLog.entity_id)
                .limit(500)
                .all()
            )
            if not rows:
                return removed
            by_record: dict[uuid.UUID, list[AuditLog]] = {}
            for row in rows:
                by_record.setdefault(row.entity_id, []).append(row)
            # Every entry of the last record in the chunk may not have been
            # read yet: leave it for the next round.
            last = rows[-1].entity_id
            if len(rows) == 500 and len(by_record) > 1:
                by_record.pop(last)
            for record_id, entries in by_record.items():
                snapshot: dict[str, Any] = next(
                    (
                        e.old_data or e.new_data or {}
                        # A purge's tombstone, else a whole snapshot (a create
                        # or delete) before an edit, which keeps only identity.
                        for e in sorted(
                            entries,
                            key=lambda e: (
                                e.action != "purge",
                                e.action not in ("create", "delete"),
                            ),
                        )
                        if e.old_data or e.new_data
                    ),
                    {"id": str(record_id)},
                )
                has_tombstone = (
                    self._s.query(AuditLog)
                    .filter(
                        AuditLog.entity_type == "record",
                        AuditLog.entity_id == record_id,
                        self._is_tombstone(),
                    )
                    .count()
                    > 0
                )
                for entry in entries:
                    self._s.delete(entry)
                    removed += 1
                if not has_tombstone:
                    self._s.add(
                        AuditLog(
                            action="purge",
                            entity_type="record",
                            entity_id=record_id,
                            old_data=tombstone(snapshot),
                            new_data=None,
                            timestamp=max(e.timestamp for e in entries),
                            actor=self._actor,
                        )
                    )
            self._s.flush()
            self._drop_empty_batches()

    def _old_enough(self, before: datetime, protect_unsynced: bool) -> list:
        """Older than `before`, not about something that can still be restored,
        and (with a remote) not waiting to be synced."""
        conditions: list = [
            AuditLog.timestamp < before,
            not_(_now_is("deleted")),
        ]
        if protect_unsynced:
            conditions.append(AuditLog.sync_state.not_in(("pending", "seeding")))
        return conditions

    def _prunable(self, before: datetime, protect_unsynced: bool) -> list:
        """The conditions for an entry that may be removed: old enough, and
        neither the creation nor the latest entry of a thing that still exists
        (live or deleted). Those two are kept however old, so history always says who made a thing and what last
        happened to it (pruning once left a live record with no history at
        all, nothing to say how it came to be where it was). Each thing's
        latest is found through `ix_audit_log_entity`."""
        later = aliased(AuditLog)
        return [
            *self._old_enough(before, protect_unsynced),
            or_(
                # Gone for good: nothing is left to explain, so its tombstone
                # goes by age like any entry.
                _now_is("gone"),
                and_(
                    AuditLog.action != "create",
                    exists().where(
                        later.entity_id == AuditLog.entity_id,
                        later.timestamp > AuditLog.timestamp,
                    ),
                ),
            ),
        ]

    def count_prunable(
        self, before: datetime, protect_unsynced: bool
    ) -> dict[str, int]:
        """How many entries `prune` would remove, and how many older ones it
        would keep and why."""
        older = self._s.query(AuditLog).filter(AuditLog.timestamp < before)
        removable = (
            self._s.query(AuditLog)
            .filter(*self._prunable(before, protect_unsynced))
            .count()
        )
        old_enough = (
            self._s.query(AuditLog)
            .filter(*self._old_enough(before, protect_unsynced))
            .count()
        )
        restorable = older.filter(_now_is("deleted")).count()
        unsynced = older.count() - restorable - old_enough
        return {
            "entries": removable,
            "kept_restorable": restorable,
            "kept_unsynced": max(unsynced, 0),
            "kept_first_and_last": max(old_enough - removable, 0),
        }

    # -- converting whole-snapshot entries to deltas (`HistoryCompactionService`)

    def _whole_edits(self, *columns):
        """Entries still stored whole that a delta could replace: an edit or a
        restore. Creates and deletes keep one copy anyway. (An empty side is
        JSON null, not SQL NULL, so it isn't tested here: such an entry is just
        marked kept whole.) Exactly the condition of `ix_audit_log_still_whole`,
        so it serves this."""
        return self._s.query(*(columns or (AuditLog,))).filter(text(_STILL_WHOLE))

    def count_whole_edits(self) -> int:
        return self._whole_edits(func.count(AuditLog.id)).scalar() or 0

    def whole_edits(
        self, limit: int, after: uuid.UUID | None = None
    ) -> list[AuditLogDTO]:
        """Up to `limit` of them, by id, after `after`: walking the index, not
        sorting the table."""
        q = self._whole_edits()
        if after is not None:
            q = q.filter(AuditLog.id > after)
        rows = q.order_by(AuditLog.id).limit(limit).all()
        return [_audit_dto(r) for r in rows]

    def store_as_delta(
        self,
        entry_id: uuid.UUID,
        new_data: dict[str, Any] | None,
        delta: dict[str, Any] | None,
        form: int,
    ) -> None:
        """Replace an entry's whole snapshots with what changed (`form` 2), or
        mark it checked and kept whole (`form` 3, `delta` None)."""
        row = self._s.get(AuditLog, entry_id)
        if row is None:
            return
        if delta is not None:
            row.old_data = None
            row.new_data = new_data
            row.delta = delta
        row.format = form
        self._s.flush()

    def prune(self, before: datetime, protect_unsynced: bool) -> tuple[int, int]:
        """Remove the entries `count_prunable` counted, and any batch left with
        none. Returns (entries, batches) removed.

        A numbered entry removed here is gone from the feed an authority serves,
        so the feed's floor moves up past it (`sync_meta.feed_floor`): a device
        that had not read that far can't catch up from the feed any more, and
        copies the project again instead of skipping what it missed."""
        _versions.fold(self._s)
        conditions = self._prunable(before, protect_unsynced)
        self._raise_floor(
            self._s.scalar(select(func.max(AuditLog.hub_seq)).where(*conditions))
        )
        ids = select(AuditLog.id).where(*conditions)
        entries = self._s.execute(
            delete(AuditLog)
            .where(AuditLog.id.in_(ids))
            .execution_options(synchronize_session=False)
        ).rowcount  # type: ignore[attr-defined]
        batches = self._drop_empty_batches()
        self._s.expire_all()
        return entries or 0, batches

    # -- dropping the values of old changes (retention's `values_days`) --------

    def _thinnable(self, before: datetime, protect_unsynced: bool) -> list:
        """A record change whose values may be dropped: old enough, not about a
        record that can still be restored (a restore needs them), not waiting
        to be synced or settled, not refused (a person may still review it or
        send it again), not a tombstone (it marks what is gone) and not thinned
        already."""
        return [
            *self._old_enough(before, protect_unsynced),
            AuditLog.sync_state != "rejected",
            AuditLog.entity_type == "record",
            AuditLog.action != "purge",
            AuditLog.format.not_in((THINNED, SLIM)),
            AuditLog.apply_state.in_(("applied", "superseded")),
        ]

    def record_values(self, entry_id: uuid.UUID) -> dict[str, Any] | None:
        """What a record's delete (`SLIM`) held: the record's values as its
        row holds them, while that delete is the record's latest change and the
        record is still deleted (after a restore the row says what it is now,
        not what was deleted). None otherwise."""
        entry = self._s.get(AuditLog, entry_id)
        if entry is None or entry.entity_id is None:
            return None
        row = self._s.get(Record, entry.entity_id)
        if row is None or row.deleted_at is None:
            return None
        later = self._s.scalar(
            select(AuditLog.id)
            .where(
                AuditLog.entity_id == entry.entity_id,
                AuditLog.entity_type == "record",
                AuditLog.local_seq > entry.local_seq,
                AuditLog.action.in_(("create", "update", "restore", "delete")),
            )
            .limit(1)
        )
        return dict(row.data or {}) if later is None else None

    def first_recent_number(self, before: datetime) -> int | None:
        """The lowest feed number (`hub_seq`) of an entry from `before` on: no
        numbered entry at or above it is thinned, however old its time says it
        is. Times come from the machines that made the changes (a wrong clock,
        or a device that was away for a year), numbers from the authority; the
        feed floor follows what is thinned, so thinning by time alone could
        lift it to near the head and send every device to copy again."""
        return self._s.scalar(
            select(func.min(AuditLog.hub_seq)).where(
                AuditLog.hub_seq.is_not(None), AuditLog.timestamp >= before
            )
        )

    def count_thinnable(self, before: datetime, protect_unsynced: bool) -> int:
        return (
            self._s.query(func.count(AuditLog.id))
            .filter(
                *self._thinnable(before, protect_unsynced),
                *self._below(self.first_recent_number(before)),
            )
            .scalar()
            or 0
        )

    @staticmethod
    def _below(cap: int | None) -> list:
        if cap is None:
            return []
        return [or_(AuditLog.hub_seq.is_(None), AuditLog.hub_seq < cap)]

    def thin(
        self,
        before: datetime,
        protect_unsynced: bool,
        limit: int,
        after: tuple[datetime, uuid.UUID] | None = None,
        cap: int | None = None,
    ) -> tuple[int, tuple[datetime, uuid.UUID] | None]:
        """Drop the values of up to `limit` of the entries `count_thinnable`
        counts, oldest first from `after`: each keeps who, what and when and the
        thing's identity (what it was called, where it sat), as format
        `THINNED`. Returns how many, and where to go on from (None: done).
        `cap` is `first_recent_number(before)`, read once for a pass.

        As with `prune`, a numbered entry thinned here can no longer be sent
        as a change, so the feed's floor moves up past it: a device that had
        not read that far copies the project again."""
        _versions.fold(self._s)
        q = self._s.query(
            AuditLog.id,
            AuditLog.timestamp,
            AuditLog.old_data,
            AuditLog.new_data,
            AuditLog.hub_seq,
        ).filter(*self._thinnable(before, protect_unsynced), *self._below(cap))
        if after is not None:
            at, last = after
            q = q.filter(
                or_(
                    AuditLog.timestamp > at,
                    and_(AuditLog.timestamp == at, AuditLog.id > last),
                )
            )
        rows = q.order_by(AuditLog.timestamp, AuditLog.id).limit(limit).all()
        if not rows:
            return 0, None
        self._raise_floor(max((r.hub_seq or 0) for r in rows))
        table: Any = AuditLog.__table__
        self._s.execute(
            update(table)
            .where(table.c.id == bindparam("b_id"))
            .where(table.c.timestamp == bindparam("b_at"))
            .values(
                old_data=null(),
                new_data=bindparam("b_who"),
                delta=null(),
                format=THINNED,
            )
            .execution_options(synchronize_session=False),
            [
                {
                    "b_id": r.id,
                    "b_at": r.timestamp,
                    "b_who": identity(r.new_data or r.old_data),
                }
                for r in rows
            ],
        )
        self._s.expire_all()
        last_row = rows[-1]
        more = (last_row.timestamp, last_row.id) if len(rows) == limit else None
        return len(rows), more

    def entities(
        self, f: AuditFilter, limit: int | None = None
    ) -> tuple[list[tuple[str, uuid.UUID]], bool]:
        """The distinct things (type, id) the matching entries are about,
        newest first; all of them unless `limit`, and then whether there were
        more."""
        q = (
            self._audit_query(f)
            .with_entities(AuditLog.entity_type, AuditLog.entity_id)
            .group_by(AuditLog.entity_type, AuditLog.entity_id)
            .order_by(func.max(AuditLog.timestamp).desc())
        )
        if limit is not None:
            q = q.limit(limit + 1)
        rows = q.all()
        if limit is None:
            return [(t, i) for t, i in rows], False
        return [(t, i) for t, i in rows[:limit]], len(rows) > limit

    def history_head(self) -> int:
        """Where history stands: the newest entry's write order here (0 when
        there is none). It moves whenever anything is written, so a result worked
        out at one head holds while the head is the same."""
        return int(self._s.scalar(select(func.max(AuditLog.local_seq))) or 0)

    def scope(self) -> str:
        """Which project and person this is, for a result kept in memory that
        only they may reuse: the database (and, on PostgreSQL, the schema the
        request is routed to) and who is acting."""
        bind = self._s.get_bind()
        where = str(getattr(bind, "url", id(bind)))
        if bind.dialect.name == "postgresql":
            where += "|" + str(self._s.scalar(text("select current_schema()")))
        return f"{where}|{self._actor or ''}"

    def batch_parts(self, batch_id: uuid.UUID) -> list[dict]:
        """What a batch holds, by kind of thing and action, with counts: its own
        deletes only, not the ones the authority found already made (those are
        `already_done`)."""
        base = self._s.query(AuditLog)
        parts = self._parts(base, [batch_id]).get(batch_id, [])
        done = self.already_done(batch_id)
        if done:
            _take_off(parts, done["count"])
        return parts

    def already_done(self, batch_id: uuid.UUID) -> dict[str, Any] | None:
        """What of a batch's deletes the authority found already made by another
        change (`{count, by}`), or None."""
        return self._already_done(self._s.query(AuditLog), [batch_id]).get(batch_id)

    def _already_done(
        self, base, keys: list[uuid.UUID]
    ) -> dict[uuid.UUID, dict[str, Any]]:
        """Of the record deletes in these events (a batch's id, or an entry's),
        the ones the authority answered as already made by another change (the
        flag it sent, kept on the device's row; on the authority, the op it
        stored). Per event: how many, who made the deletes that were already
        there (`by`; `own` of them by this person's other devices, named in
        `own_devices`). The one who did it is the latest delete of the record
        since its last restore before this one in the authority's order (the
        undo rule, `deletes_since_restore`), not just any earlier delete."""
        if not keys:
            return {}
        group = func.coalesce(AuditLog.batch_id, AuditLog.id)
        flagged = or_(
            AuditLog.already_done.is_(True),
            exists().where(SyncOp.op_id == AuditLog.id, SyncOp.already_done.is_(True)),
        )
        rows = (
            base.filter(
                AuditLog.entity_type == "record",
                AuditLog.action == "delete",
                flagged,
                # The same as `group.in_(keys)`, but in a form the batch and
                # id indexes can answer, not a pass over every entry.
                or_(
                    AuditLog.batch_id.in_(keys),
                    and_(AuditLog.batch_id.is_(None), AuditLog.id.in_(keys)),
                ),
            )
            .with_entities(
                group,
                AuditLog.id,
                AuditLog.entity_id,
                AuditLog.hub_seq,
                AuditLog.actor,
            )
            .all()
        )
        history: dict[uuid.UUID, list[tuple[int, str, str | None, str | None]]] = {}
        ids = list({r[2] for r in rows})
        for at in range(0, len(ids), 5000):
            for entity_id, action, seq, who, via in self._s.query(
                AuditLog.entity_id,
                AuditLog.action,
                AuditLog.hub_seq,
                AuditLog.actor,
                AuditLog.device,
            ).filter(
                AuditLog.entity_type == "record",
                AuditLog.action.in_(("delete", "restore")),
                AuditLog.hub_seq.is_not(None),
                AuditLog.entity_id.in_(ids[at : at + 5000]),
            ):
                if seq is not None:
                    history.setdefault(entity_id, []).append((seq, action, who, via))
        out: dict[uuid.UUID, dict[str, Any]] = {}
        for key, entry_id, entity_id, seq, mine in rows:
            found = out.setdefault(
                key, {"count": 0, "by": [], "own": 0, "own_devices": []}
            )
            found["count"] += 1
            if seq is None:
                continue
            earlier = sorted(
                (h for h in history.get(entity_id, []) if h[0] < seq),
                key=lambda h: h[0],
            )
            since: tuple[int, str, str | None, str | None] | None = None
            for h in earlier:
                if h[1] == "restore":
                    since = None
                else:
                    since = h
            if since is None or since[2] is None:
                continue
            if since[2] == mine:
                found["own"] += 1
                if since[3] and since[3] not in found["own_devices"]:
                    found["own_devices"].append(since[3])
            elif since[2] not in found["by"]:
                found["by"].append(since[2])
        for found in out.values():
            found["by"].sort()
            found["own_devices"].sort()
        return out

    def _parts(self, base, batch_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[dict]]:
        parts: dict[uuid.UUID, list[dict]] = {}
        if not batch_ids:
            return parts
        rows = (
            base.filter(AuditLog.batch_id.in_(batch_ids))
            .with_entities(
                AuditLog.batch_id,
                AuditLog.entity_type,
                AuditLog.action,
                func.count(AuditLog.id),
            )
            .group_by(AuditLog.batch_id, AuditLog.entity_type, AuditLog.action)
            .all()
        )
        for bid, etype, act, n in rows:
            parts.setdefault(bid, []).append(
                {"entity_type": etype, "action": act, "count": n}
            )
        for found in parts.values():
            found.sort(key=lambda p: (-p["count"], p["entity_type"]))
        return parts

    def _audit_query(self, f: AuditFilter):
        q = self._s.query(AuditLog)
        if f.since is not None:
            q = q.filter(AuditLog.timestamp >= f.since)
        if f.action:
            q = q.filter(AuditLog.action == f.action)
        if f.entity_ids is not None:
            q = q.filter(AuditLog.entity_id.in_(f.entity_ids))
        elif f.entity_id is not None:
            q = q.filter(AuditLog.entity_id == f.entity_id)
        if f.entity_type is not None:
            q = q.filter(AuditLog.entity_type == f.entity_type)
        if f.batch_id is not None:
            q = q.filter(AuditLog.batch_id == f.batch_id)
        if f.batch_ids is not None:
            q = q.filter(AuditLog.batch_id.in_(f.batch_ids))
        if f.where is not None:
            q = q.filter(_tree(f.where))
        if f.search:
            # A text match over what the entry stored and the label of the batch
            # it belongs to: enough to find a change, not a ranked search.
            q = q.filter(
                or_(
                    cast(AuditLog.old_data, String).icontains(
                        f.search, autoescape=True
                    ),
                    cast(AuditLog.new_data, String).icontains(
                        f.search, autoescape=True
                    ),
                    cast(AuditLog.delta, String).icontains(f.search, autoescape=True),
                    # a record's delete holds no values: its record's row does,
                    # while it is deleted
                    and_(
                        AuditLog.format == SLIM,
                        AuditLog.entity_id.in_(
                            select(Record.id).where(
                                Record.deleted_at.is_not(None),
                                cast(Record.data, String).icontains(
                                    f.search, autoescape=True
                                ),
                            )
                        ),
                    ),
                    AuditLog.batch_id.in_(
                        select(AuditBatch.id).where(
                            AuditBatch.label.icontains(f.search, autoescape=True)
                        )
                    ),
                )
            )
        return q


def _stamp(ts: Any) -> float:
    """A sortable number for an entry's time (aware or naive)."""
    return ts.timestamp() if hasattr(ts, "timestamp") else float(ts)


def _take_off(parts: list[dict], n: int) -> None:
    """Leave out of a batch's parts `n` record deletes that were not its own."""
    for p in parts:
        if p["entity_type"] == "record" and p["action"] == "delete":
            p["count"] -= n
            break
    parts[:] = [p for p in parts if p["count"] > 0]


def _batch_dto(r: AuditBatch) -> AuditBatchDTO:
    return AuditBatchDTO(
        id=r.id, kind=r.kind, label=r.label, ref=r.ref, created_at=r.created_at
    )


def _audit_dto(r: AuditLog) -> AuditLogDTO:
    return AuditLogDTO(
        id=r.id,
        action=r.action,
        entity_type=r.entity_type,
        entity_id=r.entity_id,
        old_data=r.old_data,
        new_data=r.new_data,
        timestamp=r.timestamp,
        actor=r.actor,
        device=r.device,
        delta=r.delta,
        format=r.format,
    )


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _as_json(row: Any) -> dict[str, Any]:
    """A row's ids and dates as a snapshot gives them."""
    return {
        k: v.isoformat()
        if isinstance(v, datetime)
        else str(v)
        if isinstance(v, uuid.UUID)
        else v
        for k, v in row._mapping.items()
    }
