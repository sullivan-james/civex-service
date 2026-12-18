# Files and stores

Object stores, drives, and files by name and folder.

Moved verbatim from CLAUDE.md; the rules an agent needs before touching any file stay there.

### Object stores and drives

- `ObjectStore` (what every file-handling service sees) and `VolumeStore(ObjectStore)` (drives as places; only `StoreService`, the transfer engine and the folder-making parts of `FileAccessService` need it). `context.make_store` picks drives or an S3 bucket from the settings; a bucket is one always-online volume. Only `BucketService` switches between them, and only while the place being left holds no files.
- Where files are is answered from the `stored_objects` inventory (one row per copy), never by listing a bucket or walking a drive. A query asking whether a file is here joins `inventory.stored_files()`.
- **Each record's file points at exactly one copy** (`file_references.volume`), kept right in three places only (citing a file, recording a copy, removing a copy). `_existing_copy()` is the one dedup rule; `transfer_engine.plan_steps` + `placement.file_step` the one move rule behind previews, the move dialog and the engine.
- **A volume's name is its permanent key; its `label` is what it is called.** Every reference (`stored_objects.volume`, `file_references.volume`, placements, the queue, export definitions, transfer specs) uses the key, so a rename (`StoreService.rename_volume`) changes only the label and rewrites nothing. Anything shown to a person uses `StoreConfig.label_of` (server) or `useVolumeLabel`/`driveName` (app); URLs and requests keep the key. A file value never names a volume (`FileRef.to_dict`); old values that do are kept as stored.
- Volume definitions live only in `config.toml` (`[store.volumes.<name>]`); the DB holds only the inventory. `volume_status(name)` is the single "can this volume be used?" decision. `StoreService.inspect_path()` the single "can this folder become a volume?" rule. A missing volume root is never created on demand (except a relative path inside the project), and reconcile skips unreachable volumes, so an unplugged drive never loses its inventory.
- Anything touching a volume outside the project goes through `fs_locations.guarded()`, so a dead mount becomes `offline` instead of freezing a request.
- **The transfer engine's per-file order is the whole safety argument; don't reorder it**: copy to scratch on the target while hashing (must match), optional read-back, atomic rename, record + commit, *then* remove from the source. Resume rediscovers work from the source's contents (no cursor). Transfers run one at a time under the store's PID-owned transfer lock; GC takes a mutually exclusive lock. `save_config` is atomic because transfers rewrite config.toml while requests read it.
- SQLite uses `busy_timeout`; WAL is deliberately not used (sidecar files break copying the DB and it is unreliable on network/WSL drives).
- A deleted record's files are outside placement policies (storage report, moves, sync downloads count live records) but not safety ones (clean-up keeps them, emptying a drive moves them).
- The app says "drive", never "volume"; code, CLI and server messages say "volume".

### Files by name and folder

- `FileAccessService` turns a `FileSelection` into a plan, then optionally an export. **Plan before action**: `plan()` makes nothing and says what is unreachable; `export()` refuses unless `allow_partial`.
- **One path rule** (`domain/file_access.py`): the names of the records above a file, then its `resolved_filename`; clashes get a short id (`folder_segments`, `file_names_in_folder`). Files and tables get their folders in the same pass. Don't write a second path rule.
- It never searches or walks: sources come from `VolumeStore.path_on`, records in pages; `test_a_big_selection_costs_a_fixed_number_of_queries` holds it constant.
- Exports: hard links where possible, else copies; **linked files are read-only** (they *are* the stored file). **No symlinks.** Anything that removes or replaces a stored or exported file goes through `file_modes.remove`/`replace` (Windows refuses to delete read-only files). An export folder is ours only if it has `.civex-export.json`; removal deletes exactly the marker's files.
- Tables: `domain/tables.py` is the one rule for formats and cells; `table_rows()` the only row builder; `services/table_files.write_table` the one writer; `services/archive.build_download` the one "hand it over" rule (zip or lone table).
- `domain/file_access.place_of` is the one rule for where a file is; `FileAccessService.chosen` the one rule for which files a person picked.
- A saved view is not an export definition, and there is no separate "export preset" concept.
- Exports offer **Save to a folder** (any folder, picked with the app's folder browser) or **Download a zip**; how a folder is made (links or copies) is never asked. **Change storage drive…** is housekeeping, never beside Export.
- **The files list is answered from the database, never from a plan.** `FileAccessService.listing`/`chosen` read only the records the catalog says hold a file, in one statement whatever the size (`RecordService.held_files`); planning every file of a selection took minutes at 100k+ records. A plan of files stays *lean* (`_lean`) unless it makes a table.
