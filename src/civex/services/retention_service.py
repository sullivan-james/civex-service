"""Clean-up by age: deleted items, change history and workflow runs.

What is kept, and for how long, is the `[retention]` settings; a clean-up
applies them, or deletes everything older than dates a person gives, per kind.
Every kind defaults to keep-forever, so nothing is removed until someone asks,
except the values of old record changes: after `values_days` (a year by
default) an entry keeps only who, what and when. The server drops them once a
day (`thin_values`, which a host calls on its own schedule), and a clean-up
from the settings does it too.

The order matters: deleted collections and schemas go first (their records go
with them, without a line each in history), then the records deleted on their
own, then history older than the cutoff, so the purges just made are the newest
entries and are kept. Files nothing refers to any more are the file clean-up's
job (`GCService`); run it afterwards to reclaim the space.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

from civex.config import RetentionConfig
from civex.domain.dtos import RetentionCutoffs, RetentionReportDTO
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.repositories.protocols import (
    AuditRepository,
    SyncRepository,
    WorkflowJobRepository,
)
from civex.services.collection_service import CollectionService
from civex.services.record_service import RecordService
from civex.services.schema_service import SchemaService


# Entries thinned per statement (and, from `thin_values`, per transaction).
THIN_CHUNK = 2000
# Days the authority keeps its answer to a change a device sent as taken or
# refused (a merged or conflicting one is kept for good). One sent again later
# is answered from the history (`SyncRepository.get_op`).
OPS_DAYS = 90


def _utc(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


class RetentionService:
    def __init__(
        self,
        record_svc: RecordService,
        collection_svc: CollectionService,
        schema_svc: SchemaService,
        audit: AuditRepository,
        jobs: WorkflowJobRepository,
        retention: RetentionConfig,
        protect_unsynced: bool,
        sync: SyncRepository,
    ) -> None:
        self._records = record_svc
        self._datasets = collection_svc
        self._schemas = schema_svc
        self._audit = audit
        self._jobs = jobs
        self._retention = retention
        # With a remote, history the authority hasn't acknowledged
        # (`sync_state` pending) is the only copy it is missing, so it is kept.
        self._protect_unsynced = protect_unsynced
        self._sync = sync

    def settings_cutoffs(self, now: datetime | None = None) -> RetentionCutoffs:
        """The cutoffs the settings imply right now: a kind left at keep-forever
        (or, for deleted items, without auto-delete) has none."""
        now = now or datetime.now(timezone.utc)
        r = self._retention
        return RetentionCutoffs(
            deleted_before=now - timedelta(days=r.purge_after_days)
            if r.auto_purge_deleted
            else None,
            audit_before=now - timedelta(days=r.audit_days) if r.audit_days else None,
            runs_before=now - timedelta(days=r.run_days) if r.run_days else None,
            values_before=now - timedelta(days=r.values_days)
            if r.values_days
            else None,
        )

    def forget_purged(self, dry_run: bool = True) -> int:
        """Delete the history of records that were permanently deleted before
        that removed it. Permanent deletes now remove it themselves; this is for
        what they left behind. Returns how many entries there are (or were)."""
        found = self._audit.count_orphaned_records()
        if not dry_run and found:
            found = self._audit.forget_orphaned_records()
        return found

    def cutoffs(
        self,
        from_settings: bool = False,
        deleted_before: datetime | None = None,
        audit_before: datetime | None = None,
        runs_before: datetime | None = None,
    ) -> RetentionCutoffs:
        """What to clean up: the settings' cutoffs (`from_settings`), and/or a
        date given outright for any kind, which wins over the setting for it."""
        base = self.settings_cutoffs() if from_settings else RetentionCutoffs()
        return RetentionCutoffs(
            deleted_before=deleted_before or base.deleted_before,
            audit_before=audit_before or base.audit_before,
            runs_before=runs_before or base.runs_before,
            values_before=base.values_before,
        )

    def run(
        self, cutoffs: RetentionCutoffs, dry_run: bool = True
    ) -> RetentionReportDTO:
        """Remove what is older than the cutoffs, or with `dry_run` (the
        default) only count it. A cutoff of None leaves that kind alone."""
        report = RetentionReportDTO(dry_run=dry_run)
        if cutoffs.deleted_before:
            self._deleted(_utc(cutoffs.deleted_before), report, dry_run)
        if cutoffs.audit_before:
            self._history(_utc(cutoffs.audit_before), report, dry_run)
        if cutoffs.runs_before:
            self._runs(_utc(cutoffs.runs_before), report, dry_run)
        if cutoffs.values_before:
            cutoff = _utc(cutoffs.values_before)
            if dry_run:
                report.values_thinned = self._audit.count_thinnable(
                    cutoff, self._protect_unsynced
                )
            else:
                report.values_thinned = sum(self._thin(cutoff, THIN_CHUNK))
        return report

    def thin_values(
        self, now: datetime | None = None, chunk: int = THIN_CHUNK
    ) -> Iterator[int]:
        """Drop the values of record changes older than the settings'
        `values_days` (nothing when it is off), a chunk at a time, oldest
        first: yields how many each chunk thinned. The caller commits after
        each, so a long first pass never holds one long transaction; stopping
        between chunks is safe, and the next pass carries on.

        First, whatever the settings, the authority forgets its answers to
        changes received more than `OPS_DAYS` ago (`prune_ops`), yielding 0
        after each chunk so it is committed: none of it is a value thinned."""
        when = _utc(now or datetime.now(timezone.utc))
        for _ in self._sync.prune_ops(when - timedelta(days=OPS_DAYS), chunk):
            yield 0
        before = self.settings_cutoffs(now).values_before
        if before is None:
            return
        yield from self._thin(_utc(before), chunk)

    def _thin(self, cutoff: datetime, chunk: int) -> Iterator[int]:
        after = None
        self._number_own()
        cap = self._audit.first_recent_number(cutoff)
        while True:
            done, after = self._audit.thin(
                cutoff, self._protect_unsynced, chunk, after, cap
            )
            if done:
                yield done
            if after is None:
                return

    def _number_own(self) -> None:
        """Before history goes: an authority's own changes get their numbers
        (as when a device next asks for them), or what they changed would never
        be known to a device that comes later."""
        if self._sync.head_seq():
            self._sync.sequence_local_entries()

    def _deleted(
        self, cutoff: datetime, report: RetentionReportDTO, dry_run: bool
    ) -> None:
        collections = [
            d
            for d in self._datasets.list_deleted()
            if d.deleted_at and _utc(d.deleted_at) < cutoff
        ]
        schemas = [
            s
            for s in self._schemas.list_deleted()
            if s.deleted_at and _utc(s.deleted_at) < cutoff
        ]
        report.deleted_collections = len(collections)
        report.deleted_schemas = len(schemas)
        report.deleted_records = len(self._records.purgeable_deleted(cutoff))
        if dry_run:
            return
        for collection in collections:
            try:
                self._datasets.purge(collection.name)
            except (NotFoundError, ValidationError) as e:
                report.deleted_collections -= 1
                report.skipped.append(f"Collection '{collection.name}': {e}")
        for schema in schemas:
            try:
                self._schemas.purge(schema.name)
            except (NotFoundError, ValidationError) as e:
                report.deleted_schemas -= 1
                report.skipped.append(f"Schema '{schema.name}': {e}")
        # Whatever the collections and schemas did not take with them.
        left = [rid for rid, _, _ in self._records.purgeable_deleted(cutoff)]
        self._records.purge_records(left)

    def _history(
        self, cutoff: datetime, report: RetentionReportDTO, dry_run: bool
    ) -> None:
        if not dry_run:
            self._number_own()
        counted = self._audit.count_prunable(cutoff, self._protect_unsynced)
        report.audit_entries = counted["entries"]
        report.audit_kept_restorable = counted["kept_restorable"]
        report.audit_kept_unsynced = counted["kept_unsynced"]
        report.audit_kept_first_and_last = counted["kept_first_and_last"]
        if dry_run:
            return
        report.audit_entries, report.audit_batches = self._audit.prune(
            cutoff, self._protect_unsynced
        )

    def _runs(
        self, cutoff: datetime, report: RetentionReportDTO, dry_run: bool
    ) -> None:
        report.runs, report.run_steps = self._jobs.count_finished_before(cutoff)
        if not dry_run:
            self._jobs.delete_finished_before(cutoff)
