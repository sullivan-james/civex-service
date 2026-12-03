"""What a session changed, told to the project's live channel once committed.

`attach` gives a session a channel (`domain.live.LiveChannel`); the writers note
what they change (`note_change` from every history entry, `note_run`,
`note_transfer`), and the notes go out as events after the commit, or are
forgotten on a rollback. A session with no channel notes nothing.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from civex.domain.live import MAX_GROUPS, MAX_IDS, UNKNOWN_COLLECTION, Event

log = logging.getLogger(__name__)

_CHANNEL = "civex_live_channel"
_NOTES = "civex_live_notes"


class _Notes:
    def __init__(self) -> None:
        self.groups: dict[str, dict[str, Any]] = {}
        self.ids = 0
        self.structure: set[str] = set()
        self.runs: set[str] = set()
        self.transfer = False

    def record(self, record_id: Any, data: dict[str, Any] | None) -> None:
        data = data or {}
        collection = data.get("dataset_id")
        key = "" if collection is None else str(collection)
        if key not in self.groups and len(self.groups) >= MAX_GROUPS:
            key = UNKNOWN_COLLECTION
        group = self.groups.setdefault(key, {"kinds": set(), "ids": []})
        kind = data.get("schema_id")
        if kind is not None and len(group["kinds"]) < MAX_GROUPS:
            group["kinds"].add(str(kind))
        if group["ids"] is not None:
            if self.ids >= MAX_IDS:
                group["ids"] = None
            else:
                group["ids"].append(str(record_id))
                self.ids += 1

    def events(self) -> list[Event]:
        out: list[Event] = []
        if self.groups:
            out.append(
                {
                    "type": "records",
                    "groups": {
                        c: {"kinds": sorted(g["kinds"]), "ids": g["ids"]}
                        for c, g in self.groups.items()
                    },
                }
            )
        if self.structure:
            out.append({"type": "structure", "kinds": sorted(self.structure)})
        out.extend({"type": "run", "id": r} for r in sorted(self.runs))
        if self.transfer:
            out.append({"type": "transfer"})
        return out


def _notes(session: Session) -> _Notes | None:
    if _CHANNEL not in session.info:
        return None
    notes = session.info.get(_NOTES)
    if notes is None:
        notes = session.info[_NOTES] = _Notes()
    return notes


def note_change(
    session: Session,
    entity_type: str,
    entity_id: Any,
    old_data: dict[str, Any] | None = None,
    new_data: dict[str, Any] | None = None,
) -> None:
    """A history entry was written: a record, or any other thing (`entity_type`)."""
    notes = _notes(session)
    if notes is None:
        return
    if entity_type == "record":
        notes.record(entity_id, new_data or old_data)
    else:
        notes.structure.add(entity_type)


def note_run(session: Session, run_id: Any) -> None:
    notes = _notes(session)
    if notes is not None and len(notes.runs) < MAX_IDS:
        notes.runs.add(str(run_id))


def note_transfer(session: Session) -> None:
    notes = _notes(session)
    if notes is not None:
        notes.transfer = True


def _committed(session: Session) -> None:
    notes: _Notes | None = session.info.pop(_NOTES, None)
    channel = session.info.get(_CHANNEL)
    if notes is None or channel is None:
        return
    events = notes.events()
    if not events:
        return
    try:
        channel.publish(events)
    except Exception:  # telling pages is never worth failing a write
        log.warning("Could not publish live updates", exc_info=True)


def _committing(session: Session) -> None:
    """For a channel that tells within the transaction (`publish_in`): what
    it says then goes out exactly when the commit does."""
    if session.new or session.dirty or session.deleted:
        session.flush()  # the last flush's runs are noted too
    notes: _Notes | None = session.info.pop(_NOTES, None)
    channel = session.info.get(_CHANNEL)
    if notes is None or channel is None:
        return
    events = notes.events()
    if not events:
        return
    try:
        channel.publish_in(session.connection(), events)
    except Exception:  # telling pages is never worth failing a write
        log.warning("Could not publish live updates", exc_info=True)


def _rolled_back(session: Session) -> None:
    session.info.pop(_NOTES, None)


def _flushed(session: Session, _context: Any) -> None:
    """Runs and transfers changed through the ORM (bulk updates note
    themselves)."""
    if _CHANNEL not in session.info:
        return
    from civex.db.models import StepExecution, StorageTransfer, WorkflowJob

    for obj in (*session.new, *session.dirty):
        if isinstance(obj, WorkflowJob):
            note_run(session, obj.id)
        elif isinstance(obj, StepExecution):
            note_run(session, obj.job_id)
        elif isinstance(obj, StorageTransfer):
            note_transfer(session)


def attach(session: Session, channel: Any) -> None:
    """Tell `channel` what `session` changes, after each commit."""
    if channel is None:
        return
    session.info[_CHANNEL] = channel
    if hasattr(channel, "publish_in"):
        event.listen(session, "before_commit", _committing)
    event.listen(session, "after_commit", _committed)
    event.listen(session, "after_rollback", _rolled_back)
    event.listen(session, "after_flush", _flushed)
