# Analysis and releases

Summaries and charts, releases, data checks, notes, bundles and retention.

Moved verbatim from CLAUDE.md; the rules an agent needs before touching any file stay there.

### Summaries and charts

- `RecordService.summarise(query, SummaryRequest)` groups exactly the records a `RecordQuery` lists; `domain/summary.py` is the request, the one written form (`parse_group_by`/`parse_measure`, shared by CLI, API and address) and the result, whose rows carry `where` (the filter tree listing that group, so drilling in is the filter's own rule). Which measures and groupings a type allows is `FieldTypeDescriptor.measures`/`grouping`/`buckets`, never a second table. `summary_sql.py` is one statement on both dialects (`test_one_statement_however_many_records`). Maps: `RecordService.points`.
- **A chart is one definition** (`domain/charts.py`, `parse_chart(s)` the one check), **one renderer** (`components/charts/ChartView`), **one service call**, used by the explorer, a kind's Charts tab and the Analytics page. A chart says nothing about which records: it counts what it is shown beside. A kind's charts (`schemas.charts`) are part of the schema's snapshot, so they are audited, synced, bundled and kept in step on field rename/delete (`_rewrite_charts`). The Analytics page is one synced thing per project (`dashboards`, fixed `DASHBOARD_ID`); `DashboardService` leaves an existing card alone even when its field is gone (it shows a `problem`).
- **One filter, one tree** (`utils/chartFilter`, the one rule): clicking a bar adds or removes its `where` in the explorer's own filter tree, so bar picks and builder filters are the same thing. A chart's bars are lit, and its term left out of what it counts, only while the tree holds one simple choice about its field; anything else is left as written and never rewritten. `utils/summaryChart.buildSummaryChart` is the one rule for a chart's form.
- No charts by default and none suggested from the data (tried and removed). Changing a kind's charts in a list saves for the kind at once; there is no per-person set.

### Releases (frozen, citable copies)

**Releases belong to a host, never a personal device, and are never synced** (`features.RELEASES`, the `RELEASE` permission, protocol 6): the desktop has no release commands or pages at all (`civex release` only says so; old local releases are simply not shown); `GET /releases/{name}/bundle` streams one bundle with the files (`ReleaseService.full_bundle`) and `civex clone <url> --release NAME` reads it into a new, read-only (`[project] read_only`) project. `ReleaseService` makes a small bundle of **records** plus `release.json` and `CITATION.cff`. **Files are referenced, never copied**: a release is a third owner in `file_references` (`release_id`), so GC, "used by", pointers and moves treat it like any owner, with no special case; making one is catalog-only and asks no drive. Per-record hashes are one definition (`rules.record_hash`, keyed by field id, stored live fields only), so a rename changes no record; **the content hash is over contents, never zip bytes**. A release is **never deleted**: `correct` changes only `METADATA_FIELDS`, `withdraw` keeps data, `yank` (irreversible) disowns files and leaves a citing tombstone. **What changed since is a comparison of the data, never history** (`compare`, paged). Getting files out goes through `FileAccessService.with_records(FrozenRecords)`, so the one path rule, plan and export apply. Code (workflows, plugins) is left out unless `include_workflows`. Chosen records come with what is inside them (`ReleaseScope.below`).

### Data checks

`QualityService` says what in the records a `RecordQuery` lists needs a look by **asking the rules that already exist, never a copy of them** (`restriction_problem`, `key_duplicates`, `reference_problems`, `place_of`). One walk (`_walk`) is behind `check`, `records_with` (what the explorer ticks and hands to bulk edit) and `check_field` (rules as they would be); a fixed number of queries per page. Not in `civex doctor` (it would read every record).

### Notes on records

`domain/notes.py` + `NoteService`: notes are their own kind (`note`, `record_notes`), in **threads one level deep** (a reply to a reply joins the thread). Resolving always acts on the thread's first note; a reply to a resolved thread reopens it in one action. Deleting a thread's first note hides its replies without stamping them. Each write is a history entry; a record purge takes its notes and their entries. Open notes are the filter field `@open_notes` and are read set-level (`open_notes_of`). The one place to see everything open is All records filtered with every kind (`schema=*`). There is no review status (a sign-off is a choice field). Deliberately not local: mentions, notifications, assignment, inboxes, unread state, reactions.

### Bundles

`BundleService` exports/imports a zip of schemas, collections, records (`records.jsonl`), optional files and workflows. Import writes each record through `RecordService.add(record_id=, ...)`, so validation, references, uniqueness, history and sync all apply; files go through `FileService.store`; workflow/plugin members pass `member_name_problem`. Not carried: history, views, saved exports, settings. In the app a bundle is "a copy for another project": "Export" on screen only ever means files and tables for use outside civex (code, CLI and API keep "bundle"). Copies are written straight into a folder of this computer through `FileAccessService.save_to`, the one rule, not through the browser.

### Retention

`RetentionService` runs only when started by a person or cron (no scheduler) and counts first (`dry_run` default). History pruning keeps entries about anything currently deleted and each thing's first and latest entry. Unreferenced files afterwards are `GCService`'s job.
