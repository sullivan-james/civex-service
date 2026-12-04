"""Every copy keeps the newest clock stamp it holds in sync_meta (migration
e2b7d4a9c6f1): what devices make, push, pull and the authority settles."""

from __future__ import annotations

from sqlalchemy import func, select

from civex.db.models import AuditLog, SyncMeta


def _behind(ctx) -> str | None:
    """A problem when the stored stamp is behind the log's newest."""
    s = ctx._session
    s.commit()
    stored = s.scalar(select(SyncMeta.last_hlc))
    newest = s.scalar(select(func.max(AuditLog.hlc)))
    if newest is not None and (stored is None or stored < newest):
        return f"{ctx.config.project_root.name}: stored {stored} < log {newest}"
    return None


def test_the_stored_stamp_is_never_behind_the_log(pair, authority):
    laptop, phone, record = pair
    laptop.sync_svc.sync()
    phone.sync_svc.sync()

    # both edit the same field (the authority settles it), and more
    laptop.record_svc.update(str(record.id), {"site": "laptop", "depth": 1.0})
    phone.record_svc.update(str(record.id), {"site": "phone", "depth": 2.0})
    extra = phone.record_svc.add("study", "encounter", {"site": "x", "depth": 3.0})
    laptop.commit()
    phone.commit()
    laptop.sync_svc.sync()
    phone.sync_svc.sync()
    phone.record_svc.delete(str(extra.id))
    phone.commit()
    phone.sync_svc.sync()
    laptop.sync_svc.sync()

    problems = [p for p in map(_behind, (authority, laptop, phone)) if p]
    assert problems == []
    assert authority._session.scalar(select(SyncMeta.last_hlc)) is not None
