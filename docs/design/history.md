# History

The audit log: completeness, storage, revert and restore.

Moved verbatim from CLAUDE.md; the rules an agent needs before touching any file stay there.

### History (audit log)

- **History is complete, and `tests/services/test_audit_replay.py` holds it**: replaying each thing's entries must reach the database. Anything that changes a schema, field, collection, view or record writes an entry, including side effects on other things. Cascades (a schema/collection delete or restore) write an entry per record (`services/cascades`).
- Storage: `audit_diff.stored_form` is the one rule (whole for create/delete, a `delta` for edits). **Read an entry only through `audit_diff.entry_snapshots`**, never the columns. `diff_entry` is the one place a diff is made, `AuditService` (`ctx.history_svc`) the one place it is served. Entries from older releases (whole snapshots, name-keyed) still read the same way; `tests/db/test_upgrade_from_releases.py` opens real old databases; add a fixture per release.
- `audit_log.local_seq` is write order (never wall-clock time or `rowid`): a new entry is numbered above every entry there is, by a sequence on PostgreSQL and by a trigger reading `max(local_seq)` through its index on SQLite (migration `b8e5a1c4d7f2`). Whatever writes entries with numbers of their own (`db/move`) must move the sequence up (`_carry_on_numbering`). It is this copy's own order; sync's cursors and `feed_floor` use `hub_seq`. `op_id` groups one action's entries; `batch_id` groups bulk operations into one Activity event (`LocalAuditRepository.batch`, which joins an enclosing batch).
- Revert is records-only and applied only through `RecordService.update/delete/restore` (`plan_revert` is the one rule; a bulk edit is undone whole with `revert_batch`/`revert_batch_chunks`: planned with the same rule (`_plan`) but over a chunk as a set, and saved through `RecordService.put_fields_back`, the bulk edit's chunk save; don't turn it back into a per-entry `plan_revert` + `update` walk. A field edited since is a conflict (left unless forced); other fields of that record are still put back).
- Restore: `RecordService.restore_plan` is the one "can this come back" rule. A delete stamps everything it cascades to with one `deleted_at`, and restore uses it to bring back only what was deleted together. Deletes must be undoable in parts (`only_this`, `with_parents`, `restore_records`).
- Purging a record deletes its history and leaves one tombstone (`audit_diff.tombstone`).
- History filters reuse the records' filter machinery (`domain/filters.py`; `AUDIT_FIELDS`), as runs do (`RUN_FIELDS`); don't write a filter system of your own.
