"""The newest clock stamp (`audit_log.hlc`) this project holds, kept in
`sync_meta.last_hlc` instead of read with `max(audit_log.hlc)`.

Every new stamp follows the newest one (`domain.hlc.tick`). Reading it as
`max(hlc)` needed an index on `audit_log.hlc`, one more index entry for every
change written; the one stored value needs none.

Whoever writes an entry with a stamp calls `note(session, stamp)`. The newest
noted in a transaction is written to `sync_meta` once, just before it commits
(one conditional UPDATE, which never lowers the value); a rollback forgets it.
`newest(session)` is the stored value or one noted in this transaction, if
newer. The stored value only ever rises: entries removed later (retention, a
purge) never lower it, which a clock only needs to stay ahead of anyway.
"""

from __future__ import annotations

import uuid

from sqlalchemy import event, func, insert, select, update
from sqlalchemy.orm import Session

from civex.db.models import AuditLog, SyncMeta

_KEY = "civex_newest_hlc"


def note(session: Session, stamp: str | None) -> None:
    """An entry stamped `stamp` was written in this transaction."""
    if stamp is None:
        return
    held = session.info.get(_KEY)
    if held is None or stamp > held:
        session.info[_KEY] = stamp


def note_many(session: Session, stamps: "list[str | None]") -> None:
    note(session, max((s for s in stamps if s is not None), default=None))


def newest(session: Session) -> str | None:
    """The newest stamp written here, committed or in this transaction."""
    stored = session.scalar(select(SyncMeta.last_hlc).where(SyncMeta.id == 1))
    if stored is None:
        # Nothing stored yet (no row, or a project that stamps for the first
        # time): the log is the truth. Once anything is stamped and committed
        # this is not reached again.
        stored = session.scalar(select(func.max(AuditLog.hlc)))
    held = session.info.get(_KEY)
    if held is not None and (stored is None or held > stored):
        return held
    return stored


@event.listens_for(Session, "before_commit")
def _store(session: Session) -> None:
    stamp = session.info.pop(_KEY, None)
    if stamp is None:
        return
    stored = session.execute(
        update(SyncMeta)
        .where(SyncMeta.id == 1)
        .where((SyncMeta.last_hlc.is_(None)) | (SyncMeta.last_hlc < stamp))
        .values(last_hlc=stamp)
        .execution_options(synchronize_session=False)
    ).rowcount  # type: ignore[attr-defined]
    if (
        not stored
        and session.scalar(select(SyncMeta.id).where(SyncMeta.id == 1)) is None
    ):
        # A database from before sync_meta always had its row: made here as
        # `LocalSyncRepository` makes it, so the stamp is not lost.
        session.execute(
            insert(SyncMeta).values(
                id=1, project_id=uuid.uuid4(), head_seq=0, cursor=0, last_hlc=stamp
            )
        )


@event.listens_for(Session, "after_rollback")
def _forget(session: Session) -> None:
    session.info.pop(_KEY, None)
