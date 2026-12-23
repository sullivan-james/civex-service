"""The authority forgets its answers to changes taken or refused more than
`OPS_DAYS` ago (`prune_ops`, run by `RetentionService.thin_values`); one sent
again after that is answered from the history as applied and replayed, and
nothing is done twice. Merged and conflicting answers are never forgotten."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from civex.db.models import SyncOp
from civex.domain.sync import APPLIED, CONFLICT, MERGED
from civex.services.retention_service import OPS_DAYS

from .test_bulk_push import mixed, rows, send, two_authorities


def _age_ops(ctx, days: int) -> None:
    ctx._session.execute(
        update(SyncOp).values(
            received_at=datetime.now(timezone.utc) - timedelta(days=days)
        )
    )
    ctx.commit()


def _thin(ctx) -> None:
    for _ in ctx.retention_svc.thin_values():
        ctx.commit()


def _statuses(ctx) -> dict:
    return dict(ctx._session.execute(select(SyncOp.op_id, SyncOp.status)).all())


@pytest.mark.parametrize("bulk", [True, False])
def test_a_pruned_change_sent_again_is_answered_as_replayed(project, bulk):
    authority, _ = two_authorities(project, bulk_on=bulk)
    pruned_and_sent_again(mixed(project), authority)


def pruned_and_sent_again(made, authority) -> None:
    b, first, batch = made
    send(authority, b.structure + first)
    answered, head = send(authority, batch)
    kept = {k: v for k, v in _statuses(authority).items() if v in (MERGED, CONFLICT)}
    assert kept  # the batch has one whose answer says more
    _age_ops(authority, OPS_DAYS + 1)
    _thin(authority)
    assert _statuses(authority) == kept  # only merged/conflict answers are left
    before = rows(authority)

    again, head_again = send(authority, batch)

    assert head_again == head
    after = rows(authority)
    for table in ("records", "audit_log", "file_references", "sync_meta"):
        assert after[table] == before[table], table
    # the same answers, each one replayed except what was refused (that is
    # judged again, the same way)
    assert [(r[0], r[1], r[3], r[4]) for r in again] == [
        (r[0], r[1], r[3], r[4]) for r in answered
    ]
    assert all(r[5] for r, was in zip(again, answered) if was[1] in (APPLIED, MERGED, CONFLICT))


def test_get_op_outside_a_push_answers_from_the_history(project):
    b, first, batch = mixed(project)
    authority, _ = two_authorities(project)
    send(authority, b.structure + first)
    answered, _ = send(authority, batch)
    _age_ops(authority, OPS_DAYS + 1)
    _thin(authority)
    applied = [r for r in answered if r[1] == APPLIED]
    assert applied
    for op_id, _, _, _, seq, _ in applied:
        found = authority.sync_repo.get_op(op_id)
        assert found is not None and (found.status, found.hub_seq) == (APPLIED, seq)


def test_merged_conflicting_and_flagged_answers_are_never_pruned(project):
    b, first, batch = mixed(project)
    authority, _ = two_authorities(project)
    send(authority, b.structure + first)
    send(authority, batch)
    everything = _statuses(authority)
    _age_ops(authority, OPS_DAYS - 1)
    _thin(authority)
    assert _statuses(authority) == everything  # nothing old enough yet
    applied = [k for k, v in everything.items() if v == APPLIED]
    assert len(applied) >= 3
    s = authority._session
    s.execute(update(SyncOp).where(SyncOp.op_id == applied[0]).values(status=MERGED))
    # an applied answer with a finding the device flags (values that break a rule)
    s.execute(
        update(SyncOp)
        .where(SyncOp.op_id == applied[1])
        .values(conflicts=[{"kind": "unfit", "field": "depth"}])
    )
    _age_ops(authority, 10 * OPS_DAYS)
    kept = {
        k: v
        for k, v in _statuses(authority).items()
        if v in (MERGED, CONFLICT) or k == applied[1]
    }
    assert MERGED in kept.values() and CONFLICT in kept.values()
    for _ in authority.sync_repo.prune_ops(datetime.now(timezone.utc), chunk=1):
        authority.commit()
    assert _statuses(authority) == kept
    assert s.scalar(select(func.count()).select_from(SyncOp)) == len(kept)


# -- the entity/feed lookups use ix_audit_log_entity_seq -----------------------


def test_a_things_numbered_changes_are_read_through_their_index(pair, authority):
    """A thing's numbered changes from a number on (`numbered_entries` and its
    batch form, the collection trails, a record's latest change by others) are
    a range of `ix_audit_log_entity_seq`, asked of the database with the
    statements the repository sends."""
    from sqlalchemy import event

    _, phone, record = pair
    rid = record.id
    plans = {}
    for name, ctx, call in (
        ("numbered_entries", phone, lambda r: r.numbered_entries("record", rid, 1)),
        ("record_entries_after", phone, lambda r: r.record_entries_after({rid: 1})),
        ("collection_trails", phone, lambda r: r.collection_trails({rid})),
        ("changed_by_others", authority, lambda r: r.changed_by_others([rid], None)),
    ):
        repo = ctx.sync_repo
        engine = repo._s.get_bind()
        seen: list = []

        def capture(conn, cursor, statement, parameters, context, many):
            if "audit_log" in statement and not statement.startswith("EXPLAIN"):
                seen.append((statement, parameters))

        event.listen(engine, "before_cursor_execute", capture)
        try:
            call(repo)
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        statement, parameters = seen[-1]  # (what comes first numbers local edits)
        rows = (
            repo._s.connection()
            .exec_driver_sql("EXPLAIN QUERY PLAN " + statement, parameters)
            .fetchall()
        )
        plans[name] = " | ".join(str(r[-1]) for r in rows)
    for name, plan in plans.items():
        assert "ix_audit_log_entity_seq" in plan, (name, plan)
