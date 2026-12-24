"""What travels is declared (`WIRE_FIELDS`), and changing it is a protocol change.

A snapshot is built from a thing's DTO and written back by column name, so
without these a renamed DTO key or a new column would quietly change what
devices exchange, and an older device would drop it without a word."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from civex.db.models import AuditLog
from civex.domain.sync import (
    ENTITY_ORDER,
    PROTOCOL_MAX,
    WIRE_FIELDS,
    ChangedThing,
    ChangesPage,
    FeedPage,
    Hello,
    OpResult,
    PushResult,
    SyncEntry,
)
from civex.repositories.local.sync_repo import _MODELS, _NOT_WRITTEN
from civex.server.routers.sync_peer import (
    SyncChangesResponse,
    SyncFeedResponse,
    SyncHelloResponse,
    SyncPushResponse,
)

from civex.testing.peers import build_study, new_id, principal

# Carried beside a kind's own columns (nothing today).
NOT_COLUMNS: dict[str, set[str]] = {}


def test_what_travels_is_recorded_for_this_protocol_version():
    recorded = json.loads((Path(__file__).parent / "wire_shapes.json").read_text())
    shape = {kind: sorted(fields) for kind, fields in WIRE_FIELDS.items()}
    assert shape == recorded.get(str(PROTOCOL_MAX)), (
        "WIRE_FIELDS changed: that is a protocol change. Raise PROTOCOL_MAX, record "
        "the new shape under it in wire_shapes.json (keep the old ones), and give "
        "devices on the previous version what they can read."
    )


def test_every_column_of_a_synced_table_travels_or_is_declared_local():
    for kind in ENTITY_ORDER:
        columns = {c.name for c in _MODELS[kind].__table__.columns}
        travels = WIRE_FIELDS[kind] - NOT_COLUMNS.get(kind, set())
        assert columns - _NOT_WRITTEN == travels, kind


def test_a_snapshot_carries_exactly_what_travels(project):
    ctx = project("p")
    record = build_study(ctx)
    ctx.view_svc.create("encounter", "deep", columns=["site"])
    ctx.dashboard_svc.add(widget="storage")
    ctx.note_svc.add(str(record.id), "a note")
    ctx.release_svc.create("v1", "A release", doi="10.1234/x")
    ctx.release_svc.withdraw("v1", "superseded")
    ctx.commit()
    for kind in ENTITY_ORDER:
        (snapshot,) = ctx.sync_repo.snapshots_page(kind, None, 1)
        assert set(snapshot) == WIRE_FIELDS[kind], kind


def test_a_change_leaves_with_only_what_travels(project):
    ctx = project("p")
    record = build_study(ctx)
    ctx.record_svc.delete(str(record.id))
    ctx.commit()
    (row,) = [e for e in ctx.sync_repo.pending_entries(100) if e.action == "delete"]
    # An entry written by an older civex, holding a key since dropped.
    stored = ctx.audit_svc._s.get(AuditLog, row.id)
    stored.old_data = {**stored.old_data, "natural_name": "x"}
    ctx.audit_svc._s.flush()
    (sent,) = [e for e in ctx.sync_repo.pending_entries(100) if e.action == "delete"]
    assert set(sent.old_data) <= WIRE_FIELDS["record"]


def test_a_change_carrying_what_the_server_does_not_keep_is_refused(project):
    authority = project("authority")
    thing = new_id()
    entry = SyncEntry(
        id=uuid.uuid4(),
        action="create",
        entity_type="schema",
        entity_id=uuid.UUID(thing),
        old_data=None,
        new_data={"id": thing, "name": "thing", "colour": "red"},
        timestamp="2026-01-01T00:00:00+00:00",
    )
    result = authority.authority_svc.push(principal(authority, "laptop"), [entry])
    (answer,) = result.results
    assert answer.status == "rejected" and "colour" in (answer.message or "")


def test_the_server_sends_all_an_answer_holds():
    """A key the response model doesn't declare is dropped without a word, and
    the devices the other tests run in this process never see that."""
    hello = Hello(
        protocol_version=9,
        project_id=uuid.uuid4(),
        head_seq=3,
        empty=False,
        seeded_by="laptop",
        device_name="tablet",
        protocol_min=8,
        protocol_max=9,
        server_version="1",
        capabilities=["x"],
        protocol_retiring=8,
        readable=[{"id": "c", "seq": 1}],
        stores_files=".raw",
    )
    push = PushResult([OpResult(uuid.uuid4(), "applied", already_done=True)], 3)
    changes = ChangesPage(
        [ChangedThing("record", "r", 2)], 3, next="n", reset="r", mark="m"
    )
    feed = FeedPage([], 3, False, through=2, mark="m", reset="floor")
    for answer, response in (
        (hello, SyncHelloResponse),
        (push, SyncPushResponse),
        (changes, SyncChangesResponse),
        (feed, SyncFeedResponse),
    ):
        sent = response(**answer.to_dict()).model_dump(mode="json")
        assert type(answer).from_dict(sent) == answer
