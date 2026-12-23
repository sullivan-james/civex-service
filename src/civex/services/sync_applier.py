"""Reproducing a change made elsewhere: the one place a snapshot or a delete
from another machine becomes rows here.

It writes state, not steps. An entry carries the thing as it was after the
change, so applying it twice, or after a later one, leaves the same result;
that is what lets sync repeat and recover. Deleting and restoring follow the
same cascades a person's do (a deleted schema takes its records), and a
permanent delete takes the thing's history with it, as it does when a person
makes it.
"""

from __future__ import annotations

import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import Any

from civex.domain.audit_diff import AFTER, apply_delta
from civex.domain.exceptions import ValidationError
from civex.domain.sync import SyncEntry
from civex.repositories.protocols import AuditRepository, SyncRepository
from civex.services.schema_service import SchemaService


def stamp_of(entry: SyncEntry) -> datetime:
    """The moment a delete stamps what it deletes with. The deleting device
    uses one instant for the stamp and for its entries' time, so the entry's own
    time *is* the stamp: everything a bulk delete took shares it, a restore of
    the group finds them as one, and every device ends with the same dates."""
    parsed = datetime.fromisoformat(entry.timestamp)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# Past every number: the authority as it is now.
NOW = 2**62


class SyncApplier:
    def __init__(
        self, repo: SyncRepository, audit: AuditRepository, schemas: SchemaService
    ) -> None:
        self._repo = repo
        self._audit = audit
        self._schemas = schemas

    def head(self, kind: str, entity_id: uuid.UUID) -> dict[str, Any] | None:
        return self._repo.snapshot(kind, entity_id)

    def take(
        self, kind: str, entity_id: uuid.UUID, state: dict[str, Any], at: int = NOW
    ) -> None:
        """`apply_state` of what the authority says, at number `at`: it has the
        name it gives."""
        if aside := self._make_way(kind, state):
            self._repo.name_again(kind, aside)
        self.apply_state(kind, entity_id, state, at)

    def write(self, kind: str, entity_id: uuid.UUID, state: dict[str, Any]) -> None:
        """Write one thing of a copy of the authority: just as it is there, with
        nothing it takes with it (that is in the copy as well)."""
        self._make_way(kind, state)
        self._repo.apply_snapshot(kind, state)

    def _make_way(self, kind: str, state: dict[str, Any]) -> uuid.UUID | None:
        """Free the name the authority gives this. What has it here takes
        another: it is this device's own (not sent yet, or refused), and goes
        in beside this one, or is not yet as the authority has it. Returns it."""
        holder = self._repo.name_holder(kind, state)
        if holder is None:
            return None
        name = self._repo.free_name(kind, state["name"])
        mine = self._repo.dirty_entities() if kind == "field" else set()
        owner = (
            self._schemas.get_by_id(uuid.UUID(state["schema_id"]))
            if (kind, holder) in mine
            else None
        )
        # What this device wrote that names its own field means that one, not
        # this. What came from the authority means the authority's.
        with (
            self._schemas.renaming_field(owner, state["name"], name, mine)
            if owner
            else nullcontext()
        ):
            self._repo.rename_unsent(kind, holder, name)
        return holder

    def apply_state(
        self,
        kind: str,
        entity_id: uuid.UUID,
        state: dict[str, Any],
        at: int | None = None,
    ) -> None:
        """Make the thing exactly `state`. Deleting and restoring go the way a
        person's do: if it is deleted here and `state` is not, it is restored
        first, so what was deleted with it comes back too; if it is live here
        and `state` is deleted, it is deleted first, so what goes with it (a
        schema's or collection's records) goes too, stamped the same.
        `at`: see `apply_delete`."""
        current = self._repo.snapshot(kind, entity_id)
        if kind == "field" and current is not None:
            # Values written here and not sent yet keep the unit they were
            # entered in (`SyncEntry.units`).
            self._repo.unit_changing(
                entity_id, current.get("restrictions"), state.get("restrictions")
            )
        if current and current.get("deleted_at") and not state.get("deleted_at"):
            if state.get("name") != current.get("name"):
                # (first: something live may have the name it was deleted with)
                self._repo.apply_snapshot(kind, {**current, "name": state["name"]})
            self._repo.restore(kind, entity_id, at)
        elif current and not current.get("deleted_at") and state.get("deleted_at"):
            self.apply_delete(kind, entity_id, _stamp(state["deleted_at"]), at)
        if (
            kind != "record"  # (a record takes no other with it)
            and current
            and bool(current.get("deleted_at")) != bool(state.get("deleted_at"))
        ):
            # A delete or restore takes what is beneath it in bulk statements.
            self._repo.forget_held()
        self._repo.apply_snapshot(kind, state)

    def apply_delete(
        self, kind: str, entity_id: uuid.UUID, stamp: datetime, at: int | None = None
    ) -> None:
        """`at`: this is the authority's delete, with that number, followed
        here. What it did to each record it held is an entry of its own, so of
        the records in a schema or collection only those it hadn't got by then
        go too."""
        if kind in ("view", "dashboard"):
            self._repo.delete_view(entity_id, kind)
        else:
            self._repo.soft_delete(kind, entity_id, stamp, at)

    def apply_purge(
        self, kind: str, entity_id: uuid.UUID, elsewhere: bool = True
    ) -> None:
        """`elsewhere`: False on the authority, whose own purge it becomes
        (`AuditRepository.forget_records_in`)."""
        if kind == "record":
            return self.purge_records([entity_id])
        if kind == "schema":
            self._audit.forget_records_in(schema_id=entity_id, elsewhere=elsewhere)
        elif kind == "dataset":
            self._audit.forget_records_in(dataset_id=entity_id, elsewhere=elsewhere)
        self._repo.purge(kind, entity_id)

    def purge_records(self, ids: list[uuid.UUID]) -> None:
        self._audit.forget_records(ids)
        self._repo.purge_records(ids)

    def apply_entry(self, entry: SyncEntry) -> None:
        """Do what an entry from the authority says. An edit that travels as
        what changed is put onto the thing as it is here."""
        if entry.action in ("create", "update", "restore") and entry.delta is not None:
            current = self._repo.snapshot(entry.entity_type, entry.entity_id)
            if current is None:
                raise ValidationError("It is not here to change")
            self.take(
                entry.entity_type,
                entry.entity_id,
                apply_delta(current, entry.delta, AFTER),
                entry.hub_seq or NOW,
            )
        elif entry.action in ("create", "update", "restore") and entry.new_data:
            self.take(
                entry.entity_type, entry.entity_id, entry.new_data, entry.hub_seq or NOW
            )
        elif entry.action == "delete":
            self.apply_delete(
                entry.entity_type,
                entry.entity_id,
                stamp_of(entry),
                entry.hub_seq or NOW,
            )
        elif entry.action == "purge":
            self.apply_purge(entry.entity_type, entry.entity_id)


def _stamp(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
