"""Sync's storage: the project's identity and cursor, who may sync, what an
authority has been sent, the conflicts to review, and the history entries sync
moves. Also the one place a *snapshot* of a schema, field, collection, view or
record is read back out of the database or written into it with its own id, which
is how a change made on one machine is reproduced on another."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import (
    event,
    BigInteger,
    String,
    Text,
    Uuid,
    and_,
    bindparam,
    case,
    cast,
    delete,
    exists,
    func,
    insert,
    literal_column,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session, aliased
from sqlalchemy.orm.attributes import flag_modified, set_committed_value

from civex.db import newest_stamp
from civex.db.live_notes import note_change
from civex.db.models import (
    IgnoredMissingFile,
    StoredObject,
    SyncLoginRequest,
    AuditBatch,
    AuditLog,
    Dataset,
    EntityDeparture,
    RecordNote,
    Field,
    FileReference,
    Record,
    RecordReference,
    SeedAck,
    ServerFile,
    ServerLack,
    SyncConflict,
    SyncDevice,
    SyncInvite,
    SyncMeta,
    SyncOp,
    _UTCDateTime,
    insert_record_refs,
)
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.field_descriptors import UPLOAD_KEY
from civex.domain.file_types import FileTypeRule, kind_of
from civex.domain.file_refs import named_file_refs
from civex.domain.audit_diff import SLIM, entry_snapshots
from civex.domain.merge import value_at
from civex.domain.naming import MAX_NAME_LENGTH
from civex.domain.sync_page import ACTION_ENTRIES_MAX, budget, take
from civex.domain import units
from civex.repositories.local import _versions
from civex.repositories.local import _unit_stamps as unit_stamps
from civex.domain.sync import (
    values_set,
    COPY_AGAIN,
    NOT_SYNCED_KINDS,
    LoginRequestDTO,
    APPLIED,
    CONFLICT,
    MERGED,
    OpResult,
    SyncBatchInfo,
    SyncConflictDTO,
    SyncDeviceDTO,
    SyncEntry,
    SyncInviteDTO,
    SyncMetaDTO,
    TAKEN,
    parse_snapshot_cursor,
    wire_state,
)
from civex.repositories.local.audit_repo import UNSETTLED as _UNSETTLED
from civex.repositories.local.inventory import stored_files
from civex.repositories.local.dataset_repo import _to_dtos as _dataset_dtos
from civex.repositories.local.record_repo import _to_dto as _record_dto
from civex.repositories.local.record_repo import session_records
from civex.repositories.local.schema_repo import _field_to_dto, _schema_to_dto
from civex.repositories.local.dashboard_repo import _to_dto as _dashboard_dto
from civex.repositories.local.note_repo import _to_dto as _note_dto
from civex.repositories.local.view_repo import _to_dto as _view_dto

log = logging.getLogger(__name__)

_MODELS = _versions.KINDS
# The kinds of which only one may have a name, and within what (None: the project).
_NAMED: dict[str, str | None] = {
    "schema": None,
    "dataset": None,
    "field": "schema_id",
    "view": "schema_id",
}
# A column PostgreSQL maintains itself (a trigger), or one that is this copy's
# own; never written from a snapshot.
_NOT_WRITTEN = frozenset({"search_vector", "local_seq", "indexed"})

# What this copy's history holds that is never synced (a release is published
# on a host): not sent, not numbered, not counted as unsent, not fed.
_SYNCED = AuditLog.entity_type.not_in(sorted(NOT_SYNCED_KINDS))

# The order changes were made in here: the number the database gave each entry
# as it was written (`AuditLog.local_seq`), not its time, since a clock can step
# back and send a child before its parent (refused for good). Entries from
# before the number existed have none and come first, by time.
_WRITE_ORDER = (
    func.coalesce(AuditLog.local_seq, 0),
    AuditLog.timestamp,
    AuditLog.id,
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _kept_owner():  # type: ignore[no-untyped-def]
    """A file_references row whose owner keeps the file on the authority: a
    live record (with `Record` outer-joined). A release owns files too, but it
    is never synced, so what it keeps is not something to send or fetch."""
    return FileReference.record_id.is_not(None) & Record.deleted_at.is_(None)


LACK_RETRY_FIRST = timedelta(minutes=10)
_ID_CHUNK = 500
LACK_RETRY_MAX = timedelta(days=1)


# A file the server sent with the wrong content is asked for again after an
# hour, then six, then daily: the server is checking it meanwhile.
DAMAGED_WAITS = (timedelta(hours=1), timedelta(hours=6), timedelta(days=1))


def damaged_wait(times: int) -> timedelta:
    return DAMAGED_WAITS[min(max(times, 1), len(DAMAGED_WAITS)) - 1]


def lack_wait(misses: int) -> timedelta:
    """How long after the `misses`th time the authority said it hasn't got a
    file before it is asked for it again."""
    return min(LACK_RETRY_FIRST * 2 ** min(max(misses, 1) - 1, 12), LACK_RETRY_MAX)


class LocalSyncRepository:
    def __init__(self, session: Session) -> None:
        self._s = session
        # Ops known for the length of one push (`ops_known`), else None.
        self._ops: dict[uuid.UUID, OpResult | None] | None = None
        # The things a push names that were deleted for good, for its length.
        self._purged: dict[uuid.UUID, dict[uuid.UUID | None, int]] = {}
        # Records known not to be there, for the length of one push.
        self._absent: set[uuid.UUID] | None = None
        # The records the push names; `_absent` is read again from these when
        # something that reached other records has made it unsure.
        self._wanted: list[uuid.UUID] = []
        self._stale = False
        self._held: list[Record] = []
        self._meta_held: SyncMeta | None = None
        # ids `_told` set `deleted_at` of in the session: a rolled-back savepoint
        # does not expire what `set_committed_value` set, so they are expired too
        self._told_ids: set[uuid.UUID] = set()
        event.listen(session, "after_commit", lambda _s: self._told_ids.clear())

    def rollback(self) -> None:
        """Drop what the session holds that was not committed."""
        self._s.rollback()
        self._told_ids.clear()

    @contextmanager
    def savepoint(self) -> Iterator[None]:
        """Everything written inside is kept or dropped together. A rule the
        database enforces (a name already taken, a parent that is not there)
        undoes it and comes out as a ValidationError saying so; the writes
        outside, earlier in the same transaction, are untouched."""
        nested = self._s.begin_nested()
        try:
            yield
            self._s.flush()
            nested.commit()
        except (IntegrityError, DataError) as e:
            # Even when the failed flush has already ended it: until it is rolled
            # back the session refuses further work.
            nested.rollback()
            self.forget_held()  # bulk writes it undid aren't seen by held rows
            raise ValidationError(_plainly(e)) from e
        except BaseException:
            nested.rollback()
            self.forget_held()
            raise

    # ------------------------------------------------------------------
    # The project's sync row
    # ------------------------------------------------------------------

    def _meta_row(self) -> SyncMeta:
        row = self._s.get(SyncMeta, 1)
        if row is None:  # a database that predates the migration's insert
            row = SyncMeta(id=1, project_id=uuid.uuid4(), head_seq=0, cursor=0)
            self._s.add(row)
            self._s.flush()
        return row

    def meta(self) -> SyncMetaDTO:
        row = self._meta_row()
        return SyncMetaDTO(
            project_id=row.project_id,
            head_seq=row.head_seq,
            cursor=row.cursor,
            seeded_by=row.seeded_by,
            last_synced_at=_iso(row.last_synced_at),
            last_error=row.last_error,
            last_error_at=_iso(row.last_error_at),
            history_from=row.history_from,
            feed_floor=row.feed_floor or 0,
            derived_from=row.derived_from,
            log_mark=row.log_mark,
        )

    def project_id_now(self, hold: bool = True) -> uuid.UUID:
        """The project's id as committed now (not as this session last saw it),
        held until this transaction ends: a connect to another server, which
        changes the id and clears what the old one said (`forget_numbers`,
        which takes the same hold first), waits for it, so nothing noted from
        the old server outlives that clearing. The hold is a write to the row
        (one that changes nothing), so it is the row's lock on PostgreSQL and
        the database's write lock on SQLite, taken before anything else is
        written: every pass and the connect take it first, in one order.
        `hold=False` only reads it (where a pass begins)."""
        if hold:
            self._s.execute(
                update(SyncMeta)
                .where(SyncMeta.id == 1)
                .values(project_id=SyncMeta.project_id)
                .execution_options(synchronize_session=False)
            )
        return self._s.execute(
            select(SyncMeta.project_id).where(SyncMeta.id == 1)
        ).scalar_one()

    def set_history_from(self, seq: int | None) -> None:
        self._meta_row().history_from = seq
        self._s.flush()

    def placed_from(self) -> int:
        """The feed number up to which entries were stored before they carried
        where the authority really had the record (see `SyncMeta.placed_from`)."""
        return int(self._meta_row().placed_from or 0)

    def referenced_shas(
        self, after: str, limit: int, unconfirmed: bool = False
    ) -> list[str]:
        """Hashes of the files live records cite (a deleted record's are sent if
        it is restored), in hash order, `limit` of them
        after `after`; `unconfirmed`: only those the authority hasn't said it
        holds. The catalog is kept up to date as records are written, so
        what a device still owes its authority is worked out from it each time
        rather than remembered."""
        return list(self._s.scalars(self._referenced_page(after, limit, unconfirmed)))

    def _referenced_page(self, after: str, limit: int, unconfirmed: bool):  # type: ignore[no-untyped-def]
        """`limit` hashes after `after`, in order. The bound is applied to the
        index on `sha256` before anything is grouped, so a page reads only its
        own stretch of the index (an ordered scan that stops at the limit),
        not every reference each time: with tens of thousands of files, a
        `DISTINCT` over all of them per page was minutes of work and tens of
        megabytes of shared memory for PostgreSQL's parallel workers."""
        return (
            self._referenced_unordered(after, unconfirmed)
            .group_by(FileReference.sha256)
            .order_by(FileReference.sha256)
            .limit(limit)
        )

    def _referenced_unordered(self, after: str, unconfirmed: bool):  # type: ignore[no-untyped-def]
        """The references after `after` (optionally only those this computer
        owes the authority: stored here, not confirmed there), one row each, ungrouped: for a page (grouped,
        ordered and limited) or an aggregate (grouped, nothing else)."""
        sha = FileReference.sha256
        # An EXISTS per candidate row, not a join: the planner can then walk
        # the index in order and stop at the limit.
        live_owner = (
            select(Record.id)
            .where(Record.id == FileReference.record_id, Record.deleted_at.is_(None))
            .exists()
        )
        query = select(sha).where(
            sha > after, FileReference.record_id.is_not(None) & live_owner
        )
        if unconfirmed:
            # Owed by this computer: the authority hasn't confirmed it AND this
            # project has stored it (an inventory row on some drive). A file
            # that only arrived by a pulled record was never here to send: it
            # is fetched, or it is the authority's to receive from the device
            # that added it (`files_lacked`).
            query = query.where(
                ~select(ServerFile.sha256).where(ServerFile.sha256 == sha).exists(),
                select(StoredObject.sha256).where(StoredObject.sha256 == sha).exists(),
            )
        return query

    def _referenced(self):  # type: ignore[no-untyped-def]
        """The column of every file this project needs the authority to hold:
        those its live records own."""
        return (
            select(FileReference.sha256.label("sha256"))
            .outerjoin(Record, Record.id == FileReference.record_id)
            .where(_kept_owner())
            .distinct()
            .subquery()
            .c.sha256
        )

    def count_unconfirmed(self) -> int:
        """How many files live records cite that the
        authority hasn't said it holds: not on the server yet, as far as this
        device knows."""
        page = self._referenced_page("", 2**31, True).subquery()
        return int(self._s.execute(select(func.count()).select_from(page)).scalar_one())

    def unconfirmed_totals(
        self, after: str = "", volumes: Iterable[str] | None = None
    ) -> tuple[int, int]:
        """(files, bytes) of what live records cite after
        `after` that the authority hasn't said it holds: one aggregate over the
        references and the inventory, never a list. Bytes are of the copy this
        computer holds on the `volumes` named (all, when None; a copy on a
        volume no longer configured isn't one), a file with none counting as a
        file with no bytes. No ORDER BY or LIMIT: it is a count and a sum."""
        pending = (
            self._referenced_unordered(after, True)
            .group_by(FileReference.sha256)
            .subquery()
        )
        on = StoredObject.sha256 == pending.c.sha256
        if volumes is not None:
            on = on & StoredObject.volume.in_(list(volumes))
        sized = (
            select(
                pending.c.sha256,
                func.max(StoredObject.size).label("size"),
            )
            .select_from(pending.outerjoin(StoredObject, on))
            .group_by(pending.c.sha256)
            .subquery()
        )
        files, size = self._s.execute(
            select(func.count(), func.coalesce(func.sum(sized.c.size), 0))
        ).one()
        return int(files), int(size)

    def unconfirmed_copies(self, limit: int) -> dict[str, list[str]]:
        """Up to `limit` files live records cite that the authority hasn't said
        it holds, each with the volumes holding a copy here (none: not on this
        computer), for saying why they haven't gone."""
        shas = list(self._s.scalars(self._referenced_page("", limit, True)))
        where: dict[str, list[str]] = {s: [] for s in shas}
        for at in range(0, len(shas), 500):
            for s, volume in self._s.execute(
                select(StoredObject.sha256, StoredObject.volume).where(
                    StoredObject.sha256.in_(shas[at : at + 500])
                )
            ):
                where[s].append(volume)
        return where

    def unconfirmed_of(self, shas: set[str]) -> set[str]:
        """Of these files, those the authority hasn't said it holds."""
        confirmed: set[str] = set()
        listed = sorted(shas)
        for at in range(0, len(listed), 500):
            confirmed.update(
                self._s.scalars(
                    select(ServerFile.sha256).where(
                        ServerFile.sha256.in_(listed[at : at + 500])
                    )
                )
            )
        return shas - confirmed

    def confirm_on_server(self, shas: Iterable[str]) -> None:
        """The authority has said it holds these files."""
        wanted = set(shas)
        new = self.unconfirmed_of(wanted)
        if new:
            self._s.add_all(ServerFile(sha256=sha) for sha in sorted(new))
        self._clear_lacks(wanted)
        self._s.flush()

    def note_server_lacks(self, shas: Iterable[str], backoff: bool = True) -> None:
        """The authority has just said it hasn't got these files: noted, and
        not asked about again until later (`LACK_RETRY_FIRST`, doubling each
        time a download is refused again, up to `LACK_RETRY_MAX`). With
        `backoff` false (a look at what it holds, not a download that failed)
        a file already noted keeps its schedule."""
        listed = sorted(set(shas))
        now = datetime.now(timezone.utc)
        for at in range(0, len(listed), 500):
            page = listed[at : at + 500]
            rows = {
                r.sha256: r
                for r in self._s.scalars(
                    select(ServerLack).where(ServerLack.sha256.in_(page))
                )
            }
            for sha in page:
                row = rows.get(sha)
                if row is None:
                    row = ServerLack(sha256=sha, misses=0)
                    self._s.add(row)
                elif not backoff and row.misses > 0:
                    # Already noted and nothing to change: not rewritten (a
                    # pass over tens of thousands of files would otherwise
                    # update every row, every time, and bloat the table).
                    continue
                row.asked_at = now
                if row.damaged:  # the server answered: it just lacks it now
                    row.damaged = False
                    row.misses = 0
                if backoff or row.misses == 0:
                    row.misses += 1
                    row.retry_at = now + lack_wait(row.misses)
        self._s.flush()

    def note_server_damaged(self, shas: Iterable[str]) -> None:
        """A download of these files came with content that does not hash to
        their name: noted as damaged (not missing), and not fetched again until
        later (`DAMAGED_WAITS`: an hour, six, then daily, a step each time it
        happens again), so the other files keep coming."""
        listed = sorted(set(shas))
        now = datetime.now(timezone.utc)
        for at in range(0, len(listed), _ID_CHUNK):
            page = listed[at : at + _ID_CHUNK]
            rows = {
                r.sha256: r
                for r in self._s.scalars(
                    select(ServerLack).where(ServerLack.sha256.in_(page))
                )
            }
            for sha in page:
                row = rows.get(sha)
                if row is None:
                    row = ServerLack(sha256=sha, misses=0)
                    self._s.add(row)
                row.misses = (row.misses + 1) if row.damaged else 1
                row.damaged = True
                row.asked_at = now
                row.retry_at = now + damaged_wait(row.misses)
        self._s.flush()

    def forget_lacks(self, shas: Iterable[str]) -> None:
        """Ask the authority about these files again at the next pass (they may
        have reached it): still noted as missing until one is fetched, and the
        next wait keeps growing if it hasn't got them."""
        listed = sorted(set(shas))
        now = datetime.now(timezone.utc)
        for at in range(0, len(listed), 500):
            self._s.execute(
                update(ServerLack)
                .where(ServerLack.sha256.in_(listed[at : at + 500]))
                .values(retry_at=now)
                .execution_options(synchronize_session=False)
            )
        self._s.flush()

    def forget_record_lacks(self, record_id: uuid.UUID) -> None:
        """`forget_lacks` for the files a record cites."""
        self.forget_lacks(
            self._s.scalars(
                select(FileReference.sha256).where(FileReference.record_id == record_id)
            ).all()
        )

    def ignored_missing(self) -> set[str]:
        """The files a person chose to stop being told are missing."""
        return set(self._s.scalars(select(IgnoredMissingFile.sha256)))

    def ignore_missing(self, shas: Iterable[str]) -> None:
        listed = sorted(set(shas) - self.ignored_missing())
        now = datetime.now(timezone.utc)
        self._s.add_all(IgnoredMissingFile(sha256=s, ignored_at=now) for s in listed)
        self._s.flush()

    def unignore_missing(self, shas: Iterable[str]) -> int:
        listed = sorted(set(shas))
        n = 0
        for at in range(0, len(listed), 500):
            n += (
                self._s.query(IgnoredMissingFile)
                .filter(IgnoredMissingFile.sha256.in_(listed[at : at + 500]))
                .delete(synchronize_session=False)
            )
        return n

    def kept_on_devices(
        self, shas: Iterable[str], stores: FileTypeRule | None = None
    ) -> dict[str, str | None]:
        """Of these files, those that stay on the devices that have them, each
        with why: None when every live record citing it holds it only in file
        fields set not to upload to the host (`upload_to_host` false), else the
        kind of file (`kind_of`) the authority doesn't store (`stores`, "Files
        this repo stores") that every other citation names it as. A file any
        record holds in an uploading field under a name the rule takes is not
        one, so it still goes. Nothing is read when no field is set that way
        and every file is stored."""
        rule = stores if stores is not None and not stores.everything else None
        off = {
            str(fid)
            for fid, rules in self._s.execute(
                select(Field.id, Field.restrictions).where(
                    Field.dtype.in_(("file", "file_list")),
                    Field.deleted_at.is_(None),
                )
            )
            if (rules or {}).get(UPLOAD_KEY) is False
        }
        if not off and rule is None:
            return {}
        cited = self.citing_records(shas)
        ids = list(cited)
        uploaded: set[str] = set()
        refused: dict[str, str] = {}
        for at in range(0, len(ids), 500):
            for rid, data in self._s.execute(
                select(Record.id, Record.data).where(Record.id.in_(ids[at : at + 500]))
            ):
                mine = cited[rid]
                for key, value in (data or {}).items():
                    if key in off:
                        continue
                    for sha, name in named_file_refs(value):
                        if sha not in mine:
                            continue
                        if rule is None or rule.takes(name):
                            uploaded.add(sha)
                        else:
                            refused.setdefault(sha, kind_of(name))
        return {
            sha: refused.get(sha) for sha in set().union(*cited.values()) - uploaded
        }

    def citing_records(self, shas: Iterable[str]) -> dict[uuid.UUID, set[str]]:
        """The live records citing any of these files, each with which."""
        listed = sorted(set(shas))
        out: dict[uuid.UUID, set[str]] = {}
        for at in range(0, len(listed), 500):
            for record_id, sha in self._s.execute(
                select(FileReference.record_id, FileReference.sha256)
                .join(Record, Record.id == FileReference.record_id)
                .where(
                    FileReference.sha256.in_(listed[at : at + 500]),
                    Record.deleted_at.is_(None),
                )
            ):
                if record_id is not None:
                    out.setdefault(record_id, set()).add(sha)
        return out

    def never_stored(self, shas: Iterable[str]) -> set[str]:
        """Of these files, those this project has no inventory row for on any
        drive: never stored here (as against stored once and since gone)."""
        listed = sorted(set(shas))
        had: set[str] = set()
        for at in range(0, len(listed), 500):
            had.update(
                self._s.scalars(
                    select(StoredObject.sha256)
                    .where(StoredObject.sha256.in_(listed[at : at + 500]))
                    .distinct()
                )
            )
        return set(listed) - had

    def collections_citing(self, shas: Iterable[str]) -> dict[uuid.UUID, int]:
        """The live records citing any of these files, counted by collection."""
        listed = sorted(set(shas))
        ids: dict[uuid.UUID, uuid.UUID] = {}
        for at in range(0, len(listed), 500):
            for record_id, dataset_id in self._s.execute(
                select(Record.id, Record.dataset_id)
                .join(FileReference, FileReference.record_id == Record.id)
                .where(
                    FileReference.sha256.in_(listed[at : at + 500]),
                    Record.deleted_at.is_(None),
                )
                .distinct()
            ):
                ids[record_id] = dataset_id
        counts: dict[uuid.UUID, int] = {}
        for dataset_id in ids.values():
            counts[dataset_id] = counts.get(dataset_id, 0) + 1
        return counts

    def received_since(
        self, cited: dict[uuid.UUID, set[str]], since: datetime
    ) -> set[tuple[uuid.UUID, str]]:
        """Of these (record -> files it cites), the (record, file) pairs a device
        sent since `since`: a change taken (applied or merged, never refused or
        held) whose entry added or changed that file on that record. One
        lookup per 500 records, through the ops' own index and the entries'
        feed position (`hub_seq`)."""
        from civex.domain.permissions import file_changes

        listed = sorted(cited)
        out: set[tuple[uuid.UUID, str]] = set()
        for at in range(0, len(listed), 500):
            rows = self._s.execute(
                select(AuditLog)
                .join(SyncOp, AuditLog.hub_seq == SyncOp.hub_seq)
                .where(
                    SyncOp.entity_id.in_(listed[at : at + 500]),
                    SyncOp.received_at >= since,
                    SyncOp.status.in_((APPLIED, MERGED)),
                    SyncOp.device_id.is_not(None),
                    AuditLog.entity_id == SyncOp.entity_id,
                )
            ).scalars()
            for entry in rows:
                for sha in file_changes(entry)[0] & cited.get(entry.entity_id, set()):
                    out.add((entry.entity_id, sha))
        return out

    def server_lacks_of(self, shas: set[str]) -> set[str]:
        """Of these files, those the authority said it hasn't got, when asked."""
        listed = sorted(shas)
        out: set[str] = set()
        for at in range(0, len(listed), 500):
            out.update(
                self._s.scalars(
                    select(ServerLack.sha256).where(
                        ServerLack.sha256.in_(listed[at : at + 500]),
                        ServerLack.damaged.is_(False),
                    )
                )
            )
        return out

    def _clear_lacks(self, shas: set[str]) -> None:
        listed = sorted(shas)
        for at in range(0, len(listed), 500):
            self._s.execute(
                delete(ServerLack)
                .where(ServerLack.sha256.in_(listed[at : at + 500]))
                .execution_options(synchronize_session=False)
            )

    def _not_here(  # type: ignore[no-untyped-def]
        self, collections: set[uuid.UUID] | None = None, lacks: str = "hide"
    ):
        """Files live records here own that no drive here is
        recorded to hold (a deleted record's files are fetched if it comes back
        and is opened, not in the background), each with a collection that
        uses it; with `collections`, only files records in those use. Releases
        are never synced, so what one keeps is not fetched.

        `lacks` says what to do with files the authority said it hasn't got:
        `hide` leaves out every one (and those a person ignored): what is
        downloading; `wait` leaves out those not yet due to be asked again:
        what a download pass may request; `only` is just the ones missing
        everywhere (less the ignored); `all` leaves out nothing."""
        stored = stored_files()
        record = Record.deleted_at.is_(None) & FileReference.record_id.is_not(None)
        if collections is not None:
            record = record & Record.dataset_id.in_(collections)
        query = (
            select(
                FileReference.sha256.label("sha"),
                # PostgreSQL has no min(uuid): pick one as text, cast back.
                cast(func.min(cast(Record.dataset_id, String)), Uuid).label("cid"),
                # When a record citing it last changed (for telling a file
                # still arriving from one that has stayed missing).
                func.max(Record.updated_at).label("latest"),
            )
            .outerjoin(Record, Record.id == FileReference.record_id)
            .outerjoin(stored, stored.c.sha == FileReference.sha256)
            .outerjoin(ServerLack, ServerLack.sha256 == FileReference.sha256)
            .where(stored.c.sha.is_(None), record)
        )
        if lacks == "wait":
            query = query.where(
                ServerLack.sha256.is_(None)
                | (ServerLack.retry_at <= datetime.now(timezone.utc))
            )
        elif lacks != "all":
            ignored = select(IgnoredMissingFile.sha256).where(
                IgnoredMissingFile.sha256 == FileReference.sha256
            )
            query = query.where(~ignored.exists())
            if lacks == "only":  # (a damaged one is not missing)
                query = query.where(
                    ServerLack.sha256.is_not(None) & ServerLack.damaged.is_(False)
                )
            elif lacks == "damaged":
                query = query.where(ServerLack.damaged.is_(True))
            else:
                query = query.where(ServerLack.sha256.is_(None))
        return query.group_by(FileReference.sha256).subquery()

    def files_not_here(
        self,
        after: str,
        limit: int,
        shas: list[str] | None = None,
        collections: set[uuid.UUID] | None = None,
    ) -> list[tuple[str, uuid.UUID | None]]:
        """Files the records here cite that no drive here
        holds (another device added them), in hash order after `after`, each
        with a collection that uses it (to choose the drive it is written to).
        With `shas`, only those (asked for by name, so whatever the authority
        said before); with `collections`, only files records in those
        collections use. Left out: files the authority said it hasn't got,
        until it is time to ask again."""
        q = self._not_here(collections, "all" if shas is not None else "wait")
        query = select(q.c.sha, q.c.cid).where(q.c.sha > after)
        if shas is None:
            rows = self._s.execute(query.order_by(q.c.sha).limit(limit))
            return [(sha, collection) for sha, collection in rows]
        # Asked about by name: a few hundred hashes to a query (a database
        # takes only so many bound values in one), in hash order throughout.
        listed = sorted({s for s in shas if s > after})
        out: list[tuple[str, uuid.UUID | None]] = []
        for at in range(0, len(listed), 500):
            if len(out) >= limit:
                break
            chunk = query.where(q.c.sha.in_(listed[at : at + 500]))
            rows = self._s.execute(chunk.order_by(q.c.sha).limit(limit - len(out)))
            out += [(sha, collection) for sha, collection in rows]
        return out

    def count_files_not_here(
        self, collections: set[uuid.UUID] | None = None, lacks: str = "hide"
    ) -> int:
        q = self._not_here(collections, lacks)
        return int(self._s.execute(select(func.count()).select_from(q)).scalar_one())

    def unprobed_files(self, after: str, limit: int) -> list[str]:
        """Files live records cite that no drive here holds and that the
        authority has neither said it holds nor said it lacks (nor a person
        ignored), in hash order after `after`: what a look at the server has
        yet to settle."""
        q = self._not_here(None, "hide")
        return list(
            self._s.scalars(
                select(q.c.sha)
                .where(
                    q.c.sha > after,
                    ~select(ServerFile.sha256)
                    .where(ServerFile.sha256 == q.c.sha)
                    .exists(),
                )
                .order_by(q.c.sha)
                .limit(limit)
            )
        )

    def count_files_lacked(self, since: datetime | None) -> tuple[int, int]:
        """(arriving, missing): the files live records here cite that no drive
        here holds and the authority said it hasn't got (less those a person
        ignored), split by whether a record citing one changed since `since`
        (the device that added it may still be uploading: arriving) or not
        (missing). `since` None: all are missing."""
        q = self._not_here(None, "only")
        new = (
            func.coalesce(func.sum(case((q.c.latest >= since, 1), else_=0)), 0)
            if since is not None
            else literal_column("0")
        )
        total, fresh = self._s.execute(select(func.count(), new).select_from(q)).one()
        return int(fresh), int(total) - int(fresh)

    def lacked_files(self) -> list[tuple[str, datetime | None]]:
        """The files `count_files_lacked` counts, each with when a record citing
        it last changed: those the authority lacks and no drive here holds."""
        q = self._not_here(None, "only")
        return [
            (sha, latest)
            for sha, latest in self._s.execute(select(q.c.sha, q.c.latest))
        ]

    def added_by(self, shas: list[str]) -> dict[str, str | None]:
        """Which device added each of these files (its name, as the authority
        stamped it; None when unknown, since a person's name is not a
        computer): the earliest history entry of a record citing it whose new
        side has it and old side hasn't. A few lookups per file, for the
        handful a person is told about (files nobody can fetch), never a list."""
        out: dict[str, str | None] = {}
        for sha in dict.fromkeys(shas):
            holders = [
                r
                for (r,) in self._s.execute(
                    select(FileReference.record_id).where(
                        FileReference.sha256 == sha,
                        FileReference.record_id.is_not(None),
                    )
                )
            ]
            out[sha] = None
            if not holders:
                continue
            for row in (
                self._s.query(AuditLog)
                .filter(AuditLog.entity_id.in_(holders))
                .order_by(*_WRITE_ORDER)
            ):
                old, new = entry_snapshots(row.old_data, row.new_data, row.delta)
                if sha in json.dumps(new or {}) and sha not in json.dumps(old or {}):
                    out[sha] = row.device
                    break
        return out

    def files_by_collection(self) -> dict[uuid.UUID, tuple[int, int, int]]:
        """Per live collection: the distinct files its records use that a drive
        here holds, their bytes, and the files that are only on the server (no
        drive here holds them). One grouped query over the catalog."""
        pairs = (
            select(Record.dataset_id.label("cid"), FileReference.sha256.label("sha"))
            .join(Record, Record.id == FileReference.record_id)
            .join(Dataset, Dataset.id == Record.dataset_id)
            .where(Dataset.deleted_at.is_(None), Record.deleted_at.is_(None))
            .distinct()
            .subquery()
        )
        stored = stored_files()
        here = stored.c.sha.is_not(None)
        rows = self._s.execute(
            select(
                pairs.c.cid,
                func.count().filter(here),
                func.coalesce(func.sum(stored.c.size).filter(here), 0),
                func.count().filter(stored.c.sha.is_(None)),
            )
            .select_from(pairs)
            .outerjoin(stored, stored.c.sha == pairs.c.sha)
            .group_by(pairs.c.cid)
        )
        return {cid: (int(n), int(b), int(r)) for cid, n, b, r in rows}

    def live_collections(self) -> dict[uuid.UUID, str]:
        """Every live collection, id to name."""
        return {
            i: n
            for i, n in self._s.execute(
                select(Dataset.id, Dataset.name).where(Dataset.deleted_at.is_(None))
            )
        }

    def files_here_of(self, collection: uuid.UUID) -> dict[str, int]:
        """The files a collection's records use that a drive here holds, with
        their size."""
        stored = stored_files()
        rows = self._s.execute(
            select(FileReference.sha256, stored.c.size)
            .join(Record, Record.id == FileReference.record_id)
            .join(stored, stored.c.sha == FileReference.sha256)
            .where(Record.dataset_id == collection)
            .distinct()
        )
        return {sha: int(size) for sha, size in rows}

    def used_by(self, shas: list[str], collections: set[uuid.UUID]) -> set[str]:
        """Of these files, those that records in these collections use."""
        out: set[str] = set()
        if not shas or not collections:
            return out
        for i in range(0, len(shas), 500):
            out |= {
                sha
                for (sha,) in self._s.execute(
                    select(FileReference.sha256)
                    .join(Record, Record.id == FileReference.record_id)
                    .where(
                        FileReference.sha256.in_(shas[i : i + 500]),
                        Record.dataset_id.in_(collections),
                    )
                    .distinct()
                )
            }
        return out

    def set_project_id(self, project_id: uuid.UUID) -> None:
        self._meta_row().project_id = project_id
        self._s.flush()

    def set_derived_from(self, origin: dict[str, Any]) -> None:
        self._meta_row().derived_from = dict(origin)
        self._s.flush()

    def dataset_created_seqs(self, ids: set[str]) -> dict[str, int]:
        """The feed number each of these collections' creation was given (those
        never numbered, seeded as they were, are left out). Looked up by the
        collections' own ids, which history is indexed by, never by scanning
        its kinds and actions."""
        found: dict[str, int] = {}
        wanted = sorted(ids)
        for at in range(0, len(wanted), 500):
            rows = (
                self._s.query(AuditLog.entity_id, func.min(AuditLog.hub_seq))
                .filter(
                    AuditLog.entity_id.in_(
                        [uuid.UUID(i) for i in wanted[at : at + 500]]
                    ),
                    AuditLog.entity_type == "dataset",
                    AuditLog.action == "create",
                    AuditLog.hub_seq.isnot(None),
                )
                .group_by(AuditLog.entity_id)
            )
            found.update({str(i): int(seq or 0) for i, seq in rows})
        return found

    def holds_anything(self) -> bool:
        """Whether there is at least one thing of any kind here, deleted ones
        included (one probe each, not a count)."""
        return any(
            self._s.query(model.id).limit(1).first() is not None
            for model in _MODELS.values()
        )

    def collection_trails(
        self, record_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, list[tuple[int, uuid.UUID | None, uuid.UUID | None]]]:
        """For each record, the numbered changes to it in order, each as `(its
        feed number, the collection it was in before it when the change says,
        the collection it was in after it)`, led by `(0, None, where its first
        change found it)`: where a note
        was judged to be at a given number. One lookup for all the records,
        reading only the collection fields (what `entry_collections` reads of an
        entry) and not the changes themselves."""
        trails: dict[
            uuid.UUID, list[tuple[int, uuid.UUID | None, uuid.UUID | None]]
        ] = {}
        wanted = sorted(record_ids)
        for at in range(0, len(wanted), 500):
            rows = (
                self._s.query(
                    AuditLog.entity_id,
                    AuditLog.hub_seq,
                    AuditLog.new_data["dataset_id"].as_string(),
                    AuditLog.old_data["dataset_id"].as_string(),
                    AuditLog.delta[("dataset_id", "before")].as_string(),
                    AuditLog.delta[("dataset_id", "after")].as_string(),
                )
                .filter(
                    AuditLog.entity_id.in_(wanted[at : at + 500]),
                    AuditLog.entity_type == "record",
                    AuditLog.hub_seq.isnot(None),
                    AuditLog.apply_state != "superseded",
                )
                .order_by(AuditLog.entity_id, AuditLog.hub_seq)
            )
            for rid, seq, new, old, moved_from, moved_to in rows:
                after = new or old
                if moved_from or moved_to:
                    after = moved_to or after
                elif old and new:
                    after = new
                trail = trails.setdefault(rid, [])
                if not trail:
                    # Before its first numbered change a record was where that
                    # change found it: a note made then is judged by that, not
                    # by where the record ended up.
                    before = (
                        (moved_from or old) if (moved_from or (old and new)) else after
                    )
                    trail.append((0, None, _uuid_or_none(before)))
                said = (moved_from or old) if (moved_from or (old and new)) else None
                trail.append((int(seq), _uuid_or_none(said), _uuid_or_none(after)))
        return trails

    def readable(self) -> set[str] | None:
        """The collections this device was last told it may read (None: not
        known yet)."""
        found = self._meta_row().readable
        return None if found is None else {str(c) for c in found}

    def set_readable(self, collections: set[str]) -> None:
        self._meta_row().readable = sorted(collections)
        self._s.flush()

    def stores_files(self) -> str:
        """The kinds of file the authority last said it stores ("" for every
        file, and before it has said)."""
        return self._meta_row().stores_files or ""

    def set_stores_files(self, accept: str) -> None:
        row = self._meta_row()
        if (row.stores_files or "") != accept:
            row.stores_files = accept or None
            self._s.flush()

    def record_ids_in(self, dataset: uuid.UUID) -> set[str]:
        """Every record held here in this collection, deleted ones included."""
        return {
            str(i)
            for (i,) in self._s.query(Record.id).filter(Record.dataset_id == dataset)
        }

    def note_record_id(self, note_id: uuid.UUID) -> uuid.UUID | None:
        """The record a note is on, whatever the session may see; None when
        there is no such note."""
        return (
            self._s.query(RecordNote.record_id)
            .filter(RecordNote.id == note_id)
            .scalar()
        )

    def note_snapshots(self, record_id: uuid.UUID) -> list[dict[str, Any]]:
        """Every note on this record (deleted ones too), as sync carries them."""
        rows = (
            self._s.query(RecordNote)
            .filter(RecordNote.record_id == record_id)
            .order_by(RecordNote.created_at, RecordNote.id)
            .all()
        )
        return self._dicts("note", rows)

    def set_cursor(self, seq: int, mark: str | None = None) -> None:
        """How far this copy has read, and which change that is, as the
        authority said (`log_mark`; None: it has not said)."""
        row = self._meta_row()
        row.cursor, row.log_mark = seq, mark
        self._s.flush()

    def copy_again(self) -> None:
        """This copy lacks what the authority kept: the next pull copies."""
        self._meta_row().log_mark = COPY_AGAIN
        self._s.flush()

    def feed_floor(self) -> int:
        """Authority: the floor as the database has it now, whatever this
        session read before."""
        floor = select(SyncMeta.feed_floor).where(SyncMeta.id == 1)
        return self._s.scalar(floor) or 0

    def log_mark(self, seq: int) -> str | None:
        """Authority: which change number `seq` is, as a device is told it (a
        digest: it may not see the change itself). None: no longer held."""
        id = self._s.scalar(select(AuditLog.id).where(AuditLog.hub_seq == seq))
        return hashlib.sha256(id.bytes).hexdigest()[:16] if id else None

    def numbers_held(self) -> list[int]:
        """Device: the numbers of the changes held here, in order."""
        q = select(AuditLog.hub_seq).where(AuditLog.hub_seq.is_not(None))
        return [n for n in self._s.scalars(q.order_by(AuditLog.hub_seq)) if n]

    def send_again_after(self, seq: int) -> int:
        """Device: the changes numbered after `seq` are not the authority's any
        more (it was restored from a backup): they are to be sent again under
        their own ids, whoever made them, so two devices sending one change
        send the same. Returns how many. None of them has seen more of the
        authority than `seq`."""
        done = self._s.execute(
            update(AuditLog)
            .where(
                AuditLog.hub_seq > seq,
                AuditLog.sync_state == "synced",
                AuditLog.apply_state == "applied",
            )
            .values(sync_state="pending")
            .execution_options(synchronize_session=False)
        ).rowcount  # type: ignore[attr-defined]
        self._expire_entries()
        return int(done or 0)

    def set_seeded_by(self, device_id: str) -> None:
        self._meta_row().seeded_by = device_id
        self._s.flush()

    def next_hub_seq(self) -> int:
        """The next number, taken atomically: the counter is incremented in the
        database, never read and written back, so two writers can't hand out the
        same one. The new number comes back from the same statement (where the
        database can say so), and the held row is told it, so taking one costs
        one statement and expires nothing else the session holds."""
        row = self._meta_row()
        statement = (
            update(SyncMeta)
            .where(SyncMeta.id == 1)
            .values(head_seq=SyncMeta.head_seq + 1)
        )
        if self._returning():
            new = self._s.execute(statement.returning(SyncMeta.head_seq)).scalar_one()
            set_committed_value(row, "head_seq", new)
            return int(new)
        self._s.execute(statement)
        self._s.expire_all()
        return self._meta_row().head_seq

    def _returning(self) -> bool:
        """Whether the database answers an UPDATE with the row (PostgreSQL, and
        SQLite from 3.35)."""
        return bool(self._s.get_bind().dialect.update_returning)

    def head_seq(self) -> int:
        return self._meta_row().head_seq

    def lock_feed(self) -> None:
        """Hold the feed's counter until this transaction ends, so whoever
        takes it next waits: a row lock on PostgreSQL, the write lock on
        SQLite (a write that changes nothing still takes it)."""
        row = self._meta_row()
        statement = (
            update(SyncMeta).where(SyncMeta.id == 1).values(head_seq=SyncMeta.head_seq)
        )
        if self._returning():
            # The counter as it is once the lock is ours (another push may have
            # moved it while this one waited), so what is held is current.
            held = self._s.execute(statement.returning(SyncMeta.head_seq)).scalar_one()
            set_committed_value(row, "head_seq", held)
        else:
            self._s.execute(statement)
            self._s.expire(row)

    def record_outcome(self, error: str | None) -> None:
        row = self._meta_row()
        now = datetime.now(timezone.utc)
        if error is None:
            row.last_synced_at = now
            row.last_error = None
            row.last_error_at = None
        else:
            row.last_error = error[:2000]
            row.last_error_at = now
        self._s.flush()

    def clear_error(self) -> None:
        row = self._meta_row()
        row.last_error = None
        row.last_error_at = None
        self._s.flush()

    # ------------------------------------------------------------------
    # Devices (authority)
    # ------------------------------------------------------------------

    def add_device(self, name: str, device_id: str, public_key: str) -> SyncDeviceDTO:
        row = SyncDevice(name=name, device_id=device_id, public_key=public_key)
        self._s.add(row)
        self._s.flush()
        return _device_dto(row)

    def list_devices(self) -> list[SyncDeviceDTO]:
        rows = self._s.query(SyncDevice).order_by(SyncDevice.created_at).all()
        return [_device_dto(r) for r in rows]

    def _live_devices(self):
        return self._s.query(SyncDevice).filter(SyncDevice.revoked_at.is_(None))

    def device_named(self, name: str) -> SyncDeviceDTO | None:
        row = self._live_devices().filter_by(name=name).first()
        return _device_dto(row) if row else None

    def live_device(self, device_id: str) -> SyncDeviceDTO | None:
        row = self._live_devices().filter_by(device_id=device_id).first()
        return _device_dto(row) if row else None

    def get_device(self, id: uuid.UUID) -> SyncDeviceDTO | None:
        row = self._s.get(SyncDevice, id)
        return _device_dto(row) if row else None

    def revoke_device(self, name: str) -> bool:
        row = self._live_devices().filter_by(name=name).first()
        if row is None:
            return False
        row.revoked_at = datetime.now(timezone.utc)
        self._s.flush()
        return True

    def set_may_publish(self, name: str, allowed: bool) -> bool:
        row = self._live_devices().filter_by(name=name).first()
        if row is None:
            return False
        row.may_publish = allowed
        self._s.flush()
        return True

    def touch_device(self, id: uuid.UUID) -> None:
        row = self._s.get(SyncDevice, id)
        if row is not None:
            row.last_seen_at = datetime.now(timezone.utc)
            self._s.flush()

    def add_invite(
        self, name: str, code_hash: str, expires_at: datetime
    ) -> SyncInviteDTO:
        row = SyncInvite(name=name, code_hash=code_hash, expires_at=expires_at)
        self._s.add(row)
        self._s.flush()
        return _invite_dto(row)

    # -- devices asking to join, for a person to approve -----------------------

    def add_login_request(
        self,
        user_code: str,
        device_hash: str,
        device_id: str,
        public_key: str,
        expires_at: datetime,
    ) -> LoginRequestDTO:
        row = SyncLoginRequest(
            user_code=user_code,
            device_hash=device_hash,
            device_id=device_id,
            public_key=public_key,
            expires_at=expires_at,
        )
        self._s.add(row)
        self._s.flush()
        return _login_dto(row)

    def login_by_device_hash(self, device_hash: str) -> LoginRequestDTO | None:
        row = self._s.query(SyncLoginRequest).filter_by(device_hash=device_hash).first()
        return _login_dto(row) if row else None

    def _waiting_logins(self):
        return self._s.query(SyncLoginRequest).filter(
            SyncLoginRequest.approved_at.is_(None),
            SyncLoginRequest.denied_at.is_(None),
            SyncLoginRequest.expires_at > datetime.now(timezone.utc),
        )

    def login_waiting(self, user_code: str) -> LoginRequestDTO | None:
        """The request showing this code that is still waiting (the newest, if
        a code was ever reused)."""
        row = (
            self._waiting_logins()
            .filter_by(user_code=user_code)
            .order_by(SyncLoginRequest.created_at.desc())
            .first()
        )
        return _login_dto(row) if row else None

    def pending_logins(self) -> list[LoginRequestDTO]:
        rows = self._waiting_logins().order_by(SyncLoginRequest.created_at).all()
        return [_login_dto(r) for r in rows]

    def settle_login(self, id: uuid.UUID, name: str | None, approved: bool) -> None:
        row = self._s.get(SyncLoginRequest, id)
        if row is None:
            return
        now = datetime.now(timezone.utc)
        if approved:
            row.approved_at, row.name = now, name
        else:
            row.denied_at = now
        self._s.flush()

    def invite_by_hash(self, code_hash: str) -> SyncInviteDTO | None:
        row = self._s.query(SyncInvite).filter_by(code_hash=code_hash).first()
        return _invite_dto(row) if row else None

    def _pending_invites(self):
        return self._s.query(SyncInvite).filter(
            SyncInvite.used_at.is_(None),
            SyncInvite.revoked_at.is_(None),
            SyncInvite.expires_at > datetime.now(timezone.utc),
        )

    def pending_invites(self) -> list[SyncInviteDTO]:
        rows = self._pending_invites().order_by(SyncInvite.created_at).all()
        return [_invite_dto(r) for r in rows]

    def use_invite(self, id: uuid.UUID) -> bool:
        """Mark it used, if nobody has: one conditional write, so of two joins
        at once only one takes it."""
        taken = self._s.execute(
            update(SyncInvite)
            .where(SyncInvite.id == id, SyncInvite.used_at.is_(None))
            .values(used_at=datetime.now(timezone.utc))
        )
        return taken.rowcount == 1  # type: ignore[attr-defined]

    def cancel_invite(self, name: str) -> bool:
        rows = self._pending_invites().filter_by(name=name).all()
        for row in rows:
            row.revoked_at = datetime.now(timezone.utc)
        self._s.flush()
        return bool(rows)

    def authority_key(self) -> str | None:
        return self._meta_row().authority_key

    def set_authority_key(self, key: str) -> None:
        self._meta_row().authority_key = key
        self._s.flush()

    # ------------------------------------------------------------------
    # What an authority has been sent
    # ------------------------------------------------------------------

    @contextmanager
    def push_scope(self, entries: Iterable[SyncEntry]) -> Iterator[None]:
        """For the length of one push, with the feed's lock held (so nothing
        else writes these): what the push will ask of the database one thing
        at a time is read once, and kept current by the writes that follow.

        - which changes were sent before (`get_op`, `save_op`, `drop_op`);
        - the feed's own row, held (the session keeps rows only while something
          refers to them) and read afresh once the lock is ours;
        - the records the changes name, in one query, locked (`FOR UPDATE`
          where the database has it, so an edit made on this instance itself
          can't slip in between reading a record and writing it back); those
          not there are known to be absent, so `snapshot` and `apply_snapshot`
          don't look for each again;
        - which of the things were deleted for good (`purged_after`)."""
        batch = list(entries)
        wanted = list(dict.fromkeys(e.id for e in batch))
        known: dict[uuid.UUID, OpResult | None] = {i: None for i in wanted}
        for at in range(0, len(wanted), 500):
            for row in self._s.scalars(
                select(SyncOp).where(SyncOp.op_id.in_(wanted[at : at + 500]))
            ):
                known[row.op_id] = self._op_result(row)
        known.update(self._taken_before([i for i, r in known.items() if r is None]))
        pinned = self._meta_row()
        self._s.refresh(pinned)
        record_ids = sorted(
            {e.entity_id for e in batch if e.entity_type == "record"}
        )  # in id order, so the locks are taken in one order
        held: list[Record] = []
        absent = set(record_ids)
        for at in range(0, len(record_ids), 500):
            for record in self._s.scalars(
                select(Record)
                .where(Record.id.in_(record_ids[at : at + 500]))
                .order_by(Record.id)  # one lock order, whoever else locks records
                .with_for_update(of=Record)
            ):
                held.append(record)
                absent.discard(record.id)
        purged = self._purges_of({e.entity_id for e in batch})
        # Only now that everything was read: nothing is left set if it failed.
        self._purged = purged
        self._ops, self._absent, self._held, self._meta_held = (
            known,
            absent,
            held,
            pinned,
        )
        self._wanted, self._stale = record_ids, False
        try:
            yield
        finally:
            self._ops = self._absent = self._meta_held = None
            self._held, self._purged = [], {}

    def forget_held(self) -> None:
        """What a push read at its start is read again when next needed: the
        records it held, the feed's row, and which records were absent. Called
        after a change that can reach other records than the one it names (a
        delete or a move takes children with it, in bulk statements the session
        doesn't see) and after a savepoint was rolled back (which undoes
        counters and bulk writes the session didn't track)."""
        for record in self._held:
            if record in self._s:  # not one the session has let go of
                self._s.expire(record)
        if self._told_ids:
            for _, record in session_records(self._s, self._told_ids):
                self._s.expire(record)
            self._told_ids.clear()
        if self._meta_held is not None and self._meta_held in self._s:
            self._s.expire(self._meta_held)
        if self._absent is not None:
            self._absent = set()  # look for them again
            self._stale = True

    @staticmethod
    def _op_result(row: SyncOp) -> OpResult:
        return OpResult(
            op_id=row.op_id,
            status=row.status,
            message=row.message,
            conflicts=list(row.conflicts or []),
            hub_seq=row.hub_seq,
            already_done=bool(row.already_done),
        )

    def get_op(self, op_id: uuid.UUID) -> OpResult | None:
        if self._ops is not None and op_id in self._ops:
            return self._ops[op_id]
        row = self._s.get(SyncOp, op_id)
        if row is None:
            return self._taken_before([op_id]).get(op_id)
        return self._op_result(row)

    def _taken_before(self, op_ids: list[uuid.UUID]) -> dict[uuid.UUID, OpResult]:
        """Of these changes with no `sync_ops` row, those taken here before
        their row was pruned (`prune_ops`): their entry is in the log under the
        change's own id, numbered and settled. Answered as applied, with that
        number (a merged or conflicting answer says more, so those are never
        pruned)."""
        found: dict[uuid.UUID, OpResult] = {}
        for at in range(0, len(op_ids), 500):
            for id, seq in self._s.execute(
                select(AuditLog.id, AuditLog.hub_seq).where(
                    AuditLog.id.in_(op_ids[at : at + 500]),
                    AuditLog.hub_seq.is_not(None),
                    AuditLog.apply_state.in_(("applied", "superseded")),
                )
            ):
                found[id] = OpResult(op_id=id, status=APPLIED, hub_seq=seq)
        return found

    def prune_ops(self, before: datetime, chunk: int) -> Iterator[int]:
        """Forget the answers to changes received before `before` that were
        taken as sent or refused, a chunk of `sync_ops` at a time in id order
        (it has no index by age): yields how many each chunk dropped, when it
        dropped any, so the caller commits. One sent again is still answered
        (`_taken_before`). Merged and conflicting answers, answers that carry
        findings (an applied change's values that break a rule, which the
        device flags), and deletes that found the record already deleted
        (history shows who got there first from them), are kept."""
        after: uuid.UUID | None = None
        while True:
            q = select(SyncOp.op_id).order_by(SyncOp.op_id).limit(chunk)
            if after is not None:
                q = q.where(SyncOp.op_id > after)
            ids = list(self._s.scalars(q))
            if not ids:
                return
            after = ids[-1]
            gone = self._s.execute(
                delete(SyncOp)
                .where(
                    SyncOp.op_id.in_(ids),
                    SyncOp.received_at < before,
                    SyncOp.status.not_in((MERGED, CONFLICT)),
                    SyncOp.already_done.is_(False),
                    or_(
                        SyncOp.status != APPLIED,  # refused: judged again if sent
                        SyncOp.conflicts.is_(None),
                        cast(SyncOp.conflicts, String).in_(("[]", "null")),
                    ),
                )
                .execution_options(synchronize_session=False)
            ).rowcount  # type: ignore[attr-defined]
            if gone:
                yield gone

    def save_op(
        self,
        entry: SyncEntry,
        result: OpResult,
        device_id: str | None,
        device_name: str | None,
    ) -> None:
        self._s.add(
            SyncOp(
                op_id=entry.id,
                device_id=device_id,
                device_name=device_name,
                entity_type=entry.entity_type,
                entity_id=entry.entity_id,
                status=result.status,
                message=result.message,
                conflicts=result.conflicts,
                hub_seq=result.hub_seq,
                already_done=result.already_done,
            )
        )
        self._s.flush()
        if self._ops is not None:
            self._ops[entry.id] = result

    def _purges_of(
        self, things: set[uuid.UUID]
    ) -> dict[uuid.UUID, dict[uuid.UUID | None, int]]:
        """Those of these that were deleted for good: the number of the last
        such delete from each device."""
        found: dict[uuid.UUID, dict[uuid.UUID | None, int]] = {}
        ids = list(things)
        for at in range(0, len(ids), 500):
            for thing, device, seq in self._s.execute(
                select(
                    AuditLog.entity_id, AuditLog.device_id, func.max(AuditLog.hub_seq)
                )
                .where(
                    AuditLog.entity_id.in_(ids[at : at + 500]),
                    AuditLog.action == "purge",
                    AuditLog.hub_seq.is_not(None),
                    AuditLog.apply_state != "superseded",
                )
                .group_by(AuditLog.entity_id, AuditLog.device_id)
            ):
                found.setdefault(thing, {})[device] = seq or 0
        return found

    def purged_after(self, entry: SyncEntry, device_id: str | None) -> bool:
        """Whether the thing this change of the push makes was deleted for good
        by anyone but `device_id`, which sends it, and whoever made it had not seen that (`base_seq`).
        They had it from here, so the change was taken once, whatever is still
        known of its answer (`prune_ops`). One made again on purpose has seen
        the delete; a device's own are sent in the order made."""
        sender = _uuid_or_none(device_id)
        return any(
            seq > (entry.base_seq or 0)
            for device, seq in self._purged.get(entry.entity_id, {}).items()
            if device is None or device != sender
        )

    def record_absent(self, id: uuid.UUID) -> bool:
        """Whether this push has found no record with this id (so a lookup of
        it would find nothing)."""
        if self._absent is None:
            return False
        if self._stale:
            self._stale = False
            present: set[uuid.UUID] = set()
            for at in range(0, len(self._wanted), 500):
                present.update(
                    self._s.scalars(
                        select(Record.id).where(
                            Record.id.in_(self._wanted[at : at + 500])
                        )
                    )
                )
            self._absent = set(self._wanted) - present
        return id in self._absent

    def reserve_hub_seqs(self, count: int) -> int:
        """Take `count` consecutive numbers in one statement; the first is
        returned. What `next_hub_seq` does, for a batch."""
        row = self._meta_row()
        statement = (
            update(SyncMeta)
            .where(SyncMeta.id == 1)
            .values(head_seq=SyncMeta.head_seq + count)
        )
        if self._returning():
            new = self._s.execute(statement.returning(SyncMeta.head_seq)).scalar_one()
            set_committed_value(row, "head_seq", new)
            return int(new) - count + 1
        self._s.execute(statement)
        self._s.expire_all()
        return self._meta_row().head_seq - count + 1

    def insert_records(self, states: list[dict[str, Any]]) -> None:
        """Make these records exist, none of them held: what `apply_snapshot`
        does for each, in a few statements (its references too, which the ORM
        writes through a hook this skips). Values are read as `apply_snapshot`
        reads them (`record_values`), so one that can't be raises before
        anything is written."""
        if not states:
            return
        every = [record_values(state) for state in states]
        # A record goes in after the record it sits under (one of these, or
        # one held): written level by level, each level in groups of rows that
        # fill the same columns.
        depth: dict[uuid.UUID, int] = {}
        levels: dict[int, dict[frozenset[str], list[dict[str, Any]]]] = {}
        for values in every:
            above = values.get("parent_record_id")
            level = depth[above] + 1 if above in depth else 0
            depth[values["id"]] = level
            levels.setdefault(level, {}).setdefault(frozenset(values), []).append(
                values
            )
        self._s.flush()
        conn = self._s.connection()
        for level in sorted(levels):
            for rows in levels[level].values():
                conn.execute(insert(Record), rows)
        insert_record_refs(conn, [(v["id"], v.get("data")) for v in every])
        if self._absent is not None:
            self._absent.difference_update(v["id"] for v in every)

    def live_children(self, ids: list[uuid.UUID]) -> set[uuid.UUID]:
        """Which of these records have a live record directly beneath them."""
        found: set[uuid.UUID] = set()
        for at in range(0, len(ids), _ID_CHUNK):
            found.update(
                p
                for p in self._s.scalars(
                    select(Record.parent_record_id)
                    .where(
                        Record.parent_record_id.in_(ids[at : at + _ID_CHUNK]),
                        Record.deleted_at.is_(None),
                    )
                    .distinct()
                )
                if p is not None
            )
        return found

    def soft_delete_records(self, items: list[tuple[uuid.UUID, datetime]]) -> None:
        """`soft_delete` of each of these records, which are live and have no
        record to take with them: one UPDATE per distinct stamp and chunk of
        ids. A record already deleted ends deleted at the stamp, one not here is
        left. Not an edit: each keeps the date it was last changed. The records
        the session holds are told, so they are not read again."""
        by_stamp: dict[datetime, list[uuid.UUID]] = {}
        for rid, stamp in items:
            by_stamp.setdefault(stamp, []).append(rid)
        self._s.flush()
        for stamp, ids in by_stamp.items():
            for at in range(0, len(ids), _ID_CHUNK):
                self._s.execute(
                    update(Record)
                    .where(Record.id.in_(ids[at : at + _ID_CHUNK]))
                    .values(deleted_at=stamp, updated_at=Record.updated_at)
                    .execution_options(synchronize_session=False)
                )
        self._told(dict(items))

    def restore_records(self, ids: list[uuid.UUID]) -> None:
        """`restore` of each of these records (deleted, nothing else to bring
        back): one UPDATE per chunk of ids, each keeping the date it was last
        changed."""
        self._s.flush()
        for at in range(0, len(ids), _ID_CHUNK):
            self._s.execute(
                update(Record)
                .where(Record.id.in_(ids[at : at + _ID_CHUNK]))
                .values(deleted_at=None, updated_at=Record.updated_at)
                .execution_options(synchronize_session=False)
            )
        self._told({rid: None for rid in ids})

    def _told(self, stamps: dict[uuid.UUID, datetime | None]) -> None:
        """Records a bulk UPDATE just deleted or restored: the ones the session
        has are set to say so (no read), so nothing else of what the push holds
        is stale and `forget_held` is not needed (a rolled-back savepoint expires
        them again, see `forget_held`)."""
        self._told_ids.update(stamps)
        for id, record in session_records(self._s, stamps):
            set_committed_value(record, "deleted_at", stamps[id])

    def insert_entries(self, rows: list[tuple[SyncEntry, int]]) -> None:
        """Keep entries made elsewhere (each with its number), as
        `insert_entry` does, in one statement; none belongs to a batch."""
        if not rows:
            return
        for e, _ in rows:
            note_change(self._s, e.entity_type, e.entity_id, e.old_data, e.new_data)
        self._s.flush()
        conn = self._s.connection()
        # An entry of a batch (a bulk delete's) names it: made once, here.
        batches = {e.batch.id: e.batch for e, _ in rows if e.batch is not None}
        if batches:
            known = set(
                self._s.scalars(
                    select(AuditBatch.id).where(AuditBatch.id.in_(list(batches)))
                )
            )
            fresh = [
                {
                    "id": b.id,
                    "kind": b.kind,
                    "label": b.label,
                    "ref": b.ref,
                    "created_at": _parse(b.created_at),
                }
                for i, b in batches.items()
                if i not in known
            ]
            if fresh:
                conn.execute(insert(AuditBatch), fresh)
        conn.execute(
            insert(AuditLog),
            [
                {
                    "id": e.id,
                    "action": e.action,
                    "entity_type": e.entity_type,
                    "entity_id": e.entity_id,
                    "old_data": e.old_data,
                    "new_data": e.new_data,
                    "delta": e.delta,
                    "format": _format_of(e),
                    "base_seq": e.base_seq,
                    "op_id": uuid.UUID(e.op) if e.op else None,
                    "timestamp": _parse(e.timestamp),
                    "batch_id": e.batch.id if e.batch is not None else None,
                    "actor": e.actor,
                    "device": e.device,
                    "device_id": uuid.UUID(e.device_id) if e.device_id else None,
                    "hlc": e.hlc,
                    "hub_seq": seq,
                    "sync_state": "synced",
                    "apply_state": "applied",
                }
                for e, seq in rows
            ],
        )
        newest_stamp.note_many(self._s, [e.hlc for e, _ in rows])

    # ------------------------------------------------------------------
    # A pulled page of record changes, applied as a set (`SyncService._run`)
    # ------------------------------------------------------------------

    def existing_entry_ids(self, ids: list[uuid.UUID]) -> set[uuid.UUID]:
        """Which of these history entries are here: `has_entry` for many."""
        found: set[uuid.UUID] = set()
        for at in range(0, len(ids), 500):
            found.update(
                self._s.scalars(
                    select(AuditLog.id).where(AuditLog.id.in_(ids[at : at + 500]))
                )
            )
        return found

    def record_entries_after(self, wanted: dict[uuid.UUID, int]) -> set[uuid.UUID]:
        """Of these records (each with the number of the change that is arriving
        for it), the ones that already have a numbered change of their own from
        that number on, or one that waits: what `numbered_entries` would read,
        for many at once. Those are applied one at a time (the steps after the
        arriving one are taken again after it, those that wait before it)."""
        if not wanted:
            return set()
        low = min(wanted.values())
        ids = list(wanted)
        found: set[uuid.UUID] = set()
        for at in range(0, len(ids), 500):
            rows = self._s.execute(
                select(
                    AuditLog.entity_id, AuditLog.hub_seq, AuditLog.apply_state
                ).where(
                    AuditLog.entity_type == "record",
                    AuditLog.entity_id.in_(ids[at : at + 500]),
                    AuditLog.hub_seq.is_not(None),
                    or_(AuditLog.hub_seq >= low, AuditLog.apply_state == "held"),
                    AuditLog.apply_state.notin_(("superseded", "arriving", "arrhold")),
                )
            )
            found.update(
                i for i, seq, s in rows if s == "held" or (seq or 0) >= wanted[i]
            )
        return found

    def insert_pulled_entries(self, entries: list[SyncEntry]) -> None:
        """`insert_entry` (as applied, synced, each with its number) for many, in
        a few statements: the history rows of changes from the authority that
        are applied here at once. Their batches are made once."""
        if not entries:
            return
        for e in entries:
            note_change(self._s, e.entity_type, e.entity_id, e.old_data, e.new_data)
        self._s.flush()
        conn = self._s.connection()
        batches = {e.batch.id: e.batch for e in entries if e.batch is not None}
        if batches:
            ids = list(batches)
            have = set(
                self._s.scalars(select(AuditBatch.id).where(AuditBatch.id.in_(ids)))
            )
            fresh = [
                {
                    "id": b.id,
                    "kind": b.kind,
                    "label": b.label,
                    "ref": b.ref,
                    "created_at": _parse(b.created_at),
                }
                for i, b in batches.items()
                if i not in have
            ]
            if fresh:
                conn.execute(insert(AuditBatch), fresh)
        conn.execute(
            insert(AuditLog),
            [
                {
                    "id": e.id,
                    "action": e.action,
                    "entity_type": e.entity_type,
                    "entity_id": e.entity_id,
                    "old_data": e.old_data,
                    "new_data": e.new_data,
                    "delta": e.delta,
                    "format": _format_of(e),
                    "base_seq": e.base_seq,
                    "op_id": uuid.UUID(e.op) if e.op else None,
                    "timestamp": _parse(e.timestamp),
                    "batch_id": e.batch.id if e.batch is not None else None,
                    "actor": e.actor,
                    "device": e.device,
                    "device_id": uuid.UUID(e.device_id) if e.device_id else None,
                    "hlc": e.hlc,
                    "hub_seq": e.hub_seq,
                    "sync_state": "synced",
                    "apply_state": "applied",
                }
                for e in entries
            ],
        )
        newest_stamp.note_many(self._s, [e.hlc for e in entries])

    def record_rows(
        self, ids: list[uuid.UUID]
    ) -> tuple[dict[uuid.UUID, Any], dict[uuid.UUID, dict[str, Any]]]:
        """The records of these ids that are here (deleted ones too), and each
        as `snapshot` gives it, in one query."""
        rows: dict[uuid.UUID, Any] = {}
        for at in range(0, len(ids), 500):
            rows.update(
                {
                    r.id: r
                    for r in self._s.query(Record).filter(
                        Record.id.in_(ids[at : at + 500])
                    )
                }
            )
        listed = list(rows.values())
        return rows, {
            r.id: d for r, d in zip(listed, self._dicts("record", listed), strict=True)
        }

    def apply_record_states(
        self,
        rows: dict[uuid.UUID, Any],
        states: list[tuple[uuid.UUID, dict[str, Any]]],
    ) -> None:
        """What `SyncApplier.apply_state` does for each of these records (the
        row from `record_rows`, or None), for all of them. A record that is not
        here is made; one that is here is set field by field the way
        `apply_snapshot` sets it (only what differs is written, so the
        database's own triggers see what they would see for one at a time)."""
        made: list[dict[str, Any]] = []
        for rid, state in states:
            row = rows.get(rid)
            if row is None:
                made.append(state)
                continue
            values = record_values(state)
            was, now = row.deleted_at is not None, bool(state.get("deleted_at"))
            if was and not now:
                row.deleted_at = None
                flag_modified(row, "updated_at")
            elif now and not was:
                stamp = datetime.fromisoformat(str(state["deleted_at"]))
                row.deleted_at = (
                    stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
                )
                flag_modified(row, "updated_at")
            for name, value in values.items():
                setattr(row, name, value)
            if "updated_at" in values:
                flag_modified(row, "updated_at")
        self._s.flush()
        self.insert_records(made)

    def forget_records_lacks(self, record_ids: list[uuid.UUID]) -> None:
        """`forget_record_lacks` for many records."""
        shas: set[str] = set()
        for at in range(0, len(record_ids), 500):
            shas.update(
                self._s.scalars(
                    select(FileReference.sha256).where(
                        FileReference.record_id.in_(record_ids[at : at + 500])
                    )
                )
            )
        if shas:
            self.forget_lacks(shas)

    def save_ops(
        self,
        items: list[tuple[SyncEntry, OpResult]],
        device_id: str | None,
        device_name: str | None,
    ) -> None:
        """`save_op` for several, in one statement."""
        if not items:
            return
        self._s.flush()
        self._s.connection().execute(
            insert(SyncOp),
            [
                {
                    "op_id": entry.id,
                    "device_id": device_id,
                    "device_name": device_name,
                    "entity_type": entry.entity_type,
                    "entity_id": entry.entity_id,
                    "status": result.status,
                    "message": result.message,
                    "conflicts": result.conflicts,
                    "hub_seq": result.hub_seq,
                    "already_done": result.already_done,
                }
                for entry, result in items
            ],
        )
        if self._ops is not None:
            for entry, result in items:
                self._ops[entry.id] = result

    def drop_op(self, op_id: uuid.UUID) -> None:
        """Forget an op that is to be tried again (it was deferred)."""
        row = self._s.get(SyncOp, op_id)
        if row is not None:
            self._s.delete(row)
            self._s.flush()
        if self._ops is not None and op_id in self._ops:
            self._ops[op_id] = None

    # ------------------------------------------------------------------
    # Conflicts
    # ------------------------------------------------------------------

    def add_conflict(
        self,
        *,
        kind: str,
        entity_type: str,
        entity_id: uuid.UUID,
        field: str | None,
        yours: Any,
        theirs: Any,
        op_id: uuid.UUID | None,
        device_name: str | None,
        message: str | None,
        base: Any = None,
        theirs_actor: str | None = None,
        theirs_at: str | None = None,
        theirs_device: str | None = None,
        code: str | None = None,
    ) -> SyncConflictDTO:
        row = SyncConflict(
            code=code,
            kind=kind,
            entity_type=entity_type,
            entity_id=entity_id,
            field=field,
            yours=yours,
            theirs=theirs,
            base=base,
            theirs_actor=theirs_actor,
            theirs_device=theirs_device,
            theirs_at=_parse(theirs_at),
            op_id=op_id,
            device_name=device_name,
            message=message,
        )
        self._s.add(row)
        self._s.flush()
        return _conflict_dto(row)

    def has_conflict(self, op_id: uuid.UUID, field: str | None, kind: str) -> bool:
        return (
            self._s.query(SyncConflict.id)
            .filter_by(op_id=op_id, field=field, kind=kind)
            .first()
            is not None
        )

    def list_conflicts(
        self,
        status: str | None = "open",
        limit: int = 200,
        offset: int = 0,
        entity_id: uuid.UUID | None = None,
    ) -> list[SyncConflictDTO]:
        q = self._s.query(SyncConflict)
        if status:
            q = q.filter_by(status=status)
        if entity_id:
            q = q.filter(SyncConflict.entity_id == entity_id)
        rows = q.order_by(SyncConflict.created_at.desc()).offset(offset).limit(limit)
        return [_conflict_dto(r) for r in rows]

    def count_conflicts(self, status: str | None = "open") -> int:
        q = self._s.query(func.count(SyncConflict.id))
        if status:
            q = q.filter(SyncConflict.status == status)
        return q.scalar() or 0

    def get_conflict(self, id: uuid.UUID) -> SyncConflictDTO | None:
        row = self._s.get(SyncConflict, id)
        return _conflict_dto(row) if row else None

    def last_change(
        self, kind: str, entity_id: uuid.UUID, path: str | None
    ) -> tuple[str | None, str | None, str | None]:
        """Who last changed a value of a thing, through which device, and when
        (actor, device, ISO time): the
        latest numbered entry whose before and after differ at `path`, or the
        latest entry of any kind when `path` is None. What a conflict says about
        the value that stayed."""
        rows = (
            self._s.query(AuditLog)
            .filter(
                AuditLog.entity_type == kind,
                AuditLog.entity_id == entity_id,
                # The state the authority settles on is written under this name:
                # it is nobody's edit.
                or_(AuditLog.actor.is_(None), AuditLog.actor != "sync"),
            )
            .order_by(*(c.desc() for c in _WRITE_ORDER))
            .limit(50)
            .all()
        )
        for row in rows:
            old, new = entry_snapshots(row.old_data, row.new_data, row.delta)
            if path is None or value_at(old, path) != value_at(new, path):
                return row.actor, row.device, _iso(row.timestamp)
        return None, None, None

    def resolve_conflict(self, id: uuid.UUID, resolution: str) -> None:
        row = self._s.get(SyncConflict, id)
        if row is None:
            raise NotFoundError(f"Conflict '{id}' not found")
        row.status = "resolved"
        row.resolution = resolution
        row.resolved_at = datetime.now(timezone.utc)
        self._s.flush()

    def mark_retrying(self, id: uuid.UUID) -> None:
        """An open refusal whose change has been sent again: still open (it
        isn't settled until the authority answers), saying it is on its way."""
        row = self._s.get(SyncConflict, id)
        if row is None:
            raise NotFoundError(f"Conflict '{id}' not found")
        row.resolution = "retrying"
        self._s.flush()

    def note_auto_retry(self, id: uuid.UUID) -> None:
        """A refusal has been sent again by the device itself: counted, and
        timed, so the next try waits longer."""
        row = self._s.get(SyncConflict, id)
        if row is None:
            return
        row.retries = (row.retries or 0) + 1
        row.retried_at = datetime.now(timezone.utc)
        self._s.flush()

    def renew_refusal(
        self,
        id: uuid.UUID,
        op_id: uuid.UUID,
        message: str | None,
        yours: Any,
        theirs: Any = None,
        field: str | None = None,
        code: str | None = None,
    ) -> None:
        """The same thing refused again: the open item says so (the latest
        change and why), rather than another item beside it."""
        row = self._s.get(SyncConflict, id)
        if row is None:
            return
        row.code = code
        row.op_id = op_id
        row.message = message
        row.yours, row.theirs = yours, theirs
        row.field = field
        row.resolution = None
        row.created_at = datetime.now(timezone.utc)
        self._s.flush()

    def conflicts_of_ops(self, op_ids: list[uuid.UUID]) -> list[SyncConflictDTO]:
        """Every conflict, open or settled, that came from one of these changes."""
        if not op_ids:
            return []
        rows = (
            self._s.query(SyncConflict)
            .filter(SyncConflict.op_id.in_(op_ids))
            .order_by(SyncConflict.created_at)
        )
        return [_conflict_dto(r) for r in rows]

    def find_open_conflicts(
        self,
        *,
        ids: list[uuid.UUID] | None = None,
        kind: str | None = None,
        entity_id: uuid.UUID | None = None,
    ) -> list[SyncConflictDTO]:
        """Every open conflict matching all that is given, oldest first and with no
        page limit (a bulk settle must reach them all, not the first screenful)."""
        q = self._s.query(SyncConflict).filter_by(status="open")
        if ids is not None:
            q = q.filter(SyncConflict.id.in_(ids))
        if kind:
            q = q.filter(SyncConflict.kind == kind)
        if entity_id:
            q = q.filter(SyncConflict.entity_id == entity_id)
        return [_conflict_dto(r) for r in q.order_by(SyncConflict.created_at)]

    def with_open_refusals(self, entity_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
        """Which of these things have an open refusal, one query per chunk."""
        wanted = list(dict.fromkeys(entity_ids))
        found: set[uuid.UUID] = set()
        for at in range(0, len(wanted), 500):
            found.update(
                self._s.scalars(
                    select(SyncConflict.entity_id)
                    .where(
                        SyncConflict.status == "open",
                        SyncConflict.kind == "rejected",
                        SyncConflict.entity_id.in_(wanted[at : at + 500]),
                    )
                    .distinct()
                )
            )
        return found

    def resolve_conflicts(self, ids: list[uuid.UUID], resolution: str) -> int:
        """Mark open conflicts settled, in one statement. Returns how many were."""
        n = 0
        for at in range(0, len(ids), 500):  # (under a database's variable limit)
            n += (
                self._s.query(SyncConflict)
                .filter(
                    SyncConflict.id.in_(ids[at : at + 500]),
                    SyncConflict.status == "open",
                )
                .update(
                    {
                        "status": "resolved",
                        "resolution": resolution,
                        "resolved_at": datetime.now(timezone.utc),
                    },
                    synchronize_session=False,
                )
            )
        self._s.flush()
        return n

    def reopen_conflicts(self, ids: list[uuid.UUID], resolution: str) -> int:
        """Open conflicts that were settled with `resolution` again. Returns how
        many were."""
        if not ids:
            return 0
        n = (
            self._s.query(SyncConflict)
            .filter(
                SyncConflict.id.in_(ids),
                SyncConflict.status == "resolved",
                SyncConflict.resolution == resolution,
            )
            .update(
                {"status": "open", "resolution": None, "resolved_at": None},
                synchronize_session=False,
            )
        )
        self._s.flush()
        return n

    # ------------------------------------------------------------------
    # Things, by snapshot
    # ------------------------------------------------------------------

    def entity_count(self) -> int:
        """How many schemas, fields, collections, views and records there are,
        deleted ones included: zero is an empty project."""
        return sum(self.entity_counts().values())

    def entity_counts(self) -> dict[str, int]:
        """How many of each kind there are, deleted ones included."""
        return {
            kind: self._s.query(func.count(model.id)).scalar() or 0
            for kind, model in _MODELS.items()
        }

    def snapshot(self, kind: str, id: uuid.UUID) -> dict[str, Any] | None:
        """One thing as it is now, in the shape a history entry stores."""
        if kind == "record" and self._absent is not None and id in self._absent:
            return None
        row = self._s.get(_MODELS[kind], id)
        if row is None:
            return None
        return self._dicts(kind, [row])[0]

    def snapshots_page(
        self,
        kind: str,
        after: str | None,
        limit: int,
        dataset: uuid.UUID | None = None,
        left_after: int | None = None,
    ) -> list[dict[str, Any]]:
        """Up to `limit` things of `kind` in the order they were made, starting
        after the `snapshot_cursor` `after` (None: from the first). With
        `dataset`, only what belongs to that collection: the collection, its
        records and their notes (nothing of any other kind belongs to one). With
        `left_after` as well, instead the records that left that collection
        after that feed number (and are elsewhere now), and their notes."""
        model = _MODELS[kind]
        query = self._s.query(model)
        if dataset is not None and left_after is not None:
            left = self._left(dataset, left_after)
            if kind == "record":
                # The records that left, and what each sits under (one made
                # since the device's cursor is not held yet, and the record
                # cannot be written without it).
                rec = Record.__table__
                chain = (
                    select(rec.c.id, rec.c.parent_record_id)
                    .where(rec.c.id.in_(left))
                    .cte("left_chain", recursive=True)
                )
                chain = chain.union(
                    select(rec.c.id, rec.c.parent_record_id).where(
                        rec.c.id == chain.c.parent_record_id
                    )
                )
                query = query.filter(
                    Record.id.in_(select(chain.c.id)), Record.dataset_id != dataset
                )
            elif kind == "note":
                query = query.filter(
                    RecordNote.record_id.in_(
                        select(Record.id).where(
                            Record.id.in_(left), Record.dataset_id != dataset
                        )
                    )
                )
            else:
                return []
        elif dataset is not None:
            if kind == "dataset":
                query = query.filter(Dataset.id == dataset)
            elif kind == "record":
                query = query.filter(Record.dataset_id == dataset)
            elif kind == "note":
                query = query.filter(
                    RecordNote.record_id.in_(
                        select(Record.id).where(Record.dataset_id == dataset)
                    )
                )
            else:
                return []
        if after:
            created, id_ = parse_snapshot_cursor(after)
            at, rid = _parse(created), uuid.UUID(id_)
            query = query.filter(
                or_(
                    model.created_at > at,
                    and_(model.created_at == at, model.id > rid),
                )
            )
        rows = query.order_by(model.created_at, model.id).limit(limit).all()
        return self._dicts(kind, rows)

    def versions(self) -> int:
        """Bring what is kept of each thing's latest change up to now
        (`_versions.fold`), whoever is asking. Returns the number below which
        what went or moved may not be known (`sync_meta.versions_from`)."""
        _versions.fold(self._s)
        return self._meta_row().versions_from or 0

    def latest_after(
        self,
        kind: str,
        gone: bool,
        after: int,
        start: tuple[int, uuid.UUID] | None,
        limit: int,
    ) -> list[tuple[uuid.UUID, int, uuid.UUID | None]]:
        return _versions.latest_after(self._s, kind, gone, after, start, limit)

    def moved_since(
        self, after: int, start: tuple[int, uuid.UUID] | None, limit: int
    ) -> list[tuple[uuid.UUID, uuid.UUID, int]]:
        return _versions.moved_since(self._s, after, start, limit)

    def latest_seqs(self, ids: set[uuid.UUID]) -> dict[str, int]:
        """By id, the number of each of these things' latest change."""
        return _versions.latest_seqs(self._s, ids)

    def states(self, kind: str, ids: list[uuid.UUID]) -> dict[uuid.UUID, Any]:
        """`snapshot` of each of these that is here (and may be read)."""
        model = _MODELS[kind]
        found: dict[uuid.UUID, Any] = {}
        for at in range(0, len(ids), _ID_CHUNK):
            rows = (
                self._s.query(model)
                .filter(model.id.in_(ids[at : at + _ID_CHUNK]))
                .all()
            )
            found.update(
                zip((r.id for r in rows), self._dicts(kind, rows), strict=True)
            )
        return found

    @staticmethod
    def _left(dataset: uuid.UUID, after: int) -> Any:
        """The records moved out of `dataset` after number `after`. (They may
        be back: the caller keeps only what is elsewhere now.)"""
        return select(EntityDeparture.record_id).where(
            EntityDeparture.dataset_id == dataset, EntityDeparture.seq > after
        )

    def record_seed_order(self) -> list[str]:
        """Every record's id, each after the records it needs to exist first: the
        one it sits under and the ones it refers to. Ties (and any records that
        refer to each other in a circle, which nothing can put first) keep
        creation order. A record that is deleted needs only its parent: nothing
        checks what it points at."""
        rows = (
            self._s.query(Record.id, Record.parent_record_id, Record.deleted_at)
            .order_by(Record.created_at, Record.id)
            .yield_per(2000)
        )
        position: dict[uuid.UUID, int] = {}
        parent: dict[uuid.UUID, uuid.UUID | None] = {}
        deleted: set[uuid.UUID] = set()
        for rid, parent_id, deleted_at in rows:
            position[rid] = len(position)
            parent[rid] = parent_id
            if deleted_at is not None:
                deleted.add(rid)

        needs: dict[uuid.UUID, set[uuid.UUID]] = {rid: set() for rid in position}
        for rid, parent_id in parent.items():
            if parent_id in position:
                needs[rid].add(parent_id)
        for rid, target in self._s.query(
            RecordReference.record_id, RecordReference.target_id
        ).yield_per(5000):
            if rid in position and rid not in deleted and target in position:
                needs[rid].add(target)
            # (a reference to itself, or to nothing here, needs nothing)
        for rid in position:
            needs[rid].discard(rid)

        waiting_on: dict[uuid.UUID, int] = {r: len(n) for r, n in needs.items()}
        needed_by: dict[uuid.UUID, list[uuid.UUID]] = {}
        for rid, n in needs.items():
            for dep in n:
                needed_by.setdefault(dep, []).append(rid)

        import heapq

        ready = [position[r] for r, w in waiting_on.items() if w == 0]
        heapq.heapify(ready)
        by_position = {i: r for r, i in position.items()}
        order: list[uuid.UUID] = []
        placed: set[uuid.UUID] = set()
        while ready:
            rid = by_position[heapq.heappop(ready)]
            order.append(rid)
            placed.add(rid)
            for dependant in needed_by.get(rid, ()):
                waiting_on[dependant] -= 1
                if waiting_on[dependant] == 0:
                    heapq.heappush(ready, position[dependant])
        # A circle of references: nothing can go first, so send them as made.
        order.extend(r for r in sorted(position, key=position.get) if r not in placed)  # type: ignore[arg-type]
        return [str(r) for r in order]

    def record_snapshots(self, ids: list[str]) -> list[dict[str, Any]]:
        """The records with these ids, as snapshots, in the order given."""
        wanted = [uuid.UUID(i) for i in ids]
        found = {
            r.id: r for r in self._s.query(Record).filter(Record.id.in_(wanted)).all()
        }
        return self._dicts("record", [found[i] for i in wanted if i in found])

    def _dicts(self, kind: str, rows: list[Any]) -> list[dict[str, Any]]:
        """Things as they travel: their DTOs cut to `WIRE_FIELDS`."""
        if kind == "schema":
            dicts = [_schema_to_dto(r).to_dict() for r in rows]
        elif kind == "field":
            dicts = [_field_to_dto(r).to_dict() for r in rows]
        elif kind == "dataset":
            dtos = _dataset_dtos(self._s, rows, with_count=False)
            dicts = [d.to_dict() for d in dtos]
        elif kind == "view":
            dicts = [_view_dto(r).to_dict() for r in rows]
        elif kind == "dashboard":
            dicts = [_dashboard_dto(r).to_dict() for r in rows]
        elif kind == "note":
            dicts = [_note_dto(r).to_dict() for r in rows]
        else:
            dicts = [_record_dto(r).to_dict() for r in rows]
        return [wire_state(kind, d) or {} for d in dicts]

    def name_holder(self, kind: str, snap: dict[str, Any]) -> uuid.UUID | None:
        """The other thing here that has the name `snap` gives its own, where
        only one may (`_NAMED`)."""
        if kind not in _NAMED or (kind == "field" and snap.get("deleted_at")):
            return None
        model = _MODELS[kind]
        query = select(model.id).where(
            model.name == snap["name"], model.id != _uuid_or_none(snap["id"])
        )
        if within := _NAMED[kind]:
            query = query.where(getattr(model, within) == _uuid_or_none(snap[within]))
        if kind == "field":
            query = query.where(Field.deleted_at.is_(None))
        return self._s.scalar(query)

    def free_name(self, kind: str, name: str) -> str:
        """`name` with the first number after it that makes it nobody's."""
        taken = set(self._s.scalars(select(_MODELS[kind].name)))
        return next(
            free
            for n in itertools.count(2)
            if (free := f"{name[: MAX_NAME_LENGTH - len(str(n)) - 1]}_{n}") not in taken
        )

    def rename_unsent(self, kind: str, holder: uuid.UUID, name: str) -> None:
        """Give this thing another name, and say it in its changes still to be
        sent: as if it had been called that from the start."""
        row = self._s.get_one(_MODELS[kind], holder)
        old, row.name = row.name, name
        for row in self._s.scalars(
            select(AuditLog).where(
                AuditLog.entity_id == holder,
                AuditLog.sync_state.in_(("pending", "seeding")),
                AuditLog.hub_seq.is_(None),
            )
        ):
            row.old_data = _renamed(row.old_data, "name", old, name)
            row.new_data = _renamed(row.new_data, "name", old, name)
            if change := (row.delta or {}).get("name"):
                for side in ("before", "after"):
                    change = _renamed(change, side, old, name)
                row.delta = {**(row.delta or {}), "name": change}
        self._s.flush()

    def name_again(self, kind: str, holder: uuid.UUID) -> None:
        """This thing stepped aside for an earlier change of the authority's,
        which has it by its name: it is in the way only for now (what took the
        name moves on), so the change that named it is applied again after. One
        with a change still to be sent says its new name there instead."""
        if (kind, holder) in self.dirty_entities():
            return
        for said in self._s.scalars(
            select(AuditLog)
            .where(
                AuditLog.entity_id == holder,
                AuditLog.hub_seq.is_not(None),
                AuditLog.apply_state == "applied",
                AuditLog.action.in_(("create", "update", "restore")),
            )
            .order_by(AuditLog.hub_seq.desc())
        ):
            if said.delta is None or "name" in said.delta:
                said.apply_state = "held"
                break
        self._s.flush()

    def name_as_taken(self, entry: SyncEntry) -> None:
        """`entry` is a change made here, as the feed shows the authority took
        it, though its answer was lost. If its thing was given another name here
        since (`rename_unsent`), it is too late to say so: the change is again
        what the authority has, and is applied so once it is answered."""
        row = self._s.get_one(AuditLog, entry.id)
        if row.sync_state != "pending":
            return
        here = entry_snapshots(row.old_data, row.new_data, row.delta)[1] or {}
        there = entry_snapshots(entry.old_data, entry.new_data, entry.delta)[1] or {}
        if here.get("name") != there.get("name"):
            row.old_data, row.new_data = entry.old_data, entry.new_data
            row.delta, row.apply_state = entry.delta, "held"
            self._s.flush()

    def apply_snapshot(self, kind: str, snap: dict[str, Any]) -> None:
        """Make the thing in `snap` exist as it describes, with its own id."""
        model = _MODELS[kind]
        columns = {
            c.name: c for c in model.__table__.columns if c.name not in _NOT_WRITTEN
        }
        values = {
            name: _coerce(columns[name], value)
            for name, value in snap.items()
            if name in columns
        }
        row = None
        if not (
            kind == "record"
            and self._absent is not None
            and values["id"] in self._absent
        ):
            row = self._s.get(model, values["id"])
        if row is None:
            row = model(**values)
            self._s.add(row)
            if self._absent is not None:
                self._absent.discard(values["id"])
        else:
            for name, value in values.items():
                setattr(row, name, value)
            if "updated_at" in values:
                # Written even when it equals what is there: otherwise a change
                # to the other columns lets the column's on-update default stamp
                # it with this machine's clock, and the copies drift apart.
                flag_modified(row, "updated_at")
        self._s.flush()

    def _not_there_by(self, at: int) -> Any:
        """The records the authority hadn't got by number `at` (made here and
        not sent yet, or numbered later, or refused when they were made), as a
        condition: nothing it said by then is about them."""
        waiting = select(AuditLog.entity_id).where(
            AuditLog.entity_type == "record",
            AuditLog.action == "create",
            or_(
                AuditLog.hub_seq > at,
                AuditLog.hub_seq.is_(None)
                & AuditLog.sync_state.in_(("pending", "seeding")),
            ),
        )
        return or_(Record.id.in_(waiting), Record.id.in_(self._refused_records()))

    def _gone_only_here(self) -> Any:
        """The records that followed a schema or collection into the trash on
        this copy alone (`soft_delete`), as a condition: the last the authority
        said of them, if anything, isn't that they are deleted."""
        log, last = aliased(AuditLog), aliased(AuditLog)
        mine = (log.entity_type == "record", log.entity_id == Record.id)
        latest = (
            select(func.max(last.hub_seq))
            .where(last.entity_type == "record", last.entity_id == Record.id)
            .correlate(Record)
            .scalar_subquery()
        )
        made = exists().where(*mine, log.action == "create")
        deleted = exists().where(
            *mine,
            log.hub_seq == latest,
            or_(
                log.action == "delete",
                log.new_data["deleted_at"].as_string().is_not(None),
            ),
        )
        return or_(and_(made, ~deleted), Record.id.in_(self._refused_records()))

    def _refused_records(self) -> set[uuid.UUID]:
        return self.never_taken(
            {
                ("record", c.entity_id)
                for c in self.find_open_conflicts(kind="rejected")
                if c.entity_type == "record"
            }
        )

    def soft_delete(
        self, kind: str, id: uuid.UUID, stamp: datetime, at: int | None = None
    ) -> None:
        """Delete as a person's delete does, but stamped `stamp`: a schema or
        collection takes its live records with it, stamped the same (with
        `at`, of those just `_gone_only_here`)."""
        among = (
            [self._not_there_by(at)]
            if at is not None and kind in ("schema", "dataset")
            else []
        )
        row = self._s.get(_MODELS[kind], id)
        if row is None:
            return
        if getattr(row, "deleted_at", None) is not None:
            # Already deleted here (by a cascade worked out from what this copy
            # held): take the stamp it was deleted with where the entry is
            # from, so every copy ends with the same one. What went with it
            # stays as it is: its own entries say where it stands.
            if kind == "record" and _parse(row.deleted_at.isoformat()) != stamp:
                row.deleted_at = stamp
                flag_modified(row, "updated_at")
                self._s.flush()
            return
        row.deleted_at = stamp
        if kind == "record":
            # A delete is not an edit: written explicitly, or the column's
            # on-update default would stamp it with this machine's clock.
            flag_modified(row, "updated_at")
        if kind == "schema":
            self._s.query(Record).filter(
                Record.schema_id == id, Record.deleted_at.is_(None), *among
            ).update(
                {"deleted_at": stamp, "updated_at": Record.updated_at},
                synchronize_session=False,
            )
        elif kind == "dataset":
            self._s.query(Record).filter(
                Record.dataset_id == id, Record.deleted_at.is_(None), *among
            ).update(
                {"deleted_at": stamp, "updated_at": Record.updated_at},
                synchronize_session=False,
            )
        self._s.flush()
        if kind != "record":  # (a record takes no other record with it)
            self._s.expire_all()

    def restore(self, kind: str, id: uuid.UUID, at: int | None = None) -> None:
        """Undo a delete as a person's restore does: a schema or collection
        brings back what its own restore brings back (the other repositories
        own those rules, so they are used rather than repeated; with
        `at`, of those just `_gone_only_here`)."""
        from civex.repositories.local.dataset_repo import LocalDatasetRepository
        from civex.repositories.local.schema_repo import LocalSchemaRepository

        row = self._s.get(_MODELS[kind], id)
        if row is None:
            return
        if kind == "schema":
            LocalSchemaRepository(self._s).restore(
                id, None if at is None else self._gone_only_here()
            )
        elif kind == "dataset":
            LocalDatasetRepository(self._s).restore(
                id, None if at is None else self._gone_only_here()
            )
        else:
            row.deleted_at = None
            if kind == "record":
                flag_modified(row, "updated_at")
        self._s.flush()
        if kind != "record":  # (a record brings no other record back)
            self._s.expire_all()

    def delete_view(self, id: uuid.UUID, kind: str = "view") -> None:
        """Remove a thing that has no deleted state (a view, the page)."""
        row = self._s.get(_MODELS[kind], id)
        if row is not None:
            self._s.delete(row)
            self._s.flush()

    def purge(self, kind: str, id: uuid.UUID) -> None:
        """Remove a thing for good, with what goes with it, exactly as a
        person's permanent delete does (the other repositories own those
        cascades, so they are used rather than repeated)."""
        from civex.repositories.local.dataset_repo import LocalDatasetRepository
        from civex.repositories.local.record_repo import LocalRecordRepository
        from civex.repositories.local.schema_repo import LocalSchemaRepository

        if kind == "schema":
            LocalSchemaRepository(self._s).purge(id)
        elif kind == "dataset":
            LocalDatasetRepository(self._s).purge(id)
        elif kind == "record":
            LocalRecordRepository(
                self._s, is_postgres=self._s.get_bind().dialect.name == "postgresql"
            ).purge_many([id])
        elif kind in ("view", "dashboard"):
            self.delete_view(id, kind)
        elif kind in ("field", "note"):
            row = self._s.get(_MODELS[kind], id)
            if row is not None:
                self._s.delete(row)
        self._s.flush()
        self._s.expire_all()

    # ------------------------------------------------------------------
    # History entries, as sync moves them
    # ------------------------------------------------------------------

    def get_entry(self, id: uuid.UUID) -> SyncEntry | None:
        row = self._s.get(AuditLog, id)
        return self._entries([row])[0] if row is not None else None

    def has_entry(self, id: uuid.UUID) -> bool:
        return self._s.get(AuditLog, id) is not None

    def values_before(self, entry_id: uuid.UUID) -> dict[str, Any]:
        """A record's values, field id by field id, as this project's history
        has them at `entry_id` (a delete holds none of its own,
        `audit_diff.SLIM`): what the creates, edits and restores before it set,
        and for a field changed after it, the value that change started from
        (a project copied in by snapshot has no history before). A field known
        neither way, or whose change was thinned, is missing."""
        row = self._s.get(AuditLog, entry_id)
        if row is None or row.local_seq is None:
            return {}
        values: dict[str, Any] = {}
        later: dict[str, Any] = {}
        around = self._s.scalars(
            select(AuditLog)
            .where(
                AuditLog.entity_id == row.entity_id,
                AuditLog.entity_type == "record",
                AuditLog.id != row.id,
                AuditLog.action.in_(("create", "update", "restore")),
            )
            .order_by(AuditLog.local_seq)
        )
        for e in around:
            old, new = entry_snapshots(e.old_data, e.new_data, e.delta)
            if e.local_seq is not None and e.local_seq < row.local_seq:
                values.update((new or {}).get("data") or {})
            else:
                for fid, v in ((old or {}).get("data") or {}).items():
                    later.setdefault(fid, v)
        return {**values, **later}

    def pending_entries(self, limit: int, stamp: bool = True) -> list[SyncEntry]:
        """Changes made here that the authority has not been sent, oldest first:
        `limit` of them, and the rest of every action with an entry among them (a
        call that logged several trees level by level has each tree's entries
        apart), so an action is never split across two pushes."""
        pending = self._s.query(AuditLog).filter(
            AuditLog.sync_state == "pending", AuditLog.hub_seq.is_(None), _SYNCED
        )
        rows = pending.order_by(*_WRITE_ORDER).limit(limit).all()
        if len(rows) == limit:
            seen = {r.id for r in rows}
            ops = {r.op_id for r in rows if r.op_id is not None}
            if ops:
                rows += [
                    r
                    for r in pending.filter(AuditLog.op_id.in_(ops))
                    .order_by(*_WRITE_ORDER)
                    .all()
                    if r.id not in seen
                ]
        entries = self._entries(rows)
        return self.stamp_units(entries) if stamp else entries

    def stamp_units(
        self, entries: list[SyncEntry], whole: set[uuid.UUID] | None = None
    ) -> list[SyncEntry]:
        """Each record change (in place) stamped with the unit every value it
        gives was entered in (`SyncEntry.units`): the field's unit when the
        entry that last set that value was written. That is the unit now,
        unless the field's unit changed here since (`_unit_stamps`): then the
        one it had. An entry sent as the thing whole (`whole`: edits to one
        the authority never took, `SyncService._send_whole`) gives each value
        the unit of the entry that last set it, so a value left as it was
        keeps the unit it was entered in. Fields read once for the batch."""
        wanted: dict[uuid.UUID, str] = {}
        for e in entries:
            for key in values_set(e):
                try:
                    wanted[uuid.UUID(key)] = key
                except ValueError:
                    continue
        if not wanted:
            return entries
        now: dict[str, list[str | None] | None] = {}
        ids = sorted(wanted, key=str)
        for at in range(0, len(ids), 500):
            for fid, rules in self._s.execute(
                select(Field.id, Field.restrictions).where(
                    Field.id.in_(ids[at : at + 500])
                )
            ):
                now[wanted[fid]] = units.stamp_of(rules)
        frozen = unit_stamps.held(self._s)
        order: dict[uuid.UUID, int] = {}
        if frozen:
            order = self._local_seqs([e.id for e in entries])
        for e in entries:
            keys = values_set(e)
            setters: dict[str, int] = {}
            if frozen:
                setters = (
                    self._last_set(e.entity_id, keys)
                    if whole and e.id in whole
                    else dict.fromkeys(keys, order.get(e.id, 0))
                )
            mine: dict[str, list[str | None]] = {}
            for key in keys:
                stamp = now.get(key)
                at = setters.get(key, 0)
                for upto, then in frozen.get(key, ()):
                    if upto >= at:
                        stamp = then  # (its unit before the first change after it)
                        break
                if stamp is not None:
                    mine[key] = stamp
            e.units = mine or None
        return entries

    def _last_set(self, record_id: uuid.UUID, keys: list[str]) -> dict[str, int]:
        """For each of these fields, the `local_seq` of the last entry here
        that gave the record its value (0: none found)."""
        out = dict.fromkeys(keys, 0)
        rows = self._s.execute(
            select(
                AuditLog.local_seq,
                AuditLog.action,
                AuditLog.entity_id,
                AuditLog.old_data,
                AuditLog.new_data,
                AuditLog.delta,
            )
            .where(
                AuditLog.entity_id == record_id,
                AuditLog.entity_type == "record",
                AuditLog.action.in_(("create", "update")),
            )
            .order_by(func.coalesce(AuditLog.local_seq, 0))
        )
        for seq, action, eid, old, new, delta in rows:
            probe = SyncEntry(
                id=eid,
                action=action,
                entity_type="record",
                entity_id=eid,
                old_data=old,
                new_data=new,
                timestamp="",
                delta=delta,
            )
            for key in values_set(probe):
                if key in out:
                    out[key] = int(seq or 0)
        return out

    def prune_unit_stamps(self) -> None:
        """See `_unit_stamps.prune`."""
        unit_stamps.prune(self._s)

    def unit_changing(
        self,
        field_id: uuid.UUID,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
    ) -> None:
        """See `_unit_stamps.changed`."""
        unit_stamps.changed(self._s, field_id, before, after)

    def _local_seqs(self, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        out: dict[uuid.UUID, int] = {}
        for at in range(0, len(ids), 500):
            for i, seq in self._s.execute(
                select(AuditLog.id, AuditLog.local_seq).where(
                    AuditLog.id.in_(ids[at : at + 500])
                )
            ):
                out[i] = int(seq or 0)
        return out

    def count_pending(self) -> int:
        return (
            self._s.query(func.count(AuditLog.id))
            .filter(
                AuditLog.sync_state == "pending", AuditLog.hub_seq.is_(None), _SYNCED
            )
            .scalar()
            or 0
        )

    def record_sync_rows(self, record_id: uuid.UUID) -> dict[str, Any]:
        """What this record's changes have come to, from one grouped read of
        its audit entries (the `entity_id` index) and one of the files it cites:
        per sync state, how many entries, the highest authority number and the
        latest time; and how many files it cites, and how many of those the
        authority hasn't said it holds."""
        rows = self._s.execute(
            select(
                AuditLog.sync_state,
                func.count(),
                func.max(AuditLog.hub_seq),
                func.max(AuditLog.timestamp),
            )
            .where(AuditLog.entity_id == record_id)
            .group_by(AuditLog.sync_state)
        ).all()
        states = {s: (n, seq, at) for s, n, seq, at in rows}
        cited = select(FileReference.sha256).where(FileReference.record_id == record_id)
        files = int(
            self._s.execute(
                select(func.count(cited.distinct().subquery().c.sha256))
            ).scalar_one()
        )
        waiting = int(
            self._s.execute(
                select(func.count()).select_from(
                    cited.where(
                        ~select(ServerFile.sha256)
                        .where(ServerFile.sha256 == FileReference.sha256)
                        .exists()
                    )
                    .distinct()
                    .subquery()
                )
            ).scalar_one()
        )
        return {"states": states, "files": files, "files_waiting": waiting}

    def count_seeding(self) -> int:
        """Changes a first upload set aside and has not finished sending."""
        return (
            self._s.query(func.count(AuditLog.id))
            .filter(AuditLog.sync_state == "seeding")
            .scalar()
            or 0
        )

    def seeding_entities(self) -> set[tuple[str, str]]:
        """The things a first upload set aside changes for (kind, id)."""
        rows = (
            self._s.query(AuditLog.entity_type, AuditLog.entity_id)
            .filter(AuditLog.sync_state == "seeding")
            .distinct()
        )
        return {(t, str(i)) for t, i in rows}

    def already_sent_entities(self) -> set[tuple[str, str]]:
        """Things the authority already numbered a change of (whoever made
        it: ones that came from the feed, with or without a device id, and
        ones pushed normally) that have nothing set aside by a first upload: a
        resumed upload leaves them alone, since resending them as creates
        would clash with what the authority has."""
        rows = (
            self._s.query(AuditLog.entity_type, AuditLog.entity_id)
            .filter(AuditLog.hub_seq.is_not(None))
            .distinct()
        )
        return {(t, str(i)) for t, i in rows} - self.seeding_entities()

    def dirty_entities(self) -> set[tuple[str, uuid.UUID]]:
        """Things with a change here still waiting to be sent (set aside by an
        unfinished first upload too): what a pull must not overwrite."""
        rows = (
            self._s.query(AuditLog.entity_type, AuditLog.entity_id)
            .filter(
                AuditLog.sync_state.in_(("pending", "seeding")),
                AuditLog.hub_seq.is_(None),
            )
            .distinct()
        )
        return {(t, i) for t, i in rows}

    def changed_not_made(self, kind: str, things: set[uuid.UUID]) -> set[uuid.UUID]:
        """Those of these things with a change waiting to be sent, but for the
        ones the authority never had: made here and not sent, or refused."""
        rows = self._s.execute(
            select(AuditLog.entity_id, AuditLog.action).where(
                AuditLog.entity_type == kind,
                AuditLog.sync_state.in_(("pending", "seeding")),
                AuditLog.hub_seq.is_(None),
            )
        )
        changed = [(thing, action) for thing, action in rows if thing in things]
        made = {thing for thing, action in changed if action == "create"}
        found = {thing for thing, _ in changed} - made
        return found - self.never_taken({(kind, thing) for thing in found})

    def unsent_record_parents(self) -> dict[uuid.UUID, uuid.UUID | None]:
        """The parent of each record that has a change waiting to be sent (those
        of `dirty_entities` that are records, and exist), in one statement
        over ids: nothing is loaded."""
        rows = self._s.execute(
            select(Record.id, Record.parent_record_id)
            .distinct()
            .join(AuditLog, AuditLog.entity_id == Record.id)
            .where(
                AuditLog.entity_type == "record",
                AuditLog.sync_state.in_(("pending", "seeding")),
                AuditLog.hub_seq.is_(None),
            )
        )
        return {rid: parent for rid, parent in rows}

    def mark_sent(self, results: list[OpResult]) -> None:
        """Record what the authority answered for each change sent, as
        answering them one at a time would (a change answered twice keeps what
        each said, the later winning; one not held here is skipped), written
        together."""
        merged: dict[uuid.UUID, dict[str, Any]] = {}
        for result in results:
            if result.status == "rejected":
                values: dict[str, Any] = {"sync_state": "rejected"}
            elif result.status != "deferred":
                values = {"sync_state": "synced"}
                if result.hub_seq is not None:
                    values["hub_seq"] = result.hub_seq
                if result.status in ("merged", "conflict"):
                    values["apply_state"] = "superseded"
                elif result.status == "applied" and result.already_done:
                    # (the authority found the record already deleted: the
                    # earlier change the feed carries did it; this one is
                    # shown as done by it, and is never replayed)
                    values["apply_state"] = "superseded"
                    values["already_done"] = True
            else:
                continue
            merged.setdefault(result.op_id, {}).update(values)
        shapes: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        for op_id, values in merged.items():
            shapes.setdefault(tuple(sorted(values)), []).append(
                {"b_id": op_id, **{f"b_{k}": v for k, v in values.items()}}
            )
        table: Any = AuditLog.__table__
        for keys, batch in shapes.items():
            self._s.execute(
                update(table)
                .where(table.c.id == bindparam("b_id"))
                .values({k: bindparam(f"b_{k}") for k in keys})
                .execution_options(synchronize_session=False),
                batch,
            )
        if shapes:
            self._expire_entries()

    def _expire_entries(self) -> None:
        """History rows this session holds are stale after a bulk write."""
        for obj in list(self._s.identity_map.values()):
            if isinstance(obj, AuditLog):
                self._s.expire(obj)

    def count_numbered(self) -> int:
        """History entries carrying a number an authority gave them."""
        return int(
            self._s.query(func.count(AuditLog.id))
            .filter(AuditLog.hub_seq.is_not(None))
            .scalar()
            or 0
        )

    def clear_numbers(self, limit: int, above: int = 0) -> int:
        """Clear the authority's numbers past `above` from at most `limit` history entries
        (what `forget_numbers` does, a part at a time, so a large history is
        cleared in short transactions). Returns how many it cleared: 0 when
        none are left."""
        some = (
            select(AuditLog.id)
            .where(AuditLog.hub_seq > above)
            .limit(limit)
            .scalar_subquery()
        )
        done = self._s.execute(
            update(AuditLog)
            .where(AuditLog.id.in_(some))
            .values(hub_seq=None)
            .execution_options(synchronize_session=False)
        ).rowcount  # type: ignore[attr-defined]
        if done:
            self._expire_entries()
        return int(done or 0)

    def forget_numbers(self, above: int = 0) -> None:
        """Clear the numbers another authority gave this project's history (it
        now follows a different one, whose numbers mean other changes), and the
        files it said it holds. `above`: it is the same one, gone back to what
        it was at that number, so only those past it. A large history is cleared first with
        `clear_numbers`, a part per transaction."""
        # First, the hold a file pass takes before it keeps what the old
        # server said (`project_id_now`): one that is keeping waits for this,
        # and one that comes after sees the new id.
        self.project_id_now()
        self._s.execute(
            update(AuditLog)
            .where(AuditLog.hub_seq > above)
            .values(hub_seq=None)
            .execution_options(synchronize_session=False)
        )
        # What an unsent change says it had read is about those numbers too:
        # here it has read none of them.
        self._s.execute(
            update(AuditLog)
            .where(AuditLog.sync_state == "pending", AuditLog.base_seq > above)
            .values(base_seq=above)
            .execution_options(synchronize_session=False)
        )
        # And which files it said it holds or lacks: the new one is asked afresh.
        self._s.execute(delete(ServerFile))
        self._s.execute(delete(SeedAck))
        self._meta_row().seed_open = False
        self._s.execute(delete(ServerLack))
        self._s.expire_all()

    def forget_refusals(self, taken: set[uuid.UUID], refused: set[uuid.UUID]) -> None:
        """Filling the authority sent these things. It took those in `taken`:
        a refusal of their create, by it or by one followed before, no longer
        says it lacks them (`taken_at`, see `never_taken`), and one nobody has
        settled yet is no longer true, so it is closed (`TAKEN`); one a person
        settled, or is having sent again, stays as they left it. It refused
        those in `refused`: one it had taken before (filled again after a
        reset, so the refusal is the same row) says so again, and is open again
        if only sync had closed it."""
        now = datetime.now(timezone.utc)
        for start in range(0, len(ids := list(taken)), _ID_CHUNK):
            chunk = ids[start : start + _ID_CHUNK]
            self._s.execute(
                update(AuditLog)
                .where(
                    AuditLog.entity_id.in_(chunk),
                    AuditLog.action == "create",
                    AuditLog.sync_state == "rejected",
                )
                .values(sync_state="synced")
                .execution_options(synchronize_session=False)
            )
            mine = (SyncConflict.entity_id.in_(chunk), SyncConflict.kind == "rejected")
            self._s.execute(
                update(SyncConflict)
                .where(
                    *mine,
                    SyncConflict.status == "open",
                    SyncConflict.resolution.is_(None),
                )
                .values(status="resolved", resolution=TAKEN, resolved_at=now)
                .execution_options(synchronize_session=False)
            )
            self._s.execute(
                update(SyncConflict)
                .where(*mine, SyncConflict.taken_at.is_(None))
                .values(taken_at=now)
                .execution_options(synchronize_session=False)
            )
        for start in range(0, len(ids := list(refused)), _ID_CHUNK):
            chunk = ids[start : start + _ID_CHUNK]
            was_taken = (
                SyncConflict.entity_id.in_(chunk),
                SyncConflict.kind == "rejected",
                SyncConflict.taken_at.is_not(None),
            )
            self._s.execute(
                update(SyncConflict)
                .where(*was_taken, SyncConflict.resolution == TAKEN)
                .values(status="open", resolution=None, resolved_at=None)
                .execution_options(synchronize_session=False)
            )
            self._s.execute(
                update(SyncConflict)
                .where(*was_taken)
                .values(taken_at=None)
                .execution_options(synchronize_session=False)
            )
        self._s.flush()
        self._s.expire_all()

    def never_taken(self, things: set[tuple[str, uuid.UUID]]) -> set[uuid.UUID]:
        """Of these things, the ids of those the authority has never taken: its
        create was refused (made here, or sent when the authority was filled:
        a refusal whose change isn't held here), and nothing carrying the thing
        has been numbered since (a delete of something it never had is numbered
        but takes nothing). An edit to one can't go as an edit. A refusal is
        forgotten once the authority takes the thing after all (`forget_refusals`,
        when filling it sends the thing: following another one fills it)."""
        if not things:
            return set()
        ids = {i for _, i in things}
        refused = {
            i
            for (i,) in self._s.query(AuditLog.entity_id).filter(
                AuditLog.entity_id.in_(ids),
                AuditLog.action == "create",
                AuditLog.sync_state == "rejected",
            )
        }
        held = {
            i for (i,) in self._s.query(AuditLog.id).filter(AuditLog.entity_id.in_(ids))
        }
        refused |= {
            c.entity_id
            for c in self._s.query(SyncConflict).filter(
                SyncConflict.entity_id.in_(ids),
                SyncConflict.kind == "rejected",
                SyncConflict.taken_at.is_(None),
            )
            if c.op_id is not None and c.op_id not in held  # a seed's refusal
        }
        taken = {
            i
            for (i,) in self._s.query(AuditLog.entity_id).filter(
                AuditLog.entity_id.in_(refused),
                AuditLog.hub_seq.is_not(None),
                AuditLog.action.in_(("create", "update", "restore")),
            )
        }
        return refused - taken

    def mark_folded(self, entry_ids: list[uuid.UUID], state: str) -> None:
        """Entries sent as part of one create of the thing as it was (see
        `SyncService._send_whole`): settled with it (`state`), and never applied
        as steps of their own, since the create stands for all of them."""
        if entry_ids:
            self._s.execute(
                update(AuditLog)
                .where(AuditLog.id.in_(entry_ids))
                .values(sync_state=state, apply_state="superseded")
                .execution_options(synchronize_session=False)
            )
            self._s.expire_all()

    def mark_seq(
        self, entry_id: uuid.UUID, seq: int, device: str | None = None
    ) -> None:
        """The authority has numbered a change made here: it is theirs now too,
        and says which device it came through (this one, by its token's name).
        One still to be sent was, and its answer lost: it is left to be sent
        again, as only the answer says what clashed."""
        row = self._s.get(AuditLog, entry_id)
        if row is not None and row.sync_state != "pending":
            row.hub_seq = seq
            if device:
                row.device = device
            self._s.flush()

    def mark_seqs(self, items: list[tuple[uuid.UUID, int, str | None]]) -> None:
        """`mark_seq` for each of these (id, number, device), in one statement
        (a change given twice keeps the later number, and a device once named)."""
        merged: dict[uuid.UUID, dict[str, Any]] = {}
        for entry_id, seq, device in items:
            row = merged.setdefault(entry_id, {"b_seq": seq, "b_dev": None})
            row["b_seq"] = seq
            if device:
                row["b_dev"] = device
        if not merged:
            return
        table: Any = AuditLog.__table__
        self._s.execute(
            update(table)
            .where(table.c.id == bindparam("b_id"), table.c.sync_state != "pending")
            .values(
                hub_seq=bindparam("b_seq"),
                device=func.coalesce(bindparam("b_dev"), table.c.device),
            )
            .execution_options(synchronize_session=False),
            [{"b_id": i, **v} for i, v in merged.items()],
        )
        self._expire_entries()

    def changed_by_others(
        self, record_ids: list[uuid.UUID], device_id: str | None
    ) -> dict[uuid.UUID, int]:
        """For each of these records, the highest feed number of a change to it
        that the device `device_id` did not make (the authority's own, or
        another device's; as the authority keeps it, from the device's token):
        what a delete made at an earlier number did not see. Records nobody
        else changed are left out. Below the feed floor history may be gone
        (retention): every record counts as changed up to it, so a delete made
        before the floor is never taken on trust. Through
        `ix_audit_log_entity_seq`."""
        self.sequence_local_entries()  # (one made here since has no number yet)
        try:
            mine = uuid.UUID(str(device_id)) if device_id else None
        except ValueError:
            mine = None
        out: dict[uuid.UUID, int] = {}
        for at in range(0, len(record_ids), 500):
            q = (
                select(AuditLog.entity_id, func.max(AuditLog.hub_seq))
                .where(
                    AuditLog.entity_id.in_(record_ids[at : at + 500]),
                    AuditLog.entity_type == "record",
                    AuditLog.hub_seq.is_not(None),
                    AuditLog.action.in_(("create", "update", "restore")),
                )
                .group_by(AuditLog.entity_id)
            )
            if mine is not None:
                q = q.where(
                    or_(AuditLog.device_id.is_(None), AuditLog.device_id != mine)
                )
            out.update(
                {rid: int(seq) for rid, seq in self._s.execute(q) if seq is not None}
            )
        floor = self._s.scalar(select(SyncMeta.feed_floor).where(SyncMeta.id == 1))
        if floor:
            for rid in record_ids:
                out[rid] = max(out.get(rid, 0), int(floor))
        return out

    def changed_since(
        self, kind: str, entity_id: uuid.UUID, seq: int, device_id: str | None
    ) -> bool:
        """Whether anyone but the device `device_id` changed (made, edited,
        moved here, brought back) a thing, or what would be deleted for good
        with it, after number `seq`: what a purge made there did not see.
        Below the feed floor what happened may be forgotten, so that is a yes."""
        self.sequence_local_entries()  # (one made here since has no number yet)
        if (self._meta_row().feed_floor or 0) > seq:
            return True
        within: list[Any] = [AuditLog.entity_id == entity_id]
        records = {
            "record": Record.id == entity_id,
            "dataset": Record.dataset_id == entity_id,
            "schema": Record.schema_id == entity_id,
        }.get(kind)
        if records is not None:
            held = select(Record.id).where(records)
            within += [
                AuditLog.entity_id.in_(held),
                AuditLog.entity_id.in_(
                    select(RecordNote.id).where(RecordNote.record_id.in_(held))
                ),
            ]
        if kind == "schema":
            fields = select(Field.id).where(Field.schema_id == entity_id)
            within.append(AuditLog.entity_id.in_(fields))
        device = _uuid_or_none(device_id) or uuid.UUID(int=0)
        others = (
            AuditLog.hub_seq > seq,
            AuditLog.action.in_(("create", "update", "restore")),
            # (nobody's, or another's)
            AuditLog.device_id.is_distinct_from(device),
        )
        # (each by itself: an OR of them would read the whole log)
        return any(self._s.query(exists().where(w, *others)).scalar() for w in within)

    def latest_hlc(self) -> str | None:
        return newest_stamp.newest(self._s)

    def all_ids(self, kind: str) -> set[str]:
        """Every id of `kind` held here, deleted ones included."""
        model = _MODELS[kind]
        return {str(i) for (i,) in self._s.query(model.id)}

    def existing_ids(self, kind: str, ids: set[str]) -> set[str]:
        """Which of these ids are things of `kind` here, deleted or not."""
        if not ids:
            return set()
        model = _MODELS[kind]
        wanted = [uuid.UUID(i) for i in ids]
        found: set[str] = set()
        for at in range(0, len(wanted), _ID_CHUNK):
            found.update(
                str(i)
                for (i,) in self._s.query(model.id).filter(
                    model.id.in_(wanted[at : at + _ID_CHUNK])
                )
            )
        return found

    def seed_open(self) -> bool:
        """A first upload was begun and has not finished (whatever it set aside)."""
        return bool(self._meta_row().seed_open)

    def begin_seed(self) -> None:
        """Set aside the changes a seed covers: those not yet sent when the
        first attempt began. A seed run again after an interruption keeps the
        first attempt's set (any left are still `seeding`), so a change made in
        between is still sent on its own."""
        self._meta_row().seed_open = True
        started = (
            self._s.query(AuditLog.id).filter(AuditLog.sync_state == "seeding").first()
        )
        if started is None:
            self._s.execute(
                update(AuditLog)
                .where(
                    AuditLog.sync_state == "pending",
                    AuditLog.hub_seq.is_(None),
                    _SYNCED,
                )
                .values(sync_state="seeding")
                .execution_options(synchronize_session=False)
            )
            self._s.expire_all()

    def forget_seed_acks(self) -> None:
        """Drop what a first upload remembers of the authority's answers."""
        self._s.execute(delete(SeedAck))

    def seed_acked(self) -> set[str]:
        """Ids of the first-upload changes the authority has answered."""
        return {i for (i,) in self._s.query(SeedAck.entry_id)}

    def seed_acked_head(self) -> int:
        """The highest authority position any remembered answer came with."""
        return self._s.query(func.max(SeedAck.head_seq)).scalar() or 0

    def note_seed_acked(self, entry_ids: list[uuid.UUID], head_seq: int) -> None:
        """Remember these first-upload changes as answered (idempotent), with
        the authority's position (`head_seq`) when it answered."""
        wanted = [str(i) for i in entry_ids]
        known = {
            i
            for (i,) in self._s.query(SeedAck.entry_id).filter(
                SeedAck.entry_id.in_(wanted)
            )
        }
        self._s.add_all(
            SeedAck(entry_id=i, head_seq=head_seq) for i in wanted if i not in known
        )
        self._s.flush()

    def settle_seeding(self, limit: int) -> int:
        """Count at most `limit` of what a finished seed covered as sent (what
        `finish_seed` does, a part at a time). Returns how many: 0 when none
        are left. The seed stays open until `finish_seed`, so one stopped
        half way is finished by the next sync, as any interrupted seed is."""
        some = (
            select(AuditLog.id)
            .where(AuditLog.sync_state == "seeding")
            .limit(limit)
            .scalar_subquery()
        )
        done = self._s.execute(
            update(AuditLog)
            .where(AuditLog.id.in_(some))
            .values(sync_state="synced")
            .execution_options(synchronize_session=False)
        ).rowcount  # type: ignore[attr-defined]
        if done:
            self._expire_entries()
        return int(done or 0)

    def finish_seed(self) -> None:
        """The seed went in: what it covered counts as sent (a large seed is
        settled first with `settle_seeding`, a part per transaction)."""
        self._meta_row().seed_open = False
        self._s.execute(delete(SeedAck))
        self._s.execute(
            update(AuditLog)
            .where(AuditLog.sync_state == "seeding")
            .values(sync_state="synced")
            .execution_options(synchronize_session=False)
        )
        self._s.expire_all()

    def mark_all_synced(self) -> None:
        """Everything so far is covered by a snapshot the authority holds."""
        self._s.execute(
            update(AuditLog)
            .where(AuditLog.sync_state == "pending")
            .values(sync_state="synced")
            .execution_options(synchronize_session=False)
        )
        self._s.expire_all()

    def insert_entry(
        self,
        entry: SyncEntry,
        *,
        hub_seq: int | None,
        state: str = "synced",
        apply_state: str = "applied",
    ) -> None:
        """Keep an entry made elsewhere in this project's history, as it was."""
        note_change(
            self._s, entry.entity_type, entry.entity_id, entry.old_data, entry.new_data
        )
        batch_id = None
        if entry.batch is not None:
            batch_id = entry.batch.id
            if self._s.get(AuditBatch, batch_id) is None:
                self._s.add(
                    AuditBatch(
                        id=batch_id,
                        kind=entry.batch.kind,
                        label=entry.batch.label,
                        ref=entry.batch.ref,
                        created_at=_parse(entry.batch.created_at),
                    )
                )
                self._s.flush()
        self._s.add(
            AuditLog(
                id=entry.id,
                action=entry.action,
                entity_type=entry.entity_type,
                entity_id=entry.entity_id,
                old_data=entry.old_data,
                new_data=entry.new_data,
                delta=entry.delta,
                format=_format_of(entry),
                base_seq=entry.base_seq,
                op_id=uuid.UUID(entry.op) if entry.op else None,
                timestamp=_parse(entry.timestamp),
                batch_id=batch_id,
                actor=entry.actor,
                device=entry.device,
                device_id=uuid.UUID(entry.device_id) if entry.device_id else None,
                hlc=entry.hlc,
                hub_seq=hub_seq,
                sync_state=state,
                apply_state=apply_state,
            )
        )
        self._s.flush()
        newest_stamp.note(self._s, entry.hlc)

    def held_things(self) -> set[tuple[str, uuid.UUID]]:
        """What `held_entries` are about."""
        rows = self._s.execute(
            select(AuditLog.entity_type, AuditLog.entity_id)
            .where(
                _UNSETTLED,
                AuditLog.apply_state == "held",
                AuditLog.hub_seq.is_not(None),
            )
            .distinct()
        )
        return {(kind, thing) for kind, thing in rows}

    def held_entries(self) -> list[SyncEntry]:
        """Changes from the authority kept but not applied yet, oldest first
        (with this device's own sent again after a refusal, once taken)."""
        rows = (
            self._s.query(AuditLog)
            .filter(
                _UNSETTLED,
                AuditLog.apply_state == "held",
                AuditLog.hub_seq.is_not(None),
            )
            .order_by(AuditLog.hub_seq)
            .all()
        )
        return self._entries(rows)

    # An action cut across feed pages is kept on disk as it arrives, in state
    # `arriving` (nothing seen to hold it so far) or `arrhold` (some entry of it
    # must wait for a push of this device's own), until its last entry has
    # arrived and it is applied or held whole.
    def arriving_action(self) -> tuple[str | None, bool]:
        """The action still arriving (its `op`) and whether it is to be held,
        or (None, False). A lookup, not a scan: see `ix_audit_log_unsettled`."""
        row = (
            self._s.query(AuditLog.op_id, AuditLog.apply_state)
            .filter(_UNSETTLED, AuditLog.apply_state.in_(("arriving", "arrhold")))
            .limit(1)
            .first()
        )
        if row is None or row[0] is None:
            return None, False
        return str(row[0]), row[1] == "arrhold"

    def arriving_entries(
        self,
        op: str,
        after: int,
        limit: int,
        state: str = "arriving",
        upto: int | None = None,
    ) -> list[SyncEntry]:
        """The next `limit` entries of an action (in `state`) past number
        `after`, and no later than `upto` when given."""
        query = self._s.query(AuditLog).filter(
            _UNSETTLED,
            AuditLog.op_id == uuid.UUID(op),
            AuditLog.apply_state == state,
            AuditLog.hub_seq > after,
        )
        if upto is not None:
            query = query.filter(AuditLog.hub_seq <= upto)
        return self._entries(query.order_by(AuditLog.hub_seq).limit(limit).all())

    def drop_waiting(self) -> None:
        """Nothing held or still arriving is applied any more: the copy of the
        authority just written is past all of it."""
        self._s.execute(
            update(AuditLog)
            .where(
                _UNSETTLED,
                AuditLog.apply_state.in_(("held", "arriving", "arrhold")),
                AuditLog.hub_seq.is_not(None),
            )
            .values(apply_state="superseded")
            .execution_options(synchronize_session=False)
        )
        self._s.expire_all()

    def set_arriving(self, op: str, was: tuple[str, ...], now: str) -> None:
        """Move every entry of an arriving action from state `was` to `now`."""
        self._s.execute(
            update(AuditLog)
            .where(
                _UNSETTLED,
                AuditLog.op_id == uuid.UUID(op),
                AuditLog.apply_state.in_(was),
            )
            .values(apply_state=now)
            .execution_options(synchronize_session=False)
        )
        self._s.expire_all()

    def mark(self, entry_ids: list[uuid.UUID], state: str) -> None:
        """What became of these entries here (`AuditLog.apply_state`)."""
        for at in range(0, len(entry_ids), 500):
            self._s.execute(
                update(AuditLog)
                .where(AuditLog.id.in_(entry_ids[at : at + 500]))
                .values(apply_state=state)
                .execution_options(synchronize_session=False)
            )
        if entry_ids:
            self._s.expire_all()

    def record_waits_in(self, kind: str, entity_id: uuid.UUID, before: int) -> bool:
        """Whether a change numbered below `before` is kept, not applied, to a
        record that is in this collection (or of this kind) here, or that the
        change puts there."""
        column = Record.dataset_id if kind == "dataset" else Record.schema_id
        rows = self._s.execute(
            select(column, AuditLog.old_data, AuditLog.new_data, AuditLog.delta)
            .select_from(AuditLog)
            .outerjoin(Record, Record.id == AuditLog.entity_id)
            .where(
                _UNSETTLED,
                AuditLog.apply_state == "held",
                AuditLog.entity_type == "record",
                AuditLog.hub_seq < before,
            )
        )
        key = "dataset_id" if kind == "dataset" else "schema_id"
        return any(
            here == entity_id
            or str((entry_snapshots(old, new, delta)[1] or {}).get(key))
            == str(entity_id)
            for here, old, new, delta in rows
        )

    def drop_queued(self, entity_id: uuid.UUID) -> None:
        """A refused change to this thing that is to be sent again and hasn't
        been is not, nor the rest of its action."""
        queued = (
            _UNSETTLED,
            AuditLog.apply_state == "held",
            AuditLog.hub_seq.is_(None),
            AuditLog.sync_state == "pending",
        )
        rows = self._s.execute(
            select(AuditLog.id, AuditLog.op_id).where(
                *queued, AuditLog.entity_id == entity_id
            )
        ).all()
        ops = {op for _, op in rows if op}
        ids = {i for i, _ in rows}
        if ops:
            ids |= set(
                self._s.scalars(
                    select(AuditLog.id).where(*queued, AuditLog.op_id.in_(ops))
                )
            )
        self.mark_folded(list(ids), "synced")

    def waiting_from(self, kind: str, entity_id: uuid.UUID) -> int | None:
        """The number of the first change to a thing that is kept, not applied
        (one of an action being applied now counts). None: none is."""
        return self._s.scalar(
            select(func.min(AuditLog.hub_seq)).where(
                AuditLog.entity_id == entity_id,
                AuditLog.entity_type == kind,
                AuditLog.apply_state.in_(("held", "settling")),
            )
        )

    def purged(self, entity_id: uuid.UUID) -> bool:
        """Whether the authority has deleted this for good, as said here. (One
        it refused is numbered too, and superseded by what it settled on.)"""
        return bool(
            self._s.query(
                exists().where(
                    AuditLog.entity_id == entity_id,
                    AuditLog.action == "purge",
                    AuditLog.hub_seq.is_not(None),
                    AuditLog.apply_state != "superseded",
                )
            ).scalar()
        )

    def own_after(self, entry: SyncEntry) -> list[SyncEntry]:
        """This device's own changes to a thing made after `entry`, but for
        refused ones, in the order made."""
        rows = (
            self._s.query(AuditLog)
            .filter(
                AuditLog.entity_id == entry.entity_id,
                AuditLog.entity_type == entry.entity_type,
                or_(
                    AuditLog.id == entry.id,
                    and_(
                        AuditLog.sync_state != "rejected",
                        AuditLog.apply_state == "applied",
                    ),
                ),
            )
            .order_by(*_WRITE_ORDER)
            .all()
        )
        after = itertools.dropwhile(lambda r: r.id != entry.id, rows)
        return [
            e for e in self._entries(list(after)[1:]) if e.device_id == entry.device_id
        ]

    def entries_of_action(self, op: str) -> list[SyncEntry]:
        """The entries one action wrote here, in the order written."""
        rows = (
            self._s.query(AuditLog)
            .filter(AuditLog.op_id == uuid.UUID(op))
            .order_by(*_WRITE_ORDER)
            .all()
        )
        return self._entries(rows)

    def numbered_entries(
        self, kind: str, entity_id: uuid.UUID, from_seq: int
    ) -> list[SyncEntry]:
        """A thing's numbered entries from `from_seq` on that the authority did
        not supersede, in its order: the steps that take the thing to where the
        authority has it."""
        rows = (
            self._s.query(AuditLog)
            .filter(
                AuditLog.entity_type == kind,
                AuditLog.entity_id == entity_id,
                AuditLog.hub_seq >= from_seq,
                # Never a step of an action that has not all arrived: it is
                # applied (or held) whole, when its last entry is in.
                AuditLog.apply_state.notin_(("superseded", "arriving", "arrhold")),
            )
            .order_by(AuditLog.hub_seq)
            .all()
        )
        return self._entries(rows)

    @contextmanager
    def _numbering_has_no_deadline(self) -> Iterator[None]:
        """Numbering a backlog is one statement whose length is the backlog's:
        a host's `statement_timeout` (set for this transaction by the sync
        routes) must not cut it, or a big enough backlog would time out at
        every attempt and never be numbered. It is put back as it was for what
        follows. A lock wait is still bounded (`lock_timeout`)."""
        bind = self._s.get_bind()
        if bind.dialect.name != "postgresql":
            yield
            return
        was: str = self._s.execute(text("SHOW statement_timeout")).scalar_one()
        self._s.execute(text("SET LOCAL statement_timeout = 0"))
        yield
        # Only when the statement went through: after a failure the transaction
        # is aborted, and one more statement would hide the real error (a lock
        # timeout, a deadlock) behind "current transaction is aborted".
        self._s.execute(
            text("SELECT set_config('statement_timeout', :v, true)"), {"v": was}
        )

    def sequence_local_entries(self) -> int:
        """Authority: number the changes made on this instance itself, in the
        order they were made, so they join the feed. Returns how many.

        The feed's counter is taken first, then the pending rows are counted:
        a caller that waited for the lock finds the one before it already
        numbered them and has nothing left to do (selecting first would have
        every waiter number the same rows again). The numbering is one
        statement in the database (`row_number()` over the write order), so no
        row, and none of its JSON, is loaded and the counter moves once."""
        pending = (
            AuditLog.hub_seq.is_(None),
            AuditLog.sync_state == "pending",
            _SYNCED,
        )
        self._s.flush()
        if not self._s.query(exists().where(*pending)).scalar():
            return 0  # the common case: nothing to number, nothing locked
        self.lock_feed()
        # The numbers start where the counter stands now (held: nobody else
        # takes one). The rows numbered are the ones the statement sees, which
        # may be more than a count taken earlier would say if a local write
        # committed meanwhile (writes do not take the lock), so the counter
        # moves by what was numbered.
        base = self.head_seq()
        order = (
            select(
                AuditLog.id.label("id"),
                AuditLog.timestamp.label("timestamp"),
                func.row_number().over(order_by=_WRITE_ORDER).label("n"),
            )
            .where(*pending)
            .subquery()
        )
        with self._numbering_has_no_deadline():
            done = self._s.execute(
                update(AuditLog)
                .where(
                    AuditLog.id == order.c.id,
                    AuditLog.timestamp == order.c.timestamp,
                    *pending,
                )
                .values(hub_seq=order.c.n + base, sync_state="synced")
                .execution_options(synchronize_session=False)
            ).rowcount  # type: ignore[attr-defined]
        if done:
            first = self.reserve_hub_seqs(done)
            assert first == base + 1, "the feed counter moved while it was held"
        self._s.expire_all()
        # (an authority's own changes are taken now: no unit kept for them)
        unit_stamps.prune(self._s)
        return int(done)

    def _keys_after(self, seq: int, n: int) -> list[tuple[int, uuid.UUID | None, int]]:
        """Up to `n` numbered rows past `seq`, in order, as (number, action,
        payload size): what the page budget counts, read without the rows
        themselves, so choosing a page never holds more than it takes."""

        def width(col: Any) -> Any:
            return func.coalesce(func.length(cast(col, Text)), 0)

        size = (
            width(AuditLog.old_data) + width(AuditLog.new_data) + width(AuditLog.delta)
        )
        rows = (
            self._s.query(AuditLog.hub_seq, AuditLog.op_id, size)
            .filter(AuditLog.hub_seq > seq, _SYNCED)
            .order_by(AuditLog.hub_seq)
            .limit(n)
            .all()
        )
        return [(int(h), op, int(sz or 0)) for h, op, sz in rows]

    def entries_after(
        self, seq: int, limit: int, max_bytes: int | None = None
    ) -> tuple[list[SyncEntry], bool]:
        """Numbered entries past `seq`, in order, and whether more follow. The
        page is bounded by `limit` (an "at most") and by `max_bytes` of payload
        (`domain.sync_page`), and `more` is whether it stopped before the end.
        It ends with the action its last entry belongs to, never inside one,
        while the whole action fits (`ACTION_ENTRIES_MAX` entries, the byte
        budget): a device takes an action whole (a tree moved to another
        collection is one). One over that on its own is cut; the page then
        says more follows, and the device holds the part it has until the
        rest comes. Only the rows of the page are loaded."""
        max_bytes = budget() if max_bytes is None else max_bytes
        keys = self._keys_after(seq, limit + 1)
        kept, more = take(keys, [k[2] for k in keys], limit, max_bytes)
        if more and kept and kept[-1][1] is not None:
            kept, more = self._finish_action(kept, max_bytes)
        if not kept:
            return [], more
        rows = (
            self._s.query(AuditLog)
            .filter(
                AuditLog.hub_seq >= kept[0][0],
                AuditLog.hub_seq <= kept[-1][0],
                _SYNCED,
            )
            .order_by(AuditLog.hub_seq)
            .all()
        )
        return self._entries(rows), more

    def _finish_action(
        self, kept: list[tuple[int, uuid.UUID | None, int]], max_bytes: int
    ) -> tuple[list[tuple[int, uuid.UUID | None, int]], bool]:
        """Add the rest of the action `kept` ends in, if it fits the page. If
        it does not, the page ends before the action (it is sent whole in the
        next, alone) unless it is the whole page, when it is cut where it is."""
        op = kept[-1][1]
        used = sum(k[2] for k in kept)
        start = len(kept)
        while start and kept[start - 1][1] == op:
            start -= 1
        extra: list[tuple[int, uuid.UUID | None, int]] = []
        cursor = kept[-1][0]
        while True:
            more_keys = self._keys_after(cursor, 500)
            for key in more_keys:
                if key[1] != op:
                    return kept + extra, True  # the action ended; something follows
                if (
                    len(kept) + len(extra) >= ACTION_ENTRIES_MAX
                    or used + key[2] > max_bytes
                ):
                    if start:
                        return kept[:start], True  # sent whole in the next page
                    return kept + extra, True  # over the budget alone: cut
                extra.append(key)
                used += key[2]
            if len(more_keys) < 500:
                return kept + extra, False  # the action ran to the end
            cursor = more_keys[-1][0]

    def _entries(self, rows: list[AuditLog]) -> list[SyncEntry]:
        batch_ids = {r.batch_id for r in rows if r.batch_id}
        batches = (
            {
                b.id: SyncBatchInfo(
                    id=b.id,
                    kind=b.kind,
                    label=b.label,
                    ref=b.ref,
                    created_at=_iso(b.created_at) or "",
                )
                for b in self._s.query(AuditBatch).filter(AuditBatch.id.in_(batch_ids))
            }
            if batch_ids
            else {}
        )
        ids = [r.id for r in rows]
        superseded = (
            {
                op_id
                for (op_id,) in self._s.query(SyncOp.op_id).filter(
                    SyncOp.op_id.in_(ids), SyncOp.status.in_(("merged", "conflict"))
                )
            }
            if ids
            else set()
        )
        return [
            SyncEntry(
                id=r.id,
                action=r.action,
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                old_data=r.old_data,
                new_data=r.new_data,
                timestamp=_iso(r.timestamp) or "",
                actor=r.actor,
                device=r.device,
                device_id=str(r.device_id) if r.device_id else None,
                hlc=r.hlc,
                batch=batches.get(r.batch_id) if r.batch_id else None,
                hub_seq=r.hub_seq,
                superseded=r.id in superseded,
                delta=r.delta,
                op=str(r.op_id) if r.op_id else None,
                base_seq=r.base_seq,
            ).on_the_wire()
            for r in rows
        ]


def _format_of(entry: SyncEntry) -> int:
    """How an entry from sync is stored (`AuditLog.format`)."""
    if entry.action == "delete" and entry.entity_type == "record":
        return SLIM
    return 2 if entry.delta is not None else 1


def record_values(snap: dict[str, Any]) -> dict[str, Any]:
    """A record snapshot as the columns it fills, in the types they hold."""
    columns = {
        c.name: c for c in Record.__table__.columns if c.name not in _NOT_WRITTEN
    }
    return {
        name: _coerce(columns[name], value)
        for name, value in snap.items()
        if name in columns
    }


def _coerce(column: Any, value: Any) -> Any:
    """A snapshot's JSON value in the type its column holds."""
    if value is None:
        return None
    kind = column.type
    if isinstance(kind, _UTCDateTime) and isinstance(value, str):
        return _parse(value)
    if getattr(kind, "python_type", None) is uuid.UUID and isinstance(value, str):
        return uuid.UUID(value)
    if isinstance(kind, BigInteger) and isinstance(value, str):
        return int(value)
    return value


def _renamed(data: Any, key: str, old: str, new: str) -> Any:
    return {**data, key: new} if data and data.get(key) == old else data


def _plainly(error: Exception) -> str:
    """What the database refused, in a person's words (a person reads it: it
    becomes the reason of a refusal); its own are logged."""
    said = str(getattr(error, "orig", error)).strip()
    log.warning("sync: the database refused a change: %s", said)
    if "foreign key" in said.lower():
        return "Something it belongs to, or that belongs to it, is not there"
    if "unique" in said.lower():
        return "Another one with the same name or key is already there"
    return "It holds a value that can't be stored"


def _device_dto(row: SyncDevice) -> SyncDeviceDTO:
    return SyncDeviceDTO(
        id=row.id,
        name=row.name,
        device_id=row.device_id,
        public_key=row.public_key,
        created_at=_iso(row.created_at) or "",
        last_seen_at=_iso(row.last_seen_at),
        revoked_at=_iso(row.revoked_at),
        may_publish=bool(row.may_publish),
    )


def _login_dto(row: SyncLoginRequest) -> LoginRequestDTO:
    return LoginRequestDTO(
        id=row.id,
        user_code=row.user_code,
        device_id=row.device_id,
        public_key=row.public_key,
        created_at=_iso(row.created_at) or "",
        expires_at=_iso(row.expires_at) or "",
        name=row.name,
        approved_at=_iso(row.approved_at),
        denied_at=_iso(row.denied_at),
    )


def _invite_dto(row: SyncInvite) -> SyncInviteDTO:
    return SyncInviteDTO(
        id=row.id,
        name=row.name,
        created_at=_iso(row.created_at) or "",
        expires_at=_iso(row.expires_at) or "",
        used_at=_iso(row.used_at),
        revoked_at=_iso(row.revoked_at),
    )


def _conflict_dto(row: SyncConflict) -> SyncConflictDTO:
    return SyncConflictDTO(
        id=row.id,
        kind=row.kind,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        field=row.field,
        yours=row.yours,
        theirs=row.theirs,
        op_id=row.op_id,
        device_name=row.device_name,
        message=row.message,
        base=row.base,
        theirs_actor=row.theirs_actor,
        theirs_device=row.theirs_device,
        theirs_at=_iso(row.theirs_at),
        status=row.status,
        created_at=_iso(row.created_at) or "",
        resolved_at=_iso(row.resolved_at),
        resolution=row.resolution,
        code=row.code,
        retries=row.retries or 0,
        retried_at=_iso(row.retried_at),
    )
