"""After `values_days` (a year by default) a record change keeps only who, what
and when: its values are dropped ("thinned"), daily, by retention."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import update

from civex.config import (
    DEFAULT_VALUES_DAYS,
    RetentionConfig,
    load_config_at,
    save_config,
)
from civex.context import AppContext
from civex.db.models import AuditLog, SyncMeta
from civex.domain.audit_diff import THINNED
from civex.domain.dtos import RetentionCutoffs
from civex.repositories.local.job_repo import LocalWorkflowJobRepository
from civex.services.audit_service import TOO_OLD_TO_UNDO
from civex.services.history_jobs import ThinningJobs
from civex.services.retention_service import RetentionService

TWO_YEARS_AGO = datetime.now(timezone.utc) - timedelta(days=730)


def service(ctx: AppContext, protect_unsynced: bool = False, **retention):
    return RetentionService(
        ctx.record_svc,
        ctx.collection_svc,
        ctx.schema_svc,
        ctx.audit_svc,
        LocalWorkflowJobRepository(ctx._session),
        RetentionConfig(**retention),
        protect_unsynced,
        ctx.sync_repo,
    )


def _age_everything(ctx: AppContext) -> None:
    ctx._session.execute(update(AuditLog).values(timestamp=TWO_YEARS_AGO))
    ctx.commit()


def _entries(ctx: AppContext, record_id) -> list[AuditLog]:
    return (
        ctx._session.query(AuditLog)
        .filter(AuditLog.entity_id == record_id)
        .order_by(AuditLog.local_seq)
        .all()
    )


def _setup(ctx, make_schema, make_collection, make_record):
    make_schema("encounter", fields=[("site", "string")])
    make_collection("humpback")
    kept = make_record("humpback", "encounter", {"site": "a"})
    ctx.record_svc.update(str(kept.id), {"site": "b"})
    deleted = make_record("humpback", "encounter", {"site": "gone"})
    ctx.record_svc.delete(str(deleted.id))
    purged = make_record("humpback", "encounter", {"site": "purged"})
    ctx.record_svc.delete(str(purged.id))
    ctx.record_svc.purge(str(purged.id))
    ctx.commit()
    return kept, deleted, purged


def test_a_year_by_default_and_off_survives_a_save(project_dir: Path) -> None:
    assert RetentionConfig().values_days == DEFAULT_VALUES_DAYS == 365
    root = project_dir
    config = load_config_at(root)
    assert config.retention.values_days == 365
    save_config(config)
    assert "values_days" not in (root / "_civex" / "config.toml").read_text()
    config.retention.values_days = None
    save_config(config)
    assert load_config_at(root).retention.values_days is None
    config.retention.values_days = 30
    save_config(config)
    assert load_config_at(root).retention.values_days == 30


def test_old_changes_keep_who_what_and_when_but_not_their_values(
    ctx, make_schema, make_collection, make_record
):
    kept, deleted, purged = _setup(ctx, make_schema, make_collection, make_record)
    _age_everything(ctx)
    svc = service(ctx)
    assert svc.run(svc.settings_cutoffs()).values_thinned == 2  # dry run counts
    done = list(svc.thin_values(chunk=1))
    ctx.commit()
    assert done == [1, 1]

    create, edit = _entries(ctx, kept.id)
    for entry in (create, edit):
        assert entry.format == THINNED
        assert entry.old_data is None and entry.delta is None
        assert entry.actor is not None and entry.timestamp is not None
        # what it was and where it sat, not its values
        assert entry.new_data["id"] == str(kept.id)
        assert entry.new_data["dataset_id"]
        assert "data" not in entry.new_data
    # still restorable: its values are what a restore needs
    assert all(e.format != THINNED for e in _entries(ctx, deleted.id))
    # a tombstone says what is gone for good
    assert [e.format for e in _entries(ctx, purged.id)] == [1]
    # nothing more to do
    assert list(svc.thin_values()) == []

    shown = ctx.history_svc.page(entity_id=kept.id, limit=10)
    assert [e.changes for e in shown] == [[], []]
    plan = ctx.history_svc.plan_revert(edit.id)
    assert plan.blocked == TOO_OLD_TO_UNDO


def test_nothing_is_thinned_when_off_or_not_old_enough(
    ctx, make_schema, make_collection, make_record
):
    _setup(ctx, make_schema, make_collection, make_record)
    assert list(service(ctx).thin_values()) == []  # all new
    _age_everything(ctx)
    off = service(ctx, values_days=None)
    assert off.settings_cutoffs() == RetentionCutoffs()
    assert list(off.thin_values()) == []


def test_unsynced_changes_keep_their_values(
    ctx, make_schema, make_collection, make_record
):
    _setup(ctx, make_schema, make_collection, make_record)
    _age_everything(ctx)
    ctx._session.query(AuditLog).update({"sync_state": "pending"})
    ctx.commit()
    assert list(service(ctx, protect_unsynced=True).thin_values()) == []


def test_the_feed_floor_moves_past_what_was_thinned(
    ctx, make_schema, make_collection, make_record
):
    kept, *_ = _setup(ctx, make_schema, make_collection, make_record)
    _age_everything(ctx)
    ctx._session.query(AuditLog).filter(AuditLog.entity_id == kept.id).update(
        {"hub_seq": 7}
    )
    ctx.sync_repo.meta()
    ctx.commit()
    list(service(ctx).thin_values())
    ctx.commit()
    assert ctx._session.get(SyncMeta, 1).feed_floor == 7


def test_the_daily_pass_thins_and_commits(
    ctx, make_schema, make_collection, make_record, project_dir
):
    kept, *_ = _setup(ctx, make_schema, make_collection, make_record)
    _age_everything(ctx)
    from civex.context import local_context

    assert ThinningJobs(make_context=local_context).run_once() == 2
    ctx._session.expire_all()
    assert {e.format for e in _entries(ctx, kept.id)} == {THINNED}


def test_a_refused_change_keeps_its_values(
    ctx, make_schema, make_collection, make_record
):
    """A person may still review it or send it again."""
    kept, *_ = _setup(ctx, make_schema, make_collection, make_record)
    _age_everything(ctx)
    ctx._session.query(AuditLog).filter(AuditLog.entity_id == kept.id).update(
        {"sync_state": "rejected"}
    )
    ctx.commit()
    assert list(service(ctx).thin_values()) == []


def test_an_old_time_with_a_recent_number_is_not_thinned_nor_lifts_the_floor(
    ctx, make_schema, make_collection, make_record
):
    """Times come from the device that made a change; numbers from the
    authority. A change numbered after a recent one is never thinned for its
    old time, so the feed floor never jumps toward the head."""
    make_schema("encounter", fields=[("site", "string")])
    make_collection("humpback")
    records = [make_record("humpback", "encounter", {"site": str(i)}) for i in range(3)]
    ctx.sync_repo.meta()
    ctx.commit()
    s = ctx._session
    for seq, rec in enumerate(records, start=1):
        s.query(AuditLog).filter(AuditLog.entity_id == rec.id).update({"hub_seq": seq})
    # 1: old; 2: recent; 3: old by its time (a wrong clock), numbered after 2
    old = {"timestamp": TWO_YEARS_AGO}
    s.query(AuditLog).filter(AuditLog.entity_id == records[0].id).update(old)
    s.query(AuditLog).filter(AuditLog.entity_id == records[2].id).update(old)
    ctx.commit()
    svc = service(ctx)
    assert svc.run(svc.settings_cutoffs()).values_thinned == 1
    assert sum(svc.thin_values()) == 1
    ctx.commit()
    assert [e.format for e in _entries(ctx, records[2].id)] == [1]
    assert s.get(SyncMeta, 1).feed_floor == 1


def test_an_old_time_with_a_recent_number_is_not_removed_nor_lifts_the_floor(
    ctx, make_schema, make_collection, make_record
):
    """As for thinning, when whole entries are removed."""
    make_schema("encounter", fields=[("site", "string")])
    make_collection("humpback")
    records = [make_record("humpback", "encounter", {"site": str(i)}) for i in range(3)]
    for rec in records:
        ctx.record_svc.update(str(rec.id), {"site": "a"})
        ctx.record_svc.update(str(rec.id), {"site": "b"})
    ctx.sync_repo.meta()
    ctx.commit()
    s = ctx._session
    middle = [
        next(
            e
            for e in _entries(ctx, r.id)
            if (e.new_data or {}).get("site") == "a" or "a" in str(e.delta)
        )
        for r in records
    ]
    for seq, entry in enumerate(middle, start=1):
        entry.hub_seq = seq
    middle[0].timestamp = middle[2].timestamp = TWO_YEARS_AGO
    ctx.commit()
    entries, _ = ctx.audit_svc.prune(
        datetime.now(timezone.utc) - timedelta(days=30), False
    )
    ctx.commit()
    assert entries == 1
    assert s.get(SyncMeta, 1).feed_floor == 1
