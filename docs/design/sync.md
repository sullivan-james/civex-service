# Sync

The sync protocol: authority, conflicts, wire shapes, security and hosting surface.

Moved verbatim from CLAUDE.md; the rules an agent needs before touching any file stay there.

### The total-apply rule

What the authority says always has somewhere to go. `SyncService._bring_in` is the one function that decides: it takes a thing through the authority's numbered changes in order, inside one savepoint, and each incoming change is then exactly one of:

- **APPLIED**: the thing is as the authority has it (`audit_log.apply_state = 'applied'`).
- **WAITING**, with a reason: nothing of it was written, the change is kept on disk (`'held'`) and tried again whenever anything else comes in or goes out, so it goes in by itself once its cause clears (a parent not here yet, an unsent change of this device's own to the same thing, an action not all here). The cursor may pass it because it is kept.
- **DISPLACES local work**: the authority's state goes in and this device's own is kept for the person as an item to review: a value that clashed, a name that steps aside (`name_2`), an edit to something purged, a refused schema or field change.

```
arrives -> thing or its action has unsent work here? -> WAITING (own change; shown as unsent)
        -> apply in a savepoint -> ok            -> APPLIED (any waiting item is closed)
                                -> can't, why    -> WAITING (why; item `waiting`)
WAITING -> every page, and after every push -> try again from the first kept change
```

There is no "could not apply, moved on". A `waiting` item is never stored knowledge: after each pull the items are made to match the changes still kept, so one can't outlive its cause, nor a kept change lack one. Nobody settles it; it says what it waits for. A purge step makes the ones before it moot.

Three things must not overtake a kept change:

- **The purge of its collection or kind** (`_overtakes`): it takes what is in it *here*, and the kept change may be the record leaving. It waits too.
- **A copy made while the person works** (`_keep_unsent`): what they changed since the copy began is left, and the authority's state is kept behind it.
- **The device's own change, seen in the feed before its answer** (`mark_seq`): a lost answer. Only the answer says what clashed, so the change stays pending and is sent again; the authority repeats what it said.

**A delete or restore of a collection or kind is not worked out again here.** The authority gives each record it touched an entry of its own, so a device follows those, whatever it held at the time. Of the records in it, only those the authority hadn't got by then (`_not_there_by`: unsent, numbered later, or refused when they were made) go with it on the device, and only those that went that way come back with it (`_gone_only_here`). In the same way, a record goes straight to where the last kept change puts it: a collection it only passed through may be gone.

What is unsent is asked again before each page is written (feed or copy), never once for a whole pass: people work while a page is on its way. A purge says what it had not seen *before* it erases the history that shows it (`_kept_for`).

A change to something this copy let go of (it was in a collection purged here, and had left it on the authority) can never go in: the device copies again (`_let_go_of`).

**A refused schema or field change is parked.** The authority's answer carries what it holds of the thing; the device takes that (a thing the authority never had goes to the trash) and the refused version stays in the open item. *Retry* (the person, or the device itself with growing gaps) sends it again without putting it in the live tables; it goes in when it is accepted.

| Path that writes what the authority says | Through `_bring_in`? |
|---|---|
| one change of the feed (`_take`), a kept one tried again (`_replay_held`), an action cut across pages (`_settle_arriving`) | yes |
| a run of plain changes to different records (`_run`) | a shortcut for what is certain to be APPLIED; any doubt goes one at a time through `_bring_in` |
| what a refused structure change is put back to (`_park`), one thing of a copy (`_join_one`) | write a state, not a change; one that can't go in is kept as a change and is then WAITING like any other |
| the copy itself: join, copy again, a newly readable collection (`_copy_state`, `_copy_again`, `_copy_collection`) | C5: needs one read of "what changed after N, as it is now", each item handed to `_bring_in` as a change numbered by its thing; then their in-memory `waiting` lists, the purge of what was not listed and `_write_page` go |

**A new thing says what its device had seen too.** The answer to a create can be lost, and forgotten by the authority, before the create is sent again. If someone else deleted the thing for good after its `base_seq`, it was taken once and is answered as taken (`purged_after`); made again by someone who had seen the delete, it goes in.

**The authority keeps each thing's latest change** (`entity_versions`, and `entity_departures` for the collections a record has left), after the thing is gone and after its history is forgotten. Nobody writes them with a change: `sync_meta.versions_to` says how far the numbered history has been read, and `_versions.fold` reads on from there, for whoever reads the tables and before anything erases history (`test_versions.py` finds any that doesn't). A project from before them is read from the start the first time; what it had already forgotten by then (`versions_from`) is not in there.

**A purge is guarded.** It carries how far its device had read (`base_seq`, as a record's delete does). If anyone else changed the thing, or anything that would go with it, after that, the authority refuses it like a delete that met an edit: the thing stays, the device gets it back, and an item says so. It is never sent again (no *Retry*): it would take what was done since. A purge the authority takes is published member by member: each record that went leaves its own tombstone.

**Every feed page says whether the reader can go on from where it is.** The device sends its cursor and the mark of the change it stopped at (`FeedPage.mark`). Once the page is read (history can be thinned while it is, and `feed_floor` rises with it), the authority compares: a cursor below `feed_floor` (`reset = "floor"`), or past the head or at a number that is now another change, i.e. the authority was restored from a backup (`reset = "log"`), means the device copies again instead of taking the page. A number whose change is no longer held can't be compared and is trusted. After `"log"` the device finds the last change both still have under one number (`_still_agree`), and sends everything it holds from after that again, under the same ids whoever made it: two devices sending one change send the same, and a newer value is judged against what was done since like any edit made away. Whatever the authority still lacks then is sent as new, never removed. A device that joined after the backup has no history from before it joined, so an edit only it could tell of is not found.

### Sync

Star topology: a project follows one **authority** (`civex serve` with `[sync] serve = true`). Devices push their `audit_log` entries; the authority merges, numbers and serves a feed. A project serves or follows, never both (`SyncService._one_role`).

- **Conflict policy**: the authority's value stays; the losing value is kept in `sync_conflicts` on the device whose change didn't go in. Edit-vs-delete keeps the record. Merge is three-way per field (`domain/merge.py`). **Data rules are soft**: `RecordService.check_incoming` returns `unfit` findings (required field empty, `RuleBroken` restriction) instead of raising; the record is taken in (bulk path included, no extra queries) and the answer carries one `unfit` item per field (status unchanged). New records are judged in full, edits by changed values plus required fields they empty. The flag is the authority's judgement, computed from its rules and data: a copy shows it and clears the pusher's `unfit` item only when level with the authority (nothing unsent, feed read to head; `_settle_flags`), judging the records the push answered or the pull brought (all flags if a schema/field came in), so a fix or delete elsewhere clears it on the next sync and a stale local schema never does. The data-quality check lists the record for everyone. Locally saved data can arrive flagged: the authority's rules decide. File and geo restrictions stay hard refusals for now. A value that is not of its field's kind (a `ValidationError` that is not `RuleBroken`, incl. a wrong-kind value or malformed date), a taken key or a missing reference still refuse.
- **The authority holds an incoming change to what a local edit must pass** (`domain/sync.problem_with` for shape, `RecordService.check_incoming` for records, `ProjectRules` for cross-kind rules after writing). One odd change is refused by itself, never failing the push.
- **A name is one thing's** (`_NAMED` in `sync_repo.py`: schemas, collections, live fields, views). The authority refuses a second in plain words. A device writing what the authority says goes through `SyncApplier.take` (feed) or `write` (copy), where whatever else has the name here steps aside to the next free one, its unsent changes saying so (`rename_unsent`) and what names a field of its own following (`SchemaService.renaming_field`). What the database refuses as it is written is turned into a plain `ValidationError` by `SyncRepository.savepoint` (a refusal, or a change that waits), in a push, the feed and a copy alike. The one rule checked only at commit is a record's place under its parent, which `RecordRepository.follow_parents` keeps.
- **What a purge leaves in the feed**: the record's, collection's or kind's own tombstone, and one for each record that went with it. Only the authority writes those: a device's own purge of a container says just that. A forgotten move raises `feed_floor` (a device limited to the collection it left has no other word of it); other forgotten history does not.
- **One action is taken whole** (entries sharing `op_id`): never split one when sending; the authority settles it in one savepoint, or keeps / puts back the whole thing.
- **Apply the authority's entries for a thing in order** (`SyncService._replay`). Applying an older state over a newer rolls it back; `tests/sync/test_convergence.py` exists for exactly this (`CIVEX_SYNC_SEEDS=300` runs more).
- Peer routes commit **before** responding (`Depends(get_ctx, scope="function")`), and `push` takes the feed lock first. Don't change either.
- **Files and data converge separately.** A change is never held for a file, and nothing about files owed is stored: it is worked out each time from `file_references` and the authority's answers. Don't reintroduce either.
- Deletes use one stamp for the entry and `deleted_at`, so every device stamps identically; deletes/restores don't bump `updated_at`.
- **Releases are never synced** (protocol 6): `NOT_SYNCED_KINDS` is outside `ENTITY_ORDER`, the authority refuses a pushed one (`REFUSAL_NOT_SYNCED`) before anything else, feed/snapshot/counts and a device's pending/unsent count leave them out (`sync_repo._SYNCED`), and release-owned `file_references` are not files a device sends or fetches. Protocol 3-5 peers are answered, never errored (empty `/snapshot/release`).
- **What travels is `WIRE_FIELDS`**, held by `tests/sync/test_wire_shapes.py` and `wire_shapes.json`. Changing it means raising `PROTOCOL_MAX`, recording the new shape and serving the previous version through an adapter in the peer router. Compatibility is the protocol range alone; civex versions are shown, never compared to refuse. A kind or field newer than a device's protocol is held back by `KINDS_SINCE`/`FIELDS_SINCE` in the peer router's adapter (`kinds_for`/`snapshot_for`/`entry_for`), never in the core.
- **Protocol 9** (the only one served; an authority and its devices update together): a field carries `description` and `term`, a schema `term` (an absolute IRI naming the concept in a shared vocabulary, `domain/iris.validate_term`), and a unit's rules may carry a UCUM code (`restrictions.unit_code`, `domain/units.py`). A record's create or edit carries `units` (`SyncEntry.units`): for each field it gives a value, the unit the device had when the value was written ([symbol, code]; a field with no unit is left out); the authority refuses it where its own unit differs (see the unit lock in [data-model.md](data-model.md)).
- `audit_log.apply_state` is `applied`, `held` (this device has an unsent change to that thing) or `superseded`.
- Security: devices join by one-time invite or approved login and sign in with an Ed25519 key (`civex/keys.py` is the one crypto module); only `join` and `session` take no token. On a serving project remote hosts reach only `/api/sync/v1/`; an authority on a network runs `civex serve --sync-only` behind the proxy. Devices connect only over `https://` (or `http://` to loopback; `domain/hosts.is_loopback`). Device id and keys live in `~/.civex/sync.toml`, never in the project folder.
- `ssh://` addresses are HTTP through an SSH tunnel, not a second transport.
- Workflows are shared through the library, never synced, and **nothing is written into `_civex/workflows` by sync or publishing**. The authority checks text without running it. A workflow with custom code (a plugin, `script:`/`cmd:`) is never accepted.
- Failures go through `domain/sync.plain_failure` (plain words; technical text in `detail`). A sync failure is not toasted; the status bar holds it.
- A new sync scenario goes in `civex.testing`, with a thin wrapper test in `tests/sync`. `tests/sync/test_invariants.py` must keep passing.
- **Hosting surface for workflows.** `civex.workflows.host` is public to hosts, in one module: `run_pending(project, workflows=, place=)`, `list_definitions(project | {name: text})` (summaries plus a stable sha256; a project's own come from its library), `match_triggers(project, definitions, after, through=)` (which workflows a feed range starts, on which record ids; bounded, one pass), `next_fire(cron, after)`, and the `StepRunner` protocol; `Project.step_runner` is how a host supplies who runs program steps. `AppContext.job_svc.enqueue_run/enqueue_scheduled` queue runs. A scheduled run (`schedule: {cron, schema?, where?, limit?}`) is about those records, or about none (`workflow_jobs.record_id` is nullable). Everything else in `civex.workflows` is private.
- **Hosting surface for the database.** `civex.db.migrate` is public to hosts: `ensure_schema_current(engine)` migrates, `schema_status(engine)` only reports (`SchemaStatus`) and honours a `search_path` on the engine. A host that wants to refuse a stale tenant calls `schema_status`, never a migration attempt. A host that wants a PostgreSQL `records` table (made with partitioning off, or before it existed) hash-partitioned calls `convert_records_partitions(engine, n)` and reads the layout with `records_partitioning(engine)`; hosts never import `civex.db.partitioning`.
