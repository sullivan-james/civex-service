"""What deleting or restoring a schema or collection does to its records, put in
history record by record.

Deleting a schema or collection stamps its live records in one statement, and
restoring it brings back those stamped with its moment. Those records changed,
so history says so, one entry each (in the same action, so they travel with the
schema's or collection's own entry and are taken with it, or not). Without
them, each copy of a project would work out the cascade from what it held, and
copies that held different things, or took changes in another order, would end
with records deleted on one and live on another.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from typing import Any, Literal

from civex.domain.dtos import DatasetDTO, SchemaDTO
from civex.repositories.protocols import (
    AuditRepository,
    DatasetRepository,
    RecordRepository,
    SchemaRepository,
)
from civex.services.progress import Progress

States = dict[uuid.UUID, datetime | None]


def record_states(
    records: RecordRepository,
    *,
    schema_id: uuid.UUID | None = None,
    dataset_id: uuid.UUID | None = None,
) -> States:
    """When each record of a schema or collection was deleted (None: live)."""
    return records.deleted_states(schema_id=schema_id, dataset_id=dataset_id)


def changed_records(
    records: RecordRepository,
    before: States,
    *,
    schema_id: uuid.UUID | None = None,
    dataset_id: uuid.UUID | None = None,
) -> list[tuple[uuid.UUID, datetime | None, datetime | None]]:
    """(record, deleted before, deleted after) for each record whose deleted
    state is not what it was."""
    after = records.deleted_states(schema_id=schema_id, dataset_id=dataset_id)
    return [
        (rid, was, after.get(rid))
        for rid, was in before.items()
        if after.get(rid) != was
    ]


def log_cascade(
    records: RecordRepository,
    audit: AuditRepository,
    before: States,
    *,
    schema_id: uuid.UUID | None = None,
    dataset_id: uuid.UUID | None = None,
    progress: Progress | None = None,
    label: str,
) -> None:
    """History for each record the delete or restore just made changed. All of
    it is the one action of the delete or restore (it is never committed in
    part), so `progress` only says how far the entries have got."""
    changed = changed_records(
        records, before, schema_id=schema_id, dataset_id=dataset_id
    )
    if not changed:
        return
    if progress:
        progress.phase(label, len(changed))
    for at in range(0, len(changed), _SLICE):
        part = changed[at : at + _SLICE]
        _log_part(records, audit, part)
        if progress:
            progress.advance(min(at + _SLICE, len(changed)))


@contextmanager
def one_event(
    audit: AuditRepository, kind: str, before: States, stamp: datetime | None = None
) -> Iterator[None]:
    """One action: a delete or restore, and what it does to its records. Shown
    as one event only when it takes records with it. `stamp`: the moment a
    restore brings back."""
    many = any(
        (at is None) if kind == "delete" else (stamp is not None and at == stamp)
        for at in before.values()
    )
    with audit.operation(), audit.batch(kind) if many else nullcontext():
        yield


def delete_with_records(
    repo: SchemaRepository | DatasetRepository,
    records: RecordRepository,
    audit: AuditRepository,
    kind: Literal["schema", "dataset"],
    thing: SchemaDTO | DatasetDTO,
    progress: Progress | None = None,
) -> None:
    """Soft-delete a schema or collection and the records it holds."""
    stamp = datetime.now(timezone.utc)  # the entry's time and the stamp: one instant
    held = {f"{kind}_id": thing.id}
    before = record_states(records, **held)
    with one_event(audit, "delete", before):
        audit.log_change(
            "delete", kind, thing.id, thing.to_dict(), None, timestamp=stamp
        )
        repo.delete(thing.id, stamp)
        log_cascade(
            records, audit, before, **held, progress=progress, label="Deleting records"
        )


def restore_with_records(
    repo: SchemaRepository | DatasetRepository,
    records: RecordRepository,
    audit: AuditRepository,
    kind: Literal["schema", "dataset"],
    thing: SchemaDTO | DatasetDTO,
    progress: Progress | None = None,
) -> Any:
    """Undo `delete_with_records`: the thing as it is again."""
    held = {f"{kind}_id": thing.id}
    before = record_states(records, **held)
    with one_event(audit, "restore", before, thing.deleted_at):
        restored = repo.restore(thing.id)
        audit.log_change(
            "restore", kind, restored.id, thing.to_dict(), restored.to_dict()
        )
        log_cascade(
            records, audit, before, **held, progress=progress, label="Restoring records"
        )
    return restored


# Records read and logged at a time.
_SLICE = 5000


def _log_part(
    records: RecordRepository,
    audit: AuditRepository,
    changed: list[tuple[uuid.UUID, datetime | None, datetime | None]],
) -> None:
    now = {r.id: r.to_dict() for r in records.list_by_ids([c[0] for c in changed])}
    for rid, was, became in changed:
        snapshot = now.get(rid)
        if snapshot is None:
            continue
        if became is not None:  # deleted with it
            audit.log_change(
                "delete",
                "record",
                rid,
                {**snapshot, "deleted_at": None},
                None,
                timestamp=became,
            )
        else:  # back with it
            audit.log_change(
                "restore",
                "record",
                rid,
                {**snapshot, "deleted_at": was.isoformat() if was else None},
                snapshot,
            )
