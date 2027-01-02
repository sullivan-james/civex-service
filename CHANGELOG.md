# Changelog

One section per tagged release: `## vX.Y.Z — <label> (YYYY-MM-DD)`. Every
`v*` tag must have a matching entry here *before* the tag is pushed —
`.github/workflows/release.yml` fails the release job if it's missing (see
PRODUCTION_READINESS.md §4a). A pre-release tag (`v1.3.0rc1`) may use the
final version's entry or `## Unreleased` instead of one of its own. The version itself has one source of truth,

## Unreleased

### Added

- **Installing a shared workflow shows its code first.** The plan lists every
  file of the workflow's folder (version, hash, whether yours stays) and every
  command it runs, and `civex sync library install` asks whether you trust it.
  Only the files the workflow was published with are written, at those versions,
  with their hashes checked. `InstallPlan` has `files` and `commands`.
- **The local server answers its own app only.** Requests that a page of another
  site makes a browser send to the API are refused, also for reading, and a
  terminal connection must come from the app. A server that serves a project
  for syncing answers other machines only on the sync address, whatever they
  call themselves.
- **Connecting OpenRouter uses PKCE**, which OpenRouter now requires, and only a
  sign-in started from the AI settings can finish.
- **Two people saving at once can't both use the same unique value.** The second
  is refused, as it is when they save one after the other.
- **"Contains" finds `%` and `_` as written** instead of treating them as "anything".
- **Limits:** a filter has at most 500 conditions, 20 levels and 10,000 listed
  values. A bundle that would unpack to over 1 GB and 200 times its own size is
  refused, as is one with a record or a text over 64 MB.
- **A bundle's file that isn't what its name says is never stored**, so refusing it
  can't remove a file the project already has.
- **Cleaning up old history keeps newer entries that carry an old date**, which
  could make every device copy the project again.
- **A closed step terminal ends its shell** and everything that shell started.
- **Bring in files takes folders whose levels are records inside records, and
  several sorts of file at once.** A rule's field may be `recording.start`: the
  record above is found by the values read for it, inside the one above it, or
  made (`services/file_import_levels`, on the lookup Save and the spreadsheet
  import share). `also` holds an import's other sorts of file, each with its
  kind, field, rules and `pattern`; `given` holds what the paths don't say, for
  all of a kind's new records or one, or the record a folder is. A record there
  with its file field empty is filled (`filled` in a run's counts). A check
  lists the records above (`levels`). `civex import-files new --set`. Values are
  set in bulk with the bulk edit's own rows (`FieldChanges`).
- **Bringing in files asks what each folder is, one menu a name.** A folder is a
  record, a detail of those inside it (a reference too), where files go, just a
  folder, or skipped, and folders are asked about by what they are in, not how
  deep they are. Names can be matched by pattern (`wav*`, `{1}_{2}`, a regular
  expression), a new field or kind made on the way, and the records and files
  still to place are counted as you choose. An import holds it as `tree`, with
  `names` (what files' names give) and `links` (the record a name stands for);
  its rules are made from it (`domain/folder_tree`). Imports saved before run
  as they did. `POST /file-imports/look` says what a tree makes of a scanned
  folder and replaces `propose`, `teach` and `preview`: the page no longer
  guesses from how names look.
- **An import's rules take files however deep they are**: `*.csv` in folders
  called `*wav clips` (a `tree` row with `file`, `how: pattern` and `inside`),
  before the folders are asked about. Folders are ticked and set together or
  made into a rule, and a person's own pattern reads a file's name (`shape` and
  `part` of a rule in `names`). `POST /file-imports/view` shows the folder with
  where each file goes.
- **An import joins names written in more than one way when told to** (`same`):
  those that differ only in capitals, spaces, - or _ are listed, never joined
  by themselves. Dates may have the month as a word (17Jul2022), a time zone is
  asked for when the collection has none, what systems leave behind (Thumbs.db,
  desktop.ini) is passed over, and an import being set up is still there after
  the page was closed.
- **The check of an import is the collection as it would be**: the import run on
  a copy of the project's database (`services/import_preview`), served as the
  app itself at `/previews/{id}` (`server/previews`). What is changed or deleted
  there is what the import does (`edits`, `skip`), and is not saved with it.
  Records named by their files' names are listed in a check like any other.
- **Import files is in the sidebar**, and on Home, in a collection's New menu
  (straight into that collection), on an empty one and in Ctrl+K, wherever
  folders can be read. Saved imports show how their last run went.
- **Records above imported files are told apart by their kind's unique keys**, so
  a detail that differs no longer makes a second one. One already there gains
  the values it lacks and keeps the ones it has; a check says where the folders
  disagree with it, how many files are for a record another file fills, and
  what each new record still needs.
- **Choosing a folder no longer waits for a drive that is asleep**: free space is
  asked of every place at once, each with the usual time limit.
- **A run keeps the outputs its workflow says `keep: true` of**, for people to
  download from its page: `GET /runs/{id}` lists them (`kept`) and `GET
  /runs/{id}/kept/{port}` gives one (its file, or a zip of several; a folder
  per record for a run about many). They are stored with the project's files
  as each step ends, whatever becomes of the run after, and go when the run is
  deleted. A host serves them with no code of its own; they need what a run's
  changes need to be seen. `save_capabilities` asks a host for `add_files` for a
  workflow that keeps any. Migration `a9d4c1f7e3b2`.
- `civex doctor` and the Health page find changes the history lacks on a
  project others sync with (made by a script straight in the database, say),
  and repair adds them, so every computer gets them.
- A computer takes in a large permanent delete many records at a time.
- A release that holds workflow code is held back until its maker confirms
  they have looked at the files (`POST /api/releases/{name}/code-review`
  with the list's `hash`, and in `include` any flagged file that holds no
  secret; the release's `code` lists the files, flagged ones first with the
  line, and `GET /api/releases/{name}/code/{path}` gives one's text). It
  can't be published or deposited before then: `CodeReviewNeeded`, a
  `ConflictError` (409), the new base of every 409 error. A release made
  before that holds workflows asks for the same look.
- Every way a release leaves (bundle download, saved copy, Civex copy,
  deposit) goes through one filter: descriptions off and secret-looking
  workflow files are left out everywhere, and `release.json` names what was
  (`left_out`). A release zip is the same bytes each time it is made.
- The secret check finds more and flags less code: a value given to a
  secret's name (PGPASSWORD, DB_PW, api_key, MAPBOX_KEY; not keyword,
  bypass, primary_key), never a call, an index or a reference; a hash on
  its own is no key. Files over 1 MiB or not text are not read.
- `Project.views_budget`: how many bytes of release views a host keeps
  cached.
- Yanking a release asks for its name to be typed (`POST
  /api/releases/{name}/yank?confirm=<name>`, 422 without it): it can't be
  undone. A published release's code choices can't change (409); one made
  before code was listed is looked at once.
- Cached release views are kept under a byte budget a host may set
  (least recently used go first), and a host can remove a project's cached
  views (`ReleaseService.purge_views`) before deleting it.

- **A release's folder or zip is a valid BagIt bag (RFC 8493).** `bagit.txt`,
  `bag-info.txt` (the release's own date, so the same release makes the same
  bag; Payload-Oxum; its DOI or the project's id; the citation's publisher;
  the first author as contact; its description), `manifest-sha256.txt` over
  everything under `data/` and `tagmanifest-sha256.txt`. The files are under
  `data/files/`, with `release.json`, `CITATION.cff`, `datacite.json` and the
  records (`bundle.civex.zip`) beside them in `data/`. Removing the export
  removes the bag's files too.
- **A release says which formats it comes in.** A release offers views (the
  Civex copy, BagIt, Data Package, DataCite; all of them by default, and for
  every release made before): `views` on `POST /releases`, `PATCH
  /releases/{name}` and the release (with `view_options` and
  `view_problems`), and **Formats** on the release's page. Every folder, zip
  and deposit of it gives exactly that set, made from the frozen release the
  same way every time, kept only as one cached copy per release (under the
  host's scratch folder, made again when its citation, DOI or views change).
  `release.json` names each view with its version and hash. The Civex copy is
  the allowlisted copy a deposit sends (`bundle.civex.zip`, also in a
  deposit, which no longer calls it `civex-release.zip`); a folder export no
  longer takes `with_copy`. A deposit is the release in the same formats,
  each file once: unzip its zips where the rest were downloaded and it is
  the release's folder (with BagIt, a valid bag, whose small documentation
  files also go as they are so the repository previews them). Its README lists the
  formats as the release's page does. `descriptions` (default on, also on
  `POST`/`PATCH /releases`) is one switch for whether kinds' and fields'
  descriptions and terms go with every format, the Civex copy and a deposit
  (its data dictionary and DataCite technical information). The Civex copy
  carries the release's workflows and their scripts (image and secret
  names included, never a secret's value), leaving out any file that looks
  like it holds a secret (`view_problems` names it). A reference
  to a record outside the release gets no foreign key in the Data Package
  (`civex:outsideRelease`). A bag's tag manifest lists the export's marker
  and `MISSING.txt`. Two exports at once never remove a cached copy the
  other is reading.
- **A Frictionless Data Package (v2) in every release folder and zip.**
  `data/datapackage.json` with a table per kind (`data/tables/<kind>.csv`:
  id, parent and fields) and its Table Schema (types,
  choices, limits, required, foreign keys for parents and references, unique
  keys, `civex:` properties for units, precision and the rest), each file with
  its sha256, size and media type, and the citation's title, version,
  licence, contributors and keywords, and the fields' descriptions.
  Frictionless is a supported standard of the crosswalk: an adapter
  that round-trips a design, every registry cell checked against the spec.

- **A project's citation, typed, and frozen into each release; DataCite
  metadata.** A host keeps one citation per project (never synced; `GET`/
  `PATCH /citation`, the app's Citation page under Releases): authors and
  contributors with given and family names kept apart, a checked ORCID,
  affiliations with ROR ids, contributor roles from DataCite's list, an SPDX
  licence id (its form is checked) or a licence's name, keywords, language,
  funding, related works and a publisher. A release copies it when made and
  keeps that copy; `release.json`, `CITATION.cff`, BibTeX and the citation
  text come from it. A release whose citation names a publisher also holds
  `datacite.json` (DataCite Metadata Schema 4.6), the data dictionary as its
  technical description. A Zenodo deposit sends all of it: names, ORCID,
  affiliations, contributors, funding, related works, language, the
  publisher (Zenodo when none) and the data dictionary. Releases lose
  `authors`, `licence` and `keywords` (now in `citation`). The upgrade
  splits old author names once ("Family, Given" or "Given Family"; one word
  is an organisation; an organisation's name of several words can't be told
  from a person's, so check it and correct it on the release's Citation
  page), reads an old licence as deposits read it ("CC BY 4.0", "CC0", a
  creativecommons.org address become their SPDX ids), and starts the
  project's citation from the newest published release that was not yanked.
  `POST /releases` no longer takes them. A licence civex knows by id brings
  its own name and address; any other is given by name. A deposit is refused,
  saying what to fix, when a grant has only a number or only a title, and an
  update keeps what was set at Zenodo that civex sends nothing for.

- **Bundles name things by id, and a copy remembers its origin.**
  `bundle.json` holds the project's id (`project_id`) and the id of every
  schema, field and collection; `release.json` holds the project's id too. A
  record's global name is `urn:uuid:<id>`, or `<base>/records/<id>` under the
  address a host gives (`civex.domain.iris.record_iri`). A project made as a
  copy of a bundle or release (`civex clone --release`, or
  `POST /bundle/import?copy=true` for a host) keeps its own id and records
  `derived_from: {project_id, release}`.

- **Units have UCUM codes, and a field's unit is locked once it holds a
  value.** Every unit civex knows has its code in UCUM (`Cel`, `[ft_i]`,
  `[kn_i]`, ...); a unit civex doesn't know may carry one
  (`restrictions.unit_code`, `--unit-code`, checked for its form). Changing
  a field's unit (its symbol, or changing or removing its code) is refused
  while any record holds a value in it (a deleted record too, since it can be
  restored), since nothing stored is converted: add a new field instead.
  Giving a unit to a field that had none, or a plain label the code it
  lacked, is allowed. A design change that would do it is harmful and can't
  be applied, and an authority refuses a device's push that would do it
  against the values it holds. A pushed record change carries the unit each
  of its values was entered in (`SyncEntry.units`), and an authority refuses
  it where the field has another unit there (a value entered with no unit
  included, once the field has one); the device keeps it as refused work, and
  an edit that leaves such a value as it was is refused too until it is
  entered again. Reading a bundle into a project whose field of the same name
  has another unit is refused, naming the field and both units. Descriptions are checked
  for length (1000 characters), and an authority checks a pushed field's
  description, term and UCUM code as an edit does.

- **Fields have a description, and fields and schemas a vocabulary term.**
  A field's `description` is free text about what it holds; `term` (on a
  field or a schema) names the concept it stands for in a shared vocabulary,
  as an absolute IRI. Both go through the API, `civex schema add-field` /
  `update-field` / `create` / `update` (`--description`, `--term`), designs,
  bundles and a release's `structure.json`. Sync protocol 9 carries them;
  no older protocol is served, so a host and its devices update together.

- **Compare a project's design with another version of it, and catch up.**
  `ctx.design_svc` (and `GET /design`, `POST /design/changes`,
  `POST /design/apply`, for someone who can see every collection) gives a
  project's design as a document with ids, lists what turns one version into
  another (matched by id, so a rename is a rename), each change **safe** or
  **harmful** with the number of records it could affect, and makes the
  changes chosen. Nothing held is deleted: a removed field is hidden, a type
  change hides the old field, and a schema or collection is removed only when
  empty. A host uses it to keep a copy of a project in step with the
  original's design (see the hosting guide).

- **A project's design travels on its own.** A bundle without the records
  (`civex bundle export --no-data`, `GET /bundle?data=false`) now carries the
  collections too (empty), so it holds a project's whole design: schemas and
  fields with their display templates and charts, collections and workflows.
  Bundles also carry the text files of each workflow's own folder
  (`steps/<workflow>/...`, the scripts its steps run). On a host that keeps
  workflows in the project's library (`WORKFLOW_LIBRARY`), a bundle reads and
  writes them there, through the workflow service: each is checked like any
  save, and one that fails the check, or whose name a workflow there already
  has, is skipped and named. Reading one in can bring every workflow in
  switched off (`civex bundle import --workflows-off`,
  `BundleService.import_bundle(..., workflows_off=True)`), so a copy of
  another project's design starts no runs until a person switches its
  workflows on. The import result adds `workflow_files`.

- Tracked drives (desktop): bring a folder in with **Track them where they
  are** (`civex import-files run --track`) and Civex fingerprints its files and
  uses them on their drive, without copying them. Civex only ever reads a
  tracked drive; it never changes, moves or deletes its files (one hidden
  marker file aside). Each drive is one entry in Settings → Storage with its
  folders, the files found changed or missing, **Check now**, **Stop
  tracking**, and picking the drive by hand when its marker is gone (`civex
  store tracked ...`, `/api/tracked-drives`). Changed files are flagged, never
  replaced; uploads to a host stream from the drive.

- **Bring in files from a folder.** A folder on this computer (an external drive of many terabytes, say) comes in as records of a kind in a collection, one per file, with fields read from the folder and file names, and the import is saved to run again on another folder laid out the same way. It is not a workflow and has no engine of its own: `FileImportService` (`ctx.file_import_svc`) walks the folder with the one walker (`services/folder_scan`: names, sizes and times only, one directory in memory at a time, a fixed order so a run can carry on after a path; never the project's own folders), proposes fields from what varies between sample paths (`domain/path_fields.propose`), reads them with the one path-reading engine (`filename_extract`, which the `from_filename` rule and the `value_from_filename` step now share in full), copies each file into the store (hashing as it copies), and saves records through the record service. Before anything is copied, a check says how many files fit, the bytes, the room on the drives connected now and with offline ones, what sync would send to a host, and about how long; a run first counts what it will copy, in the background, and copies more than 1 GB only once that size has been confirmed (the check's, or when it stops to ask). A batch done again after a crash never makes a record twice: rows of records made are written before the commit and settled against the database when the run or a decision next starts; deciding stops when asked, like a run. Files already in the collection are sorted into one of four cases (`domain/file_import.classify`), each with a choice saved with the import: same content and values (skipped by default), same content and other values, and same values and other content (a changed file; both left for the person by default, never overwritten), else new. A run commits a batch at a time, stops at the next chunk when asked (or when the folder goes away, an unplugged drive say), notes what can't be read and goes on, is worked on by one process at a time, and carries on where it stopped (`_civex/imports/runs/<id>/`, a row per file); files left for the person are decided later a case at a time. Saved imports are kept in `_civex/imports/<key>.json`. `civex import-files scan|new|list|show|check|run|resume|runs|left|decide|delete`; `/file-imports` routes, only where the host reads local folders (`features.SERVER_PATH_IMPORT`); the app's **Bring in files** page and its runs in the status bar. "Track them where they are" is shown and refused until it is built.
- **`GET /files/room` says the room on the drives** a collection's new files may use (`collection`): `connected_bytes` on drives connected now, `offline_bytes` what offline drives' allocations leave, and `offline` / `offline_unknown`. `VolumeStore.room_summary(collection_id)` and `FileService.room()` answer it, from `room_on`.
- **`ObjectStore.put_path(..., stop=)`** is asked between chunks; yes ends the copy, keeping nothing (`CopyStopped`). `FileService.store` passes it on.
- `FileInfoService.records_using(shas)`.

- **Volumes can be renamed.** A volume's name is now its permanent key, and what it is called is a separate label (`label` under `[store.volumes.<name>]` in config.toml; absent, the name is shown). `civex store rename <volume> <new name>` (the volume by its key or current name), `StoreService.rename_volume`, `PATCH /store/volumes/{name}` with `label`, and **Rename…** on a drive's page in the app change only the label, so nothing that refers to the volume (the inventory, file references, placements, exports, moves) is rewritten. A label is unique among volumes ignoring case and is never another volume's key; naming a volume after its own key clears the label. `GET /store/volumes` adds `label` beside `name`, and the CLI, the app and messages about a volume show the label. A config.toml without labels reads and writes as before. Every command and request that takes a volume (store, place, gc, move, files `--on`/`--to`, export `--to`, the store, file-access, transfer, release-gather and export-definition API inputs) accepts its key or its label in any case, through one resolver (`StoreConfig.resolve_volume`, `ObjectStore.resolve_volume`); what is saved is always the key. URLs stay keyed. `ObjectStore` gains `resolve_volume(ref)` and `volume_label(name)`. A volume can't be called a kind of place (`server`, `missing`, `here`, `unreachable`, `arriving`, `kept`, `project`), nor the key of a removed volume: config.toml keeps those keys (`removed_volumes`) so something saved that still names one is never read as another volume. A config.toml whose labels clash loads with a warning, a key always meaning its own volume.

### Changed

- **The AI key in your environment (`ANTHROPIC_API_KEY`) goes to Anthropic
  only.** A project whose settings name another provider needs a key of its own,
  and a new key is saved only together with the address it is for.
- **A workflow from a bundle or the library always arrives switched off, and
  never in place of one you have.** The app's import and `civex bundle import`
  used to keep each on or off as it was and replaced a file of the same name;
  now one whose name is taken (its file's or its `name:`) is left out and the
  import says so, as is one this civex can't read. Turn one on with its switch or `civex workflow enable`.
  `--workflows-off` is still accepted. What a workflow's text says is read again
  after it is switched, however it is written.
- **Crash reports are turned on only by your own environment**
  (`CIVEX_SENTRY_DSN`). A `dsn` under `[telemetry]` in a project's settings is
  no longer used, and the log says so; if you had set it there, set the variable
  instead. A report now holds the error, its trace and the request's method and
  path, and leaves out variables, request bodies, queries, log values, database
  values and the computer's name.
- **Sync protocol 10: an authority and its devices update together.** A device
  reads what changed from `GET /changes`; `GET /snapshot` is gone, and protocol
  9 is no longer served. A device or server one release behind is answered 426
  with both ranges and says which side to update, where before it agreed at
  the handshake and then met a 404.
- **A SQLite project is copied before it is upgraded.** The copy goes in
  `backups/` beside the database (`before-upgrade-<time>-<revision>.db`, the two
  newest kept) and is put back by itself if the upgrade is interrupted or
  fails, so the project still opens. An upgrade needs free space for the copy
  and is not started without it.
- **The same Civex in less code.** Repeated code is written once and code nothing
  reached is gone: storage classes are no longer described twice, responses copy
  what they answer with, and the app has one hook for an action that changes
  something (`useAction`). The API keeps its routes and answers. History reads
  better ("every record of it", "restored"), and a download, bundle import or
  file run that fails gives the server's reason.
- A Save step with no `collection` matches a table's `id` column only in the
  collection the run was made from, not in every collection its records are in.
  Rows naming others are left out and said. Saving `fields` with no table still
  changes all of the run's records.
- The guides, their examples and what the AI is told about workflows are
  written for format 2, with a table of what each part of format 1 became. A
  test checks that every whole workflow in them is valid.
- **The workflow builder writes format 2.** A step names what it gets and
  gives, and picks from what the steps above it give; the Save step asks only
  what its rows or files need; the script tab says where each file is. The
  YAML editor completes the same names. The builder checks this in the page,
  from `GET /steps`.
- **A device that was away for long catches up on what changed**, instead of
  copying the whole project, when the server no longer keeps the details of
  the changes it missed. (`GET /api/sync/v1/changes` replaces
  `/api/sync/v1/snapshot/{kind}`; for a host that lists the sync routes.)
- A workflow step is run one way, as a task: one plain document of its command,
  its environment, its input files by hash, what it gives and its limits
  (`workflows/contract.py`). `Project.step_runner` is now `run_tasks(docs, desk)`
  in place of `run` and `run_job`; `civex.workflows.host` gives `stage`,
  `Desk`, `TaskResult` and `golden_task()`, a task for a host's runner to test
  itself with, and no longer `find_wanted` and `env_name`.
- A step finds what it gets in `in/` and leaves what it gives in `out/`: a table
  is a CSV with its column types beside it, files are a folder, a value is a
  text file. `CIVEX_RUN_ID`, `CIVEX_CHUNK` and `CIVEX_SOCKET` are the only
  variables civex sets; `CIVEX_IN`, `CIVEX_OUT`, `CIVEX_RECORDS`, one variable
  per input and the rest are gone. Lines of `out/warnings.txt` are the step's
  warnings. Records are looked up live only by a step that says
  `lookups: true`, and never changed by one.
- A step's `civex` command only reads: `records find`, `records get` and `file
  get`. Gone are `records list|set|create|delete`, `file put`, `schemas`,
  `collections`, `log`, `warn` and `fail`, with `changes.json` and `set.json`:
  a step writes what it gives in `out/`, and `civex/save` saves it. To warn,
  write a line in `out/warnings.txt`; to fail, exit with anything but 0.
- civex's own steps are `civex/records` (records of the project as a table,
  with their files), `civex/table`, `civex/value_from_filename` and
  `civex/save`. They get and give ports like any step, and `GET /api/steps`
  gives each one's `step.yaml`. Files, Save as records and Set fields are gone:
  Records reads, Save saves.
- `civex/save` is the only step that changes records. All of a run's Saves are
  saved together when the last step has finished, or none of them, and none
  when the run is stopped. A step never sees what its own run will save.
  `permissions.data` is gone with the changes it allowed. A table's `id`
  column names records of the collection saved in, only where `match_on` is
  left out. `save_capabilities` asks a host for `delete_files` too when files
  are saved: a file may take another's place.
- A step is skipped when any port it gets comes from a skipped step.
- A cell of a table may hold 10,000,000 characters.
- `split: {rows: N}` or `split: row` runs a step once per part of its table and
  puts what the parts gave back together. A shared step's `config` reaches it
  as `in/config.json`.
- A run keeps, for each step, the hash of the task it ran, how long each part
  of it took, and every read it made of the project with the hash of the answer,
  one that was refused included.
  `step_flow` gives it to a host as `provenance`, masked as the rest is.
- Steps no longer keep artifacts: a file a run should keep is one its step
  gives. The artifact pages and routes are gone, with `POST
  /api/workflows/sources` and `/input-columns`.
- **Runs and library workflows of the old format are removed when the database
  is upgraded.** They can't be shown or run any more. What they changed stays in
  the history, and a workflow file in a project's folder is never touched.
- **The Python API says collection.** `ctx.dataset_svc` is `ctx.collection_svc` (`civex.services.collection_service.CollectionService`), `RecordQuery(dataset=...)` is `RecordQuery(collection=...)`, and `RecordService.add`, `find`, `count`, `iter_find`, `delete_all` and `list_deleted` take `collection_name`; there is no old name. A release's scope keeps its query by the new name too (`{"query": {"collection": ...}}`, in `release.json` as well), and a migration renames the key in the releases and captures already kept; a scope whose query holds a key civex doesn't know (such as `dataset`) is refused rather than read as wider than it was. The database, the sync wire and the HTTP API keep their own names.
- **A stored file carries its media type.** A file value (`FileRef`, and so a record's file values, bundles and the `/files` answers) has `media_type`, such as `image/png`, judged from the name's extension when the file is stored, from Python's own table so every computer agrees (`application/octet-stream` when the name says nothing). A value stored before has none and is judged from its name when asked (`civex.domain.file_refs.media_type`). It is left out of a release's record hash: it adds nothing the name doesn't, and a release made before hashes the same.
- **A location in a table is never a `lat, lon` pair.** Text and spreadsheet exports (`csv`, `tsv`, `xlsx`, and the collection CSV) wrote a point as `lat, lon`, the opposite of GeoJSON and of most tools' longitude-first default. A location's column now holds compact GeoJSON (longitude first) and is followed by `<field>_lat` and `<field>_lon` columns, as a Python table already has them (blank for a line or an area); `json` and `jsonl` keep the GeoJSON alone. Reading the table back in still reads the location column.
- **One choice type.** The legacy `enum` field type is gone: a choice is a Text field with allowed values (`string` with `choices`), which is what `enum` already was. A migration turns every `enum` field into `string`, keeping its choices, and rewrites the field's history and kept sync conflicts to match, so the feed never carries a type civex no longer knows. `civex schema add-field ... enum` is refused; a choice still reads into pandas as `category`.
- **A file transfer stops at its next part when it is no longer wanted.** One check (`civex.services.transfer_gate.TransferGate`) is asked at every part boundary by every path that moves a file's bytes: sync uploads (each part, direct batches, packs), sync downloads (each chunk and range), `copy_objects` (each file) and volume moves (each chunk). It reads the state as it is now, so a field set to keep its files on devices, or a collection set to fetch its files only when opened, stops its transfers mid-file even when the setting arrived by sync; a pause or a shutdown goes through the same check. The other transfers carry on, what arrived is kept for a later try, and nothing stored is removed. A stopped upload is settled as staying on the device, a stopped download is not noted as lacking or damaged.
- **File transfers can be cancelled.** `SyncService.cancel_files(shas, direction=None)`, `stop_all_files()` (everything queued now; later files move as usual), `send_again(shas)` and `fetch_again(shas)` (None: every cancel), which return a `HoldChange` naming hashes that matched nothing; `civex sync cancel <hash>... | --all [--direction up|down]`, `civex sync send [hash...] [--cancelled]`, `civex sync fetch [hash...] [--cancelled]`; `POST /remote/files/cancel`, `POST /remote/files/stop`, `POST /remote/files/fetch`, and `POST /remote/files/send` taking an optional `sha256` list or `cancelled: true`, each answering with the `unknown` hashes. A cancelled upload stops at its next part and the file stays here; a cancelled download stops and the file stays on the server; each until that file is sent or fetched again (its own Send now or Fetch, opening it, or sending or fetching the cancelled files as a whole); a plain Send now leaves cancels be. The holds are this computer's (`_civex/cancelled_transfers.json`, never synced; changed under a lock across threads and processes, and dropped once the file moved anyway) and the transfer check is the one place that honours them. `GET /remote` adds `files_cancelled_up` and `files_cancelled_down` (not counted in `files_to_send`), and a file's `location` says `cancelled`. In the app: Cancel upload / Cancel download on a file, Stop all in the status bar, and the cancelled files with Send now / Fetch.
- **`copy_objects(..., gate=)`**: a host may pass a gate (`civex.context.TransferGate`), asked before each file; `CopyResult.stopped` lists the files it stopped.
- **`civex.testing.device(..., download_files=)` saves the setting** in the project's settings (it only set it in memory): a file pass reads the settings as stored.

### Fixed

- **The app's terminal connects again on a clean install.** Civex now brings the
  library it needs to speak WebSocket, and the route's feature check works for
  one.
- **On Windows a program civex runs by name (Docker, uv, ssh, bash, PostgreSQL's
  tools) is never one in the current folder**, only the system's or one on PATH
  (`processes.program`).
- **A Desktop shortcut goes to the project's folder whatever characters its name
  has**, and a name a shortcut can't hold (a line break) is refused with the
  reason. Shortcuts made before keep their old text: make them again in Settings.
- **What a workflow's permissions hold on your own computer is said as it is.**
  In an image with Docker its programs see only their work folder and have no
  internet unless allowed any site. Without Docker, or with no image, they run
  as you and nothing limits them; the guide says so, and so does the run when a
  workflow's image wasn't used.
- **A Python that civex starts imports installed packages only**, never a file
  of the same name in the current folder (`processes.python_command`, `-P`):
  the terminal, a window of its own, an update, a restart, the upkeep of
  indexes and the Desktop shortcut. A shortcut made before keeps its old
  command; make it again in Settings.
- **Nothing saved while a project is moved to another database is left behind.**
  The move held nobody back and compared the copy with counts taken before it
  began, so work saved meanwhile stayed in the old database while the move said
  it was verified. Now the project can't be written to until it has been
  switched: the server that moves it refuses at once, in words (503 with
  `Retry-After`), and the database's own lock holds back every other process. A
  save that began before the switch and ends after it is refused, not put in
  the old database. The original is asked again just before the switch whether
  anything was written, and the move fails if so. A move that fails or is
  cancelled leaves the destination empty, and settings changed during a move are
  kept (`db/move_gate`, `db/move`).
- **History goes on in order after a database move.** New entries were numbered
  from the start again, before older ones. A move now carries the numbering on,
  and leaves entries from before there were numbers without one. A project moved
  earlier is put right from its next opening on (migration `b8e5a1c4d7f2`, which
  adds an index to SQLite's history); entries already numbered too low keep their
  numbers.
- **No database connection is held while an answer is sent.** Every route gives
  its connection back before the first byte goes, downloads included; a release's
  bundle gives it back between files. Slow readers no longer use up the
  connections others need. A file or bundle sent to be stored is read only
  once whoever sent it has been let in (`server/uploads.py`).
- **A pattern may take a quarter of a second on a name, then it is refused.**
  Patterns people write for file names (a field filled from its file's name,
  bringing in files, a workflow's Save step) are matched with a time limit, and
  other work goes on meanwhile. The message says which pattern and what usually
  makes one slow. New dependency: `regex` (`domain/patterns.py`).
- **A file is asked for only by its SHA-256.** Anything that is not 64 lowercase
  hexadecimal characters is refused wherever a file is named by its hash: the
  store (drives and buckets), records' file fields, the spreadsheet import, the
  sync API and a transfer's notes (`domain/file_refs.checked_sha256`).
- **A big download that loses one range keeps the others.** A file comes down
  in ranges, several at once; when one failed, every range that finished after
  it was thrown away, so the next try could ask for the whole file again. A
  range that arrived whole is now kept.
- **A route that writes commits before it answers.** Creating a collection,
  applying a design, running an import, attaching a file and some 190 other
  routes answered first and committed after, so a commit that then failed (a
  busy database, a full disk) had already said "created" and the write was
  lost without a word. They now answer with the error.
- **Saving settings kept only some of the settings file**: `[logging]`,
  `[telemetry]` and the workflows' file limits were lost.
- A server's sync answers left out that its protocol is being retired
  (`protocol_retiring`), that a delete had already been made (`already_done`)
  and which change its latest is (`mark`).
- `civex workflow run` finds a workflow given as `name.yaml` or `name.yml`.
- **A first upload lost its records' units, so the server refused them.** A
  project connected to an empty server sent its records without saying which
  unit each value was entered in, and every record with a value in a field
  that has a unit was refused ("entered in no unit"). Records refused this
  way go in with Retry.
- **A download counts its bytes as they arrive, and shows its real speed.**
  They were counted when a file had all come and was copied to its drive, so
  one big file looked stuck and the speed was the drive's. Every transfer now
  counts and times its bytes in one place (`civex.domain.rates.Meter`), and a
  speed goes when nothing moves. `fetch_missing` is given that meter in place
  of a callable told of bytes.
- `civex/value_from_filename` refuses a run about several records. It read one
  file's name, and saving that value put it in every one of them.
- Working out every file reference again (`civex store gc --rebuild-refs`)
  forgot the files of workflow folders kept in the library, so the next
  clean-up could delete them.
- The page of a run made on this computer says what it saved.
- **A change from the server that couldn't go in was passed over.** It is now
  kept on the device, shown as waiting with its reason, and tried again each
  time anything syncs, so it goes in once its cause clears.
- **A refused change to a kind of record or a field stayed in force on the
  device that made it.** The device now takes the server's version and keeps
  the refused one for review; Retry sends it again, and it is in force only
  once accepted.
- **A permanent delete could destroy an edit or a restore made elsewhere that
  its device hadn't seen.** The server now refuses such a delete: the thing
  stays, and the device that asked gets it back with an item that says so.
- **A device could miss changes when history was thinned while it synced, or
  after the server was restored from a backup.** Every page now says whether
  the device can go on from where it is; if not, it copies the project again
  and sends back what the restored server lacks. An upgrade adds
  `sync_meta.log_mark` (migration `d2a7f5c9e3b1`).
- **A record moved out of a collection could be lost with it.** A device with
  an unsent edit to the record put it in the trash when the collection was
  deleted, and one that had deleted the collection for good never got the
  record back.
- **An edit made while the project was being copied again was replaced on that
  device by the value from before it.**
- A refused permanent delete no longer offers Retry, which could only fail; a
  refused change let go of while it was being sent again is not sent; and
  retrying a change to something that no longer exists says so.
- Deleting many records for good is fast again in a project with a long
  history.
- **An edit made while a sync was running could go back to the old value on that
  device**, though the server took it.
- **A refused value could be missing from its review item** when the record's
  move was refused with it, or the record was gone from the device before its
  last edit was sent.
- **A field could be left as `name_2` on one device** when its name had been
  another field's for a while.
- **After a server was restored from a backup, its older values replaced newer
  ones on every device.** What was changed since the backup is now sent to it
  again, and a clash with what was done there since is reported.
- A record deleted for good on the server could stay on a device that had a
  refused edit to it, and a deleted record's date could differ on one device.
- After a collection or a kind was deleted and restored, one device could be
  left with a record in its trash that everyone else had, or the reverse.
- A record moved on one device could end up beside another with the same value
  for a uniqueness rule.
- A record moved through a collection that was then deleted for good could wait
  for that collection for ever on one device.
- A device that sent a new record again months later, having never heard the
  answer, could bring back one that had since been deleted for good.
- **Permanently deleting a collection or a kind could take an edit made
  elsewhere that its device had received but not shown yet.** The server now
  refuses it.
- Something deleted while the project was being copied again could stay in that
  device's trash for ever.
- **A clash was never reported when the connection dropped before the server's
  answer arrived.** The value that lost was gone without a word. The change is
  now sent again until its answer is in.
- **Restoring a collection could bring back records whose kind was still
  deleted, and the other way round.** They now come back when both are
  restored.
- One action stays one action in the history of every other device.
- **Two devices giving the same name to different fields, kinds of record,
  collections or views could stop one of them syncing.** The second was refused
  with a database error, and a device that then copied the project again failed
  at every sync. Now the one the server doesn't have yet takes the next free
  name (`mass_2`), formulas and templates that read it follow, and both are
  kept. If the server refuses one first, it waits for review in plain words.
  Anything else the database won't take in a copy becomes an item to review
  instead of an error.
- **A device could keep a record that was permanently deleted elsewhere.** One
  that purged a collection was not told of a record another device had moved
  into it; one that copied the project again kept whatever had an open review
  item, and applied changes that had waited since before the copy. Now each such
  record leaves a tombstone, and a copy keeps only this device's own unsent or
  refused work.
- **A device limited to some collections kept a record moved out of its sight if
  the record was permanently deleted before the device synced again.** A
  forgotten move now makes such a device copy what it may read again.
- **A record the server refused could stop a device syncing for good.** Kept on
  the device for its person to settle, it stayed where the device had put it
  when the server moved, put back or purged the record above it, and the
  database refused every sync from then on. A record now always follows the one
  above it (`RecordRepository.follow_parents`), and stays, under nothing, when
  that one is permanently deleted elsewhere.
- A push that purged a record and then deleted several no longer fails, and
  every retry of it with it.
- **A download stopped mid-stream (a pause, a shutdown) was taken for a damaged file**: it was noted as damaged, asked for again only after an hour, and reported to the authority as suspect. It is now left for the next pass, like any stopped transfer.

- **Free text with a character beyond the Basic Multilingual Plane (an emoji, say) in config.toml made the file unreadable**: it was written as a JSON surrogate pair, which TOML refuses. It is now written as UTF-8.
- **An edit made on the authority could undo a change pushed at the same moment.** An edit (the web app's, a bulk edit, clearing references to a deleted record) read the record without holding it and saved its whole data, so a push that landed between the read and the save was overwritten there while every device kept it, and nothing said so. Every edit now reads the record held for its transaction (`RecordRepository.lock_for_edit`, in a push's own lock order), and the record repository refuses to save a record's data otherwise: a push lands before the read, and the edit goes onto it, or waits for the save. An edit that names its `base` and finds the field changed meanwhile is still refused with the value now there.
- **Permanently deleting a collection took the history of records that had moved out of it.** It forgot every entry that mentioned the collection, including the creation of a record since moved to a live collection, and a device that was away then never got that record. Now only the history of the records in the collection (or kind) at the time goes, by id (`AuditRepository.forget_records_in`, replacing `forget_records_matching`). A record that had been moved into it gets a tombstone of its own, so it goes from every device, wherever that device has it. On a project that never synced nothing of the purged records stays in history.

## v2.6.3 — releases taken when asked for; deposit errors name their HTTP status (2026-12-18)

Sync protocol unchanged (8): v2.6.2 and v2.6.3 sync with each other.

### Added

- **A release taken when it is asked for, made later.** `ReleaseService.capture(scope)` (and `POST /releases/captures`, the scope's JSON) takes what a release of that scope would hold, as it is now: the records, copied as stored in the database (none goes through memory, however many), with the kinds, collections, field names and structure of that moment, all read on one snapshot of the database. `create(name, title, capture=id)` (and `POST /releases` with `capture`) then makes the release from that capture alone, whatever was added, changed, deleted or renamed meanwhile; its date (`created_at`) is when the capture was taken (`published_at` stays when it became citable), and two captures of the same data give the same content hash. A host that makes releases in the background takes one when a release is asked for, so the release is frozen at that moment rather than when the work runs. A capture is used up by the release made from it (one that fails to make stays for another try); `discard_capture(id)` (`DELETE /releases/captures/{id}`) gives one up, `discard_captures(before)` every one older. While a capture is open, clean-up keeps every file its records cited. Taking one needs `release` and the right to read every collection, as does making the release from it; a capture takes no code (`include_workflows`), and a scope cannot be given beside one. A capture found incomplete when the release is made is refused (take it again). Taking one costs time in step with the records it covers (about 10 seconds a million records of half a kilobyte on a test machine) and their size again in database space until the release is made (and about as much again in the write-ahead log, which replicas and archives receive). A record needed above those chosen that sits in a deleted collection or kind is refused when the capture is taken. `ReleaseCaptureDTO` and `civex.server.models.ReleaseCaptureResponse` describe one.
- **`build_context(..., snapshot=True)`**: a context whose every transaction reads one snapshot of the database (REPEATABLE READ on PostgreSQL, set per transaction, so it suits a connection pooler), never a read replica.

### Changed

- **`captures` is no longer a valid release name**: `/releases/captures` is the captures' route.
- Migration `b7c4e1d9a2f6` adds `release_captures`, `release_capture_records` and `release_capture_files`; nothing existing changes.

### Fixed

- **A deposit that stopped said only "the repository is busy or not working".** Every refusal from the repository now names its HTTP status and the repository's own words (`busy or not working right now (HTTP 502: Bad gateway)`), and a connection failure names its cause, so a host or a person can tell a rate limit from an outage from a refused token.

## v2.6.2 — a workflow's files install and publish from a library; the workspace runs on Windows (2026-12-05)

Sync protocol unchanged (8): v2.6.1 and v2.6.2 sync with each other.

### Fixed

- **Installing a workflow from a library brought none of its files.** `GET` and `DELETE /sync/v1/library/{kind}/{name}` took no `/` in the name, so every file of a workflow's folder (`steps/<workflow>/...`) answered 404 and the install left it out without saying so. The routes take a path now, and an install stops with the reason when the library cannot give a file it listed.
- **Publishing a workflow with a file that is not text (a JAR beside its scripts) was refused** by a host with "Request validation failed". The library route now accepts such an item (`binary`, no `content`), the bytes having been sent by hash first.
- **A refused request names the field.** A 422 from a server now reads `Request validation failed (items.4.content: Field required)` in the client instead of only the first words.
- **A workflow run on Windows failed with "module 'os' has no attribute 'O_NOFOLLOW'".** The workspace writer no longer needs that flag (links are refused by the check before each open) and opens files in binary mode where the platform has one, so bytes are not rewritten.

## v2.6.1 — deposits at scale: estimates, several Zenodo records, faster and in bounded memory (2026-12-05)

Sync protocol unchanged (8): v2.6.0 and v2.6.1 sync with each other.

### Added

- **`Project.scratch_dir`**: where a host puts the scratch files of work too large for memory (a release's records and file plan while laid out, a deposit's zips). A host whose temporary folder is held in memory points it at real disk; None keeps the system's temporary folder.
- **An estimate of a release, fast at any size.** `ReleaseService.estimate` and `POST /releases/estimate` (the same body as `/releases/plan`, plus `sample`, default 20,000) read a sample of the records in scope, apply the release's rules to them and scale what they saw: records per collection, files and bytes kept and left out by kind of file and by file field (`kind.field`, a field left out altogether too), and the fit against a repository's limits. The sample is a slice of record ids from a random point, read along the primary key, so a project of millions of records answers in about the time of one count. `estimated` is false when every record in scope was read. The exact `plan` stays what a release is made by.
- **A release larger than one Zenodo record is deposited across several.** When the package does not fit one record (50 GB, 100 files), its files are zipped in parts of the usual size and grouped into records of at most 45 GB and 95 files: the README, the tables, the checksums and `civex-release.zip` in record 1, whole zips in the others. Each record's title says "(part i of N)", record 1 lists the others as its parts and each other is part of record 1 and continues the one before it. All records are drafted and given a DOI before any is published, and record 1, whose DOI is the release's, is published last. `DepositState.parts` and `layout` keep where each record stands, so a stopped deposit carries on record by record; a deposit started with its files grouped differently is refused rather than mixed. `DepositPlan.records` lists what each record would hold. A package that fits one record is deposited as before.
- **A deposit sends its files several times faster, and the next zip is made while one is sent.** Zip parts store the files as they are (they are mostly compressed already; deflating them cost the CPU and gained little) and are hashed as they are written, so each part is read once more, by the upload, not twice. The next part is built while one is sent when the scratch folder has room for two; with room for one they are built in turn, and with room for none the deposit stops before anything is made and says how much it needs. `deposit(on_building=...)` is told a part's progress while nothing can be sent, and `on_listing` every file of the package before sending starts. Building 1 GiB of incompressible files went from 42 MB/s to 159 MB/s on a test machine. Scratch folders left by a deposit whose process was killed are cleared after 12 hours.
- **A release's records are read in two passes** when its files are laid out, so the parsed lines and the records are never held at once.
- **Packaging a deposit takes memory that does not grow with the release.** A release's records are copied into a scratch SQLite file and read back a page at a time (`FrozenRecords`), and `FileAccessService.plan_whole` lays out the files of every record with the same rules as `plan` (paths, names that tell files apart, order, the paths a table cites) into a scratch file too, its tables' rows read from the records as they are written. Where each file is is asked a page of records at a time, the bundle's record hashes are copied in chunks, and a zip part holds at most 10,000 files (`PART_FILES`; a zip keeps an entry per file in memory while it is written). On a test machine, packaging and sending a release of 80,000 records and files grew the process by 51 MB, where it grew by 409 MB before (about 5 KB per record; a release of 2 million records would have needed about 10 GB). Exports are unchanged.
- **A published deposit takes corrected details.** `ZenodoTarget.edit` opens a published record for editing and `DepositService.update_published` gives it the release's title, description, authors, licence and keywords and publishes it again: the DOI and the files stay, and so do its access and anything set at Zenodo. A deposit split across records is updated record by record, keeping each part's title and relations.

## v2.6.0 — deposits to Zenodo, steadier transfers, smaller history, sync protocol 8 (2026-12-05)

### Upgrading

- **Desktop and server update together.** Sync protocol 8 changes how deletes travel: a server on 2.6 refuses a Desktop on 2.5 (protocol 7) with a message to update, and a 2.6 Desktop cannot sync with an older server.
- **Upgrading a project's database** adds `sync_meta.last_hlc`, drops the index `ix_audit_log_hlc`, adds `ix_records_live_dataset_schema`, and records where each delete was made. A host runs its repository migrations before the new version serves.
- **History retention is on by default.** After 365 days a change keeps who, what and when, and its values are dropped (`values_days`; 0 keeps them forever). It runs once a day.

### Added

- **A deposit can ask a Zenodo community to include it.** `ZenodoTarget.ask_community` sends Zenodo's inclusion request for a published record, by the community's short name. The community's curators decide later, so the record and its DOI never wait for them. A host offers it on its deposit form.
- **A stop always leaves a reason.** The server now writes a crash report to `_civex/logs/crash.log` if it dies in a way Python cannot log, logs any error nothing caught (in any thread), and logs "stopping: signal N" when it is asked to stop. When the last run did not stop cleanly, the log says "the last run ended unexpectedly at <time>" and the app says so once.
- **Background uploads leave room for the rest of the connection.** Files going up in the background used to fill the link, so pages, live updates and changes queued behind them (a round trip went from 75 ms to over 200 ms). Now only the file bytes are held to about 85% of what the connection carries, measured from the uploads' own speed over the last minute, with no speed test; changes, sign-ins and downloads are never held. Settings › Sync has "Limit upload speed": Automatic (the default), No limit, or a number of megabytes per second (`sync.upload_limit`). When the limit is what slows an upload the app says so, with the time left: "Your connection is sending about 1.4 MB/s; about 40 minutes left."
- **Sync keeps its connections between passes.** Each pass used to open a new connection (and ask the server what it offers) and a request that could not be repeated always opened another. Now there is one set of connections per process and server, kept for a minute, a body goes out in 64 KiB blocks, and a request that cannot be repeated reuses a connection used in the last 4 seconds.
- **Progress is true in every phase.** Copying, filling, pulling and pushing now show the bytes that went over the network and the speed, not zero. Waits are shown ("waiting 30 s before trying again (the server is busy)", "Finishing a big file on the server…"), and the sync status carries `eta`, `bytes_total` and a plain-sentence `note`.
- **One place to watch every file being added in the web app.** A panel in the corner lists each file with its own progress and the whole's share, speed and time left, with Stop, "Try again" for files that failed (it adds them through the form that started them) and Clear. The browser asks before the tab is closed while files are still going in. The panel replaces the separate progress lines under each file input.
- **A file that will not fit is refused before it is sent.** The web app asks a host how much room is left for files (`GET /api/files/room`, from the new `Project.upload_room`; a project with no limit answers null) and refuses, in the panel, the files that do not fit, instead of failing after they have all gone up.

- **Deposit a release in Zenodo.** A host can now send a published release to Zenodo (or its sandbox) with `ctx.deposit_svc`: it checks the release has authors and a licence, builds a package (a README that cites the reserved DOI, one table per kind of record, a data dictionary, the files zipped in record folders and split to fit the repository's limits, checksums, the citation and `civex-release.zip`, the records in Civex's own format), sends it a file at a time, publishes, and writes the DOI into the release. A deposit that stops carries on from the files already sent; a published one is never published twice. The repository side is a target interface, so Figshare can follow.

- **A deposit and a release package carry schemas and data only.** Both are now made from an explicit list of what may leave the project: the records, their structure, the release's title, authors, licence and citation. A release's `release.json` no longer says who made, withdrew or yanked it, nor its internal ids or history positions, and the copy of the records in a deposit is rebuilt from the same list (no audit, notes, workflows or other members). A host stores nothing different; releases made before this keep their old `release.json` in the stored bundle, and a deposit cleans it on the way out.
- **Deposited files go as they are when they fit.** When the whole package fits the repository's limit on files (Zenodo takes about 100) the files are sent under their own names with a `files-index.csv` saying where each belongs; only a package that does not fit gets zip parts.
- **A deposit can say how the data was processed.** Off unless asked for (`processing=True`): the steps of the project's workflows, never where they run, setup, secrets, permissions or logs. The text is in `DepositPlan.processing` for review, and a step that looks like it holds a password, key, token, address with credentials or a long random string stops the deposit with a sentence naming the step. A host gives the workflows through `DepositService.workflow_texts`.

- **Release exactly what you mean to.** A release's scope can carry rules (`rules`): only some kinds of file (`.wav`, `image/*`), never some kinds, no file above a size, files only from chosen fields, and fields left out altogether (their values, files and data dictionary entries). A file left out leaves a note in the release (name, size, checksum, why), the release page and a deposit's README say what was left out, and the rules are saved with the release and covered by its content hash. `POST /releases/plan` takes the rules and answers with what stays and what goes by kind of file, and, given a target (`"zenodo"`, or `max_bytes` / `max_file_bytes`), whether it fits and which kinds to leave out, largest first. A host stores the scope as before (it now holds `rules`) and shows the controls itself.

- **Time limits for PostgreSQL work.** A request to civex's own server stops a query after 30 seconds (two minutes for sync) and says it took too long, and the database cancels a query whose computer has gone away (checked every 10 seconds, PostgreSQL 14 and later). Imports, retention, releases, permanent deletes, file clean-up and database upgrades are exempt. Set them in `[db]` (`statement_timeout`, `idle_transaction_timeout`, off by default, and `client_check_interval`) or with `CIVEX_DB_*` environment variables. A host that passes its own engine sets its own limits on it.
- **`AppContext.outside_transaction()` and `ctx.in_transaction()`** for a host or route that moves bytes: inside the block, calls to the bucket end the open transaction first. `civex.db.limits.local_settings` keeps a per-transaction setting (such as `lock_timeout`) for every transaction a request's session begins. The idle-in-transaction limit now applies to sync requests as well (it is off unless a host sets it).

### Changed

- **A deleted record's history entry holds what it was, not its values (sync protocol 8).** Deleting a record used to copy all its values into the history, and send them to the server, though the record itself keeps them until it is deleted for good. Now the entry says which record it was and where it sat; undoing the delete brings the values back from the record. A delete sent to the server carries how far the device had read the server's changes, and the server keeps the record (an edit-versus-delete conflict, as before) when anyone else changed it after that. This applies to deletes made from now on: on a project with 342,000 deletes in its history, the same deletes would take about 78 MB instead of 254 MB (existing entries are not converted). Desktop and server update together: the server refuses a device on protocol 7, which must update, and a host updates with it. History still shows what a deleted record held, read from the record while it can be restored.
- **Old changes keep who, what and when, not their values.** After a year (Settings › Retention › "Keep details of changes for", `[retention] values_days`; `0` keeps them forever) a change to a record keeps only who made it, what it was about (its id, name and collection) and when; its values are dropped, so the history no longer shows it field by field and it can't be undone. The server does this once a day (and a clean-up from the settings does it too); a host calls `ctx.retention_svc.thin_values()` on its own schedule, and the setting comes through its settings store like the others. History about anything that can still be restored, changes not yet synced or refused, and the marks left by permanent deletes keep their values; so does a change numbered after one too recent to thin, whatever time its device gave it. As with clean-up, a device that has not synced since before the oldest thinned change copies the project again. History entries say `thinned`. On a project with 1.4 million history entries this frees about 370 MB of the 538 MB the eligible changes hold.
- **One index fewer on the change history.** The newest clock stamp, which every change made while a project syncs follows, is now kept in one row (`sync_meta.last_hlc`) instead of read from an index on `audit_log.hlc`. The migration fills it from the log and drops the index: about 50 MB less on a project with 1.4 million history entries, and one index entry fewer to write per change (on such a project, writing 100,000 entries took about a fifth less time).

### Fixed

- **A file over 2 GiB from a bucket can be zipped.** Zips of files read from a bucket stopped at 2 GiB; they now carry on as zip64.
- **The command line shows the time left and what holds a transfer up.** `civex sync now`, `send` and the connect progress now print the same time left and plain-sentence note (a wait, a big file being finished, the upload limit) that the app shows.
- **A sync error no longer outlives its cause.** The last sync problem is cleared by the next successful sync, and by leaving the server it came from; one older than the last success is never shown as current.

- **Connecting to another server no longer fights a sync that is already running.** On a large project, connecting while the app's background sync was sending changes could stop with "Another civex process is using this project right now". Connecting and disconnecting now wait for the running sync to finish, and say so ("Waiting for the sync already running to finish"); connecting then clears what the old server said a part at a time ("Preparing to connect"), and stopping it half way loses nothing: connecting again finishes it. Finishing a large first upload is settled a part at a time too.
- **Files sent while connecting to another server now reach the new one.** Sending or checking files runs beside sync, so a file still going to the old server could be marked as held after connecting, and the new server never got it. Such a pass now stops when the project changes server, keeps nothing the old server answered, and the files go to the new one.
- **Big files download much faster from a host that keeps files in cloud storage.** Such a file used to come down on one connection; it now comes in parts, several at once, straight from storage, and a download link that expires part way is renewed.
- **A file sent straight to a host's cloud storage is checked before it joins the project.** It now arrives in a holding area; the server checks its size and its contents against the file's fingerprint, and only then adds it. Wrong or partial bytes are thrown away and never replace a stored file, and a file that came in parts no longer waits to be checked later. Civex Desktop must be updated to send files to such a host: an older one is told so before it sends anything.
- **Big files upload much faster from the web app on a host that keeps files in cloud storage.** Files of 8 MB and more go straight to storage in parts, several at once, checked against their fingerprint before they are added; a dropped connection carries on from the parts already sent, and Stop drops what was sent. The progress bar shows the speed and time left as before. If storage won't take files from the browser, they go through the server as before.
- **Many small files sync much faster with a host that keeps files in cloud storage.** Each file used to cost two or three requests one after another. Now files up to 4 MB go many to a request through the server, which puts them into storage several at once; bigger files still go straight to storage, with one request for up to 100 of them before and one after, and as many on their way as fit the connection. Downloads ask for up to 100 files in one request and fetch them straight from storage, many at once, on connections kept open. 200 small files now take 3 requests to the server to send and 2 to fetch, not 600 and 200.
- **A server whose files are in a bucket stores and reads many files at once.** Files arriving in a pack, files copied or moved between places, and many uploads finished together each go side by side within a set amount of memory, and a bucket that asks to slow down, or a request that times out, is tried again after a pause.
- **A big upload or download that is interrupted carries on from where it stopped.** Sending a big file to a host's cloud storage used to start again from nothing after a stop, a crash or a long wait; it now asks the storage which parts it already holds and sends only the others, and a part's link that has expired is renewed and the upload goes on. A big download is kept in the project (`_civex/incoming`) with a note of the parts that arrived, so after a stop or a crash only the missing parts are fetched; a kept file that turns out wrong is thrown away and fetched again.
- **One damaged file no longer stops the files after it.** If a host sends a file whose content is not what its fingerprint says, Civex skips it, carries on with the rest, asks for it again after an hour, then six hours, then daily, and tells the host so it checks its own copy. Settings and `civex sync status` say "1 file couldn't be downloaded intact; the server is checking it" instead of counting it as missing.
- **Requests to a host can no longer hang.** Every request has an overall time limit that grows with the size being sent, even when the other side trickles bytes; connections use TCP keep-alive so a dead network is noticed within a minute or two; a timed-out request is tried up to three times with growing pauses; a failed download of many small files costs only that group; and a failure that is not a network one (a full disk, say) now waits and backs off instead of retrying every two seconds. A push the host refuses as too large is split by size and sent in parts instead of failing for good.
- **Closing Civex Desktop mid-transfer is clean.** It stops starting new transfers, waits up to 15 seconds for the ones under way to reach a safe point (downloads and uploads both stop between parts), keeps what they have to resume next start, and logs what was left.
- **A project's sync lock can no longer get stuck.** It is now a lock the operating system holds for the process that took it, so it is free the moment that process ends, however it ends. Before, a lock left by a crashed process could block sync for up to an hour, or longer if the process id was reused.
- **Sync never waits on the network with a write open.** Sending changes, downloading files and asking the server which files it holds commit what they wrote before each request, so the app and other windows are not held up while an answer is slow to come.
- **Settings › Data retention no longer slows a large PostgreSQL project to a crawl.** Counting and removing the history of records that no longer exist read the records again for every history entry once the project was large (hours for a million entries). It, and three other queries like it, now take seconds.
- **A host no longer holds a database connection while a file upload or download is in progress.** A sync request used to sign the device in and keep that database transaction open while it waited for the file's bytes or for cloud storage, so a few slow uploaders could use up every connection and stall everyone else. The connection is now released before the bytes are read or storage is called, and the file is recorded in a short transaction afterwards. Packs record their files between waits too, and a download from cloud storage opens its file first and then holds nothing while it streams.
- **A slow cloud-storage call no longer stalls the whole server process.** Writing an uploaded file to disk or to the bucket, recording it, and committing a pack's files ran on the thread that serves every request of a worker, so one slow call held up all of them. They now run on worker threads.
- **A busy bucket is told apart from a full or missing one.** When cloud storage keeps answering "slow down", a server error or a timeout after civex has asked again, a device now gets 503 with a `Retry-After` and waits, instead of 507 "volume unavailable", which looked like a failure. Cloud-storage connections have connect and read time limits and slow themselves down when the bucket asks them to, and one connection is shared by every project on the same account and endpoint (it used to be one for each project, dropped in the order they were made, so a host with more than 64 active projects made every request wait its turn to build one).
- **Two devices sending overlapping files can no longer deadlock the database.** Files are recorded in a fixed order, so two writers that name the same files in different orders wait for each other instead of each holding what the other needs.
- **Asking which files are missing is one query for a reader who sees only some collections,** not two for every file asked about (up to 5,000).
- **Five file routes of the sync protocol were missing from the time-limit table** (`begin_uploads`, `complete_uploads`, `download_links`, `resume_upload`, `suspect_file`); they are classified now, and a host that mounts them sets a lock timeout for them like the rest.

- **Security: an upload straight to a bucket could replace or remove a stored file.** A device that may add files, but cannot read a file, is offered an upload for it as if it were missing. Finishing that upload replaced the stored file with the bytes sent, and announcing a wrong size removed it. Now an upload of a file already stored is sent to a throwaway place in the bucket and dropped, so its bytes never reach the stored file, and a wrong size is refused without removing anything.
- The Activity page no longer reads a project's whole history to show one page of it. On a project with 1.4 million history entries a page took 3 seconds, and up to a minute when the history wasn't in memory; it now takes a fraction of a second, however long the history is.
- A collection's counts per kind (the tabs above its records) are read from a new index instead of every record. On upgrade, a project's database gains the index `ix_records_live_dataset_schema`; building it takes a few seconds on a large project.
- The per-drive storage figures (files nothing uses, files kept only for run history, files several collections share) are worked out in one pass instead of three lookups per stored file: about ten times faster.

## v2.5.2 — moving a project's files between a drive and a bucket (2026-12-04)

### Added

- A host that has moved a project's files itself, from a drive to a bucket or back, can record the new place (`ctx.bucket_svc.relocate(from_volume, to_volume)`). Only the record of where each file is changes; records, history and sync are untouched, and running it again changes nothing.

## v2.5.1 - a logo

### Changed

- The new Civex logo. Civex Desktop has a new app icon (Windows, macOS and the launcher), and its welcome screen shows it. The web app's header shows the logo, and the page has a favicon. A host's own name or logo is still shown in its place. The logo files are in `brand/`.

### Fixed

- Publishing a workflow no longer takes Python's bytecode caches (`__pycache__`, `.pyc`) from its folder: a host answered "Request validation failed" to the publish and the workflow was not shared.

## v2.5.0 — a workflow builder, runs that say where they are, a clearer record page (2026-12-03)

### Upgrading

- **Workflow format.** A command step is a name, one `run:` line (run with
  `bash -e`; a multi-line `run:` is refused, put the commands in a file of the
  workflow's folder) and its `files:`. Setup sits beside the steps per place:
  `setup: {hub: {image, commands}}` (a computer uses its own tools: there is no
  per-computer list, and a file that still has one reads, the list dropped at
  the next save); resources stay in `needs.resources`. One `permissions:` block holds `data` (what used to be
  `may_change`), `review`, `network` (`{setup: [sites], steps: none | any | [sites]}`; a host gives setup the
  same sites as the steps, besides the package sites that are always open), `secrets`
  and `computer` (`own_folder` | `everything`). Removed, and refused: `runs_on`
  (a workflow runs wherever it can, `places`: a host one with no commands or a
  hub setup, a computer any), `may_change`, `needs.network`, `needs.secrets`,
  step images, `env`, working directories, `cache:`, `continue_on_error`,
  outputs, params, context, lookups, `group_by`, children, `for_each`, `uses:`
  step folders, `shell:` and `file:` steps, and requirements auto-install.
  Built-in steps are unchanged, and a workflow of built-in steps only loads
  and runs as before. Rewrite other workflows in the editor or by hand.
- A workflow saves only what its `permissions.data` allows (collections or
  kinds, their fields, and `add`, `update`, `delete`, `add_files`,
  `remove_files`). Without it, built-in steps still save what they are set
  to, but code steps' changes are not saved. A test is held to the same rules,
  so it shows what a run would save. The Save to record step
  (`civex.apply@1`) is gone; a run saves when it ends.
- On a host, the version of a workflow that runs is chosen: a device's
  publish adds a version that waits until someone uses it (`POST
  /workflows/{name}/use`), a workflow new to the host arrives off, and a save
  in the host's editor becomes the running version. A host's
  `list_definitions` hands over the running version and its number, and
  `HostRun.version` carries it back. New tables `workflow_running` and
  `workflow_changes`.
- `POST /records/delete-preview` no longer returns `confirm`. Every record
  delete goes to Recently Deleted, so a plain confirmation is always enough; a
  host or client that read `confirm` should just ask for one.
- A step may carry an optional `name:` (what it is called on screen). A civex
  before this version refuses `name:` on a `run:`, `file:` or `uses:` step, so
  a host that runs such workflows needs this version.
- The authority refuses an upload of a file every live record names as a kind
  it doesn't store: `415` with `X-Civex-Code: file_not_stored` on
  `PUT /sync/v1/files/{sha}`, `POST .../parts` and `POST .../upload`, and
  `code: "file_not_stored"` for that file in a `POST /files/pack` answer. A
  device of this version keeps such a file; an older device counts it as
  refused and tries it again on its next pass. A file no record cites yet is
  taken (its kind can't be told from its bytes).
- `SyncRepository.kept_on_devices` takes the rule and answers a dict (file ->
  the kind not stored, or None when its field doesn't upload) instead of a
  set. A new `sync_meta.stores_files` column (migration `a4c7e2b9d6f3`).

### Added

- **A run's save shows how far it has got.** While a run saves what its
  steps proposed, its page's Save changes row counts the records saved and
  its pane shows a bar and, per kind and field, what has been saved so far,
  on a computer and on a host (`saving_progress` on the run;
  `HostRun.saving_progress`, `run_job(on_saving=...)`). The save stays all
  or nothing.
- **Set up environment shows from the start** of a run whose steps run a
  program (`has_setup`), and a setup command that fails marks it failed and
  its step skipped.
- **Steps reach related records.** Every record in `$CIVEX_RECORDS` and every
  `civex records find` result carries `parent` (the id of the record it sits
  inside, or `null`). With `find_records` (or `read`) in
  `needs.capabilities`, `civex records get ID` reads any record the workflow's
  account may read, not only the step's own (`--parent` reads the record's
  parent), and `civex file get ID FIELD` fetches such a record's file to the
  step's temporary folder (or `--to`), in pieces of 4 MiB checked against its
  sha256, at most 2 GiB. A record the account may not read answers as missing.
  Both work on a computer and on a host's runners: the step's socket gains the
  `get` and `file` requests (protocol version 1; an older host refuses them by
  name).

- **A step proposes, the save shows.** A step's log says "Proposed: …"; the
  save after the steps is its own stage ("Save changes", in a test "Would
  save") listing per kind and field what was saved, what the workflow's
  permissions did not allow (with the reason) and what was already so. Runs,
  their changes, tests and a host's trial records carry it as `save`. A test's
  summary agrees ("Would change nothing · 56 changes not allowed"), and Allow
  these fills Permissions → Data.
- **Workflow editor.** The Steps tab is the flow (Starts, Set up, each step)
  with the open one beside it, the width of that side panel dragged and
  remembered, and a Permissions card whose lines link to their Settings pages.
  Settings are pages: General, Access (a host's rules for people, where it
  offers them), Permissions (what the workflow may do: data rules as sentences
  and chips, and whether changes wait for approval), Internet (one choice for
  setup and steps: package sites only, these sites, or any site), Secrets,
  Resources and, where it can run on a computer, Files on this computer.
  Environment is one image and one code window of setup commands, with Set up
  now. New script makes a starter R, Python or shell file in the workflow's
  folder and fills in Run; a test uses the unsaved text. "What your script
  gets" lists its environment variables with their values after a test.
- **Workflow history.** `GET /workflows/{name}/history` lists versions (who,
  when, runs on each) and on/off changes; `GET
  /workflows/{name}/versions/{n}` gives a version's text and files. The
  History tab compares versions (side by side, stacked on a narrow screen),
  and "Use this version" makes one the running version. A run's page links
  to the version it ran.
- A host's setup commands each report whether they were reused from an
  earlier setup (`reused`) and, if so, when that line was built
  (`HostSetupCommand.built_at`). The run page marks such a line "reused ·
  built 12 min ago" with no log, and says first which lines were reused and
  where this set up started. A host's run that stopped in its setup offers
  "Set up again" instead of "Run again" (and no "Run again on failed").
- Runs a server waits to approve: a run there can wait for approval before
  anything of it runs (status `approval`). Its page says who caused it, which
  secrets and internet access it would get, and offers Approve and Reject to
  whoever may; the Runs list has a *Waiting for approval* filter. A computer
  connected to such a server lists what waits for its person (on Home and the
  Runs page) and approves or rejects from there. For a host: `HostRun.approval`
  (`HostApproval`), the `ListsReviews` hook (`reviews()`), the sync routes
  `GET /sync/v1/reviews` and `POST /sync/v1/reviews/{id}/approve|reject`, and
  `TriggerMatch.causes` (who made the entries that started a run).
- A workflow's Settings show a host's rules for it (who may run it, whose
  runs wait for approval) and change them: the `SetsWorkflowRules` hook
  (`workflow_rules`, `set_workflow_rules`) behind
  `GET/PUT /api/workflows/{stem}/rules`.

- A run's page shows what each step got and gave: the records it was handed
  (with their fields, or by name for a batch), the files staged for it, what
  it took from earlier steps, and the values it proposed, whole while the step
  fits its budget ("Trimmed to fit" only when it does not). Between steps, a
  line says what one step passed to the next. The step keeps what it got under
  `inputs["civex:given"]`; a host's `run:` steps no longer keep empty inputs.
- The run page is in stages: Setting up (the environment once, each setup
  command with its time, exit code and output, and the runner's notes),
  Running (one line per step, opened for what it got and gave and its own
  log, with what it passed on between steps) and Saving. A step in another
  image says so, a step that runs on the server says that. The workflow
  builder's Try shows a trial's steps the same way.
- A host may report a step's setup output apart from its log
  (`HostStep.setup_log`) and the scratch space it used
  (`HostEnvironment.scratch_used_mb`, `scratch_peak_mb`); the page shows
  memory, CPU and scratch used against their limits, "not measured" when a
  host did not say. Runner time under a minute is given in seconds.
- The run page says until when a host keeps step details, and that they were
  removed once they are. The link to the workflow shows only where its page
  opens.
- Pages update as things change: `GET /api/live` streams what each commit
  changed (records and collections, with kinds and ids when few; runs and
  trials; transfers), never the data, filtered to what the reader may see.
  The app refreshes just the matching views and polls far less while the
  stream is open (and as before without it). A host passes `Project.live`
  (`civex.domain.live.LiveChannel`) to carry changes between its processes;
  a channel with `publish_in` is told within the commit's transaction. A
  plain `civex serve` uses an in-process channel.

- `may_change:` on a workflow, checked as each change saves, on a desktop
  and on a host alike. A change it doesn't allow is not saved; the run lists
  it under "What changed" as *Not allowed*, with the reason, and counts it.
- `review: true`: a run ends *Waiting for review* and holds its changes until
  someone who may edit records approves (each change checked again) or
  rejects them (`POST /runs/{id}/approve|reject`; a host answers them through
  its `HostedRuns`). Held changes expire after 14 days.
- `civex clone` and `civex sync connect` without an invite open your browser at
  the server's sign-in page to approve this computer, and print the link and
  code as well, for another device such as a phone. `--no-browser` only prints;
  nothing opens when the output isn't a terminal, under CI, or with no display
  (over SSH, or a Linux console).
- `civex sync now` signs in again when the server says this computer acts for
  nobody there yet (a refusal coded `sign_in_required`), then syncs once more.
  A refusal because you may not write is shown as it is.
- A host can switch on the feature `hosted_signin` when people approve their
  own devices on its sign-in page: the app then shows no list of devices asking
  to join.
- The devices listed under `/remote/authority` carry their `device_id`, so a
  host can match them by id rather than by name.
- The desktop app opens projects in windows of their own, several at once:
  "Open another project in a new window…" and each recent project under
  "Open in a new window" in the Project menu, and a right-click menu on the
  start screen's recent projects (Open, Open in a new window, Remove from
  list). Opening a project that already has a window brings that window
  forward instead of opening it twice. Each new window opens a step down and
  right of the last. On Linux each window open at once keeps its web data in a
  folder of its own; on Windows they share one, as WebView2 allows. civex
  updates only from the first window, once the others are closed.
- **Files this repo stores** (Settings, while accepting devices; `[sync]
  stores_files` in `config.toml`, `PATCH /remote/authority`): choose the kinds
  of file an authority keeps, as a file field's accepted types are chosen
  (Images, Audio, PDF, ... and other extensions). None chosen keeps every
  file, as before. A file of another kind stays on the device that has it:
  its record syncs in full, the device doesn't send its bytes or count it as
  owed, sync status says how many stay and why ("12 files stay on this
  computer: this repo doesn't take .raw files"), and the authority's app says
  "Stays on the device that has it" instead of calling it missing. Devices
  learn the rule when they sync (`hello` carries `stores_files`). A file is
  judged by the names records give it; one with no extension is not stored
  once a rule is set. It applies to new uploads only: nothing already stored
  is removed. A host stores the setting through the project's config store.

- **A run says where it is, in two stages.** A host's `stage` gains
  `gathering` (the host is getting the first step ready: "Preparing", with
  `preparing_done` of `preparing_total` records read) and `no_runner` (a step
  waits and no runner is online: "No runner is online"). `preparing` stays the
  runner setting up its sandbox ("Setting up"), so the time of one is not
  taken for the other.
- **One Activity card** on a record page and over a list: counts of what is
  running, waiting for you, failed and done; at most three rows, then "Show
  all (N more)". Runs held for approval are one row per workflow with
  Approve all and Reject all; a failed run is red on its own row, a run done
  with warnings or unsaved records is not a green tick, and a run of yours
  that ended just before the page opened still shows. Failed-run groups under
  Runs can be dismissed until they fail again.
- **The record page** is panels with dividers: the Fields (the first five,
  then Show all N fields; files are fields too) and what is inside as a simple
  table whose controls are one title row and one toolbar row (search, saved
  filters, filter conditions). Charts are a split sidebar beside the table
  with one switch: Records, Both or Charts. Previous and next move among the
  records of the same kind under the same parent ("2 of 5").
- **Columns.** A list opens with the first 8 fields until a person picks their
  own (the button says "Columns 8 of 72"); shift-click ticks or unticks a
  range of columns in the picker.
- **The run page's chain** (the workflow before and those after) sits in the
  left list with the steps, each a link with its status.

### Changed

- A run's page is laid out like a CI job: a list on the left (Summary, Set
  up environment, every step of the workflow from the start, Save changes or
  Waiting for review), each with its state (waiting, in progress with a
  spinner, done, failed, skipped) and a time that counts while it goes; the
  row picked shows its log, following live. The page follows the step in
  progress until another row is picked, and opens a finished run on its
  failed step. Queued and waiting for a runner show in the header. A chain
  (the run that started this one, those it starts) shows on the Summary.
  A host's run detail lists every defined
  step with its name and start time (`HostStep.name`, `started_at`) and when
  the stage began (`HostRun.stage_since`); civex's own runs do the same.
- A run that finished with changes the workflow may not make says so in
  its header, on the runs list ("Saved 12 · 479 not allowed") and on Save
  changes, which lists the save stage by kind and field (saved, not allowed
  with the reason, unchanged) and links to the workflow's Permissions.
- Changing a record now keeps its required fields filled and its unique
  fields unique, as adding one does: an edit, a bulk edit, a workflow's save,
  a spreadsheet import into existing records and the assistant's update are
  refused with the same message as a new record ("Missing required fields:
  code"). Only a change that empties a required field is refused, so a record
  made before its field became required can still be edited. Adding a record
  now also refuses a required field sent empty, not only one left out. Undo,
  and a record brought in from a bundle or a copied project, may keep an
  empty required field, as the record held it, but still refuse a unique
  clash; a change arriving from another device at a server
  is flagged or refused as before.

- The sign-in and "not found" messages no longer tell you to ask an admin:
  they point to the server's sign-in page, or say to check the address.
- Deleting records, a collection or a kind no longer asks you to type its name,
  however much it takes with it: it all goes to Recently Deleted. The dialog
  still says what goes with it and now says it can be restored from Recently
  Deleted. Typing is still asked for deletes that cannot be undone.
- On a device synced to a server, a workflow run downloads the files its steps
  need that are only on the server before it starts, and says so in its log
  ("Downloading recording.wav from the server"); it used to skip the record.
  A test changes nothing without asking: when the tested record's files are
  only on the server it stops before running, says which ("recording.wav isn't
  on this computer. Download it to test?"), and a Download button fetches them
  and tests again. The trial answer carries them as `files_not_here`. A host
  is unchanged.
- The record a workflow test runs on is chosen from the records explorer, with
  the same search, filters, saved filters, columns and sort as a collection,
  across every collection. A row click (or its "Test on this" button) picks
  it; tools that change, export or release records are not shown there. The
  search box also clears and types normally while a record is chosen (it
  used to snap back to the chosen record's name). `RecordsExplorer` takes an
  `onPick` for this, and works the same in a host's embed.
- The records inside a record show the same tools as a collection: filters,
  saved filters, columns and export are there at once, with no Filter button
  to open them first.
- The built-in "Apply changes" step is now called "Save to record" everywhere
  (step list, Add menu, run logs, help, test panel). Its card shows one line
  saying whose work it saves, with counts after a test: "Saves what step 1
  (ctr) made: 54 fields, 1 file". Its YAML is unchanged (`civex.apply@1`).
- An open step has one header: its number and name show once, and Rename,
  Move up, Move down and Remove step are in its ⋮ menu.
- A workflow run's page explains what each step did, drawn like the
  workflow's builder: what it got and from where ("8 files from the upload",
  "from step 1 (Files)"), what it saved (created, updated, unchanged, with
  links to the records), and why it left files or rows out, grouped by reason
  with examples ("8 files not saved: no name matched `sel_(\d+)\.wav$` · e.g.
  a_sel_01.wav (and 7 more)"). Its printed lines sit behind "Full log". A
  run's warning carries the same reasons; it never ends in an empty reason.
  A step that saves files leaves out, without a warning, files whose type is
  outside its pattern's or field's accepted types, and counts them as "not
  for this step". A run that leaves files or rows unsaved, or saves nothing,
  shows "Finished with problems" (its status is still completed with
  warnings). `civex.save_records@1` gives three new outputs: `not_saved`
  (`[{reason, count, examples}]`), `not_for_step` and `records_saved`; the
  single-run read gives each step's `depends_on`, `got`, `outputs`, `saved`
  and `problems`. A host's runs show status, time and log as before.
- A run on a host's runner has a page you can read top to bottom: what it
  came to in one sentence ("Saved 25 records (3 new)"), tiles for created,
  updated, unchanged, not saved and failed, then each step as a card that
  always reads the same way (what it got on the left, what it gave on the
  right, one problems box only when there were problems, then Environment and
  Log, folded), then every record it ran on, by name: status, time, what it
  changed (old → new, or "12 fields" that opens to their names) and the last
  line it printed, filtered by how it ended, sorted, a page of 50 at a time.
  Who started it and why ("Run again by jamie on 25 records from run …"),
  when and its runner minutes sit quietly by the title. Environment tells how
  the step's environment was made, in order, when the host says: the image
  and its digest (pulled or already there, and how long), each setup command
  with its time and exit code (or the earlier environment it reused), the
  packages, the cache, the resources given and used, and where it ran.
  "Gave" counts each declared output across the run and leaves empty ones
  out; a Save to record step says "Saved 25 records" and which fields it set.
  While the host keeps them, picking a record shows what each step got and
  gave on it; after that a line says how long they are kept. For hosts: new
  `HostEnvironment`/`HostSetupCommand` (`HostStep.built`), `HostRun.rerun_of`,
  `HostRunDetail.flow_hours`/`flow_kept`, the `KeepsStepFlow` hook and
  `civex.workflows.host.step_flow` (a step's inputs and outputs cut to a
  bounded preview, with the host's own masking); `GET /runs/{id}/records`.
- A run of a batch workflow lists one row per record on its page, each with
  its own changes (old → new, or "No change") and what the step said about
  it; a record has no time of its own when only the batch's is known, and the
  step cards count records, not batches. The Save to record step logs what it
  saved (counts and field names, never values); the full log holds every
  step's lines, a host's runner lines included, in step order. A band under
  the totals shows runner minutes, time per phase (waiting, preparing,
  running, saving), records a minute, the slowest step and peak memory and
  CPU against what the step was given. `GET /runs/{id}/records` rows carry
  `batch` (the batch's size).
- The authority refuses an upload of a file every live record names as a kind
  it doesn't store: `415` with `X-Civex-Code: file_not_stored` on
  `PUT /sync/v1/files/{sha}`, `POST .../parts` and `POST .../upload`, and
  `code: "file_not_stored"` for that file in a `POST /files/pack` answer. A
  device of this version keeps such a file; an older device counts it as
  refused and tries it again on its next pass. A file no record cites yet is
  taken (its kind can't be told from its bytes).
- `SyncRepository.kept_on_devices` takes the rule and answers a dict (file ->
  the kind not stored, or None when its field doesn't upload) instead of a
  set. A new `sync_meta.stores_files` column (migration `a4c7e2b9d6f3`):
  a host migrates its projects' schemas before serving this version.
- The app and the command line say "server" where they said "hub": Connect to
  a server, Server address, "Not on the server yet" for a file still on its way
  from another computer, and "Releases are published on a server" (also the
  sync refusal for a release).
- Where a host keeps what each step of a run took in and gave itself
  (`Project.keeps_step_flow`, or a `hosted_runs` with `step_flow`), civex no
  longer stores step inputs and outputs in its run records: only each step's
  status, timing, error and counts (for the step cards). The host still gets
  the steps as they ran on the runs `run_pending` returns. Runs recorded
  before this keep what they stored. On a device nothing changes.
- A step's flow masks a secret that is a number too (`step_flow`), as it is
  in the text of logs.
- Where a host keeps what each step of a run took in and gave itself
  (`Project.keeps_step_flow`, or a `hosted_runs` with `step_flow`), civex no
  longer stores step inputs and outputs in its run records: only each step's
  status, timing, error and counts (for the step cards; a "not saved"
  reason keeps its count, not its example names). The host still gets the
  steps as they ran on the runs `run_pending` and `run_job` return. Runs
  recorded before this keep what they stored. On a device nothing changes.
- `step_flow` hands a number to the host's mask as its JSON text, so a secret
  that is a number is masked like one in text.

### Fixed

- The workflow editor no longer adds `runs_on: server` to a new workflow or warns
  that a workflow "runs on a device" (the key is gone from the format).

- A workflow this civex can't read (one in an older format, say with
  `runs_on` or a step `image`, or with a mistake in it) no longer disappears
  from the workflows list, on a computer or on a host. It is listed with its
  name, "Can't be read" and the first problem (`cant_read` on
  `GET /workflows` and `GET /workflows/{stem}`), opens as text so it can be
  fixed and saved, and never runs or starts by itself until then. A host's
  `list_definitions` gives that same one-line problem.
- Connecting to a host that has a sign-in page: Settings → Sync now opens
  that page and offers it ("Open the sign-in page"), with the code to check
  there, as the Connect page does, instead of only naming the code. Its status
  says the address being joined (`awaiting_approval.address`).
- A connect can be cancelled while it waits to be let in or starts
  (`POST /remote/connect/cancel`, a Cancel button on Settings → Sync and the
  Connect page). It leaves no remote set; what a copy had taken stays, and
  connecting again resumes it.
- Editing a field on a record no longer puts back another field someone else
  changed since the page opened. If they changed the same field, the save stops
  and shows both values, theirs and yours, to keep one. `PATCH /records/{id}`
  with `merge` takes an optional `base`, what those fields held when the edit
  began, and answers 409 `conflict_moved` with their current values when one
  changed in between.
- `civex sync connect` shows (and opens) only a sign-in page on the server's own
  address, as the app already did.
- On a host that keeps workflows in its library, a device may publish to it
  whenever the person it acts for may edit workflows. It no longer also needs
  `civex sync device allow-publish`, which is for a server with no people of
  its own.
- A step can be renamed: click its name (or Rename in the ⋮ menu), Enter or
  leaving the box saves, Escape cancels. The name is kept as `name:` in the
  YAML; the step's `id`, which other steps use, does not change.

## v2.4.1 — large releases list their files again, tests say where they wait (2026-12-01)

### Added

- A test a host runs says where it is before it starts: its steps show
  "Waiting to start" or "Waiting for a runner" until the host gives each step's
  own state, instead of "Testing" from the moment it was asked for. A host
  tells it with `HostRun.stage` on the trial's run (`HostedTrialResponse.stage`).

### Changed

- A table step's separators can be chosen before any sample file is read
  (none ticked: found from the file), and its columns can be named and sent to
  fields without one.

### Fixed

- On Windows, a table step split on more than one separator failed with
  "Permission denied" on a temporary file.
- On Windows, a log line holding a character the console cannot show no longer
  puts a "Logging error" into a run's log.
- Listing the files of a release, or checking which of its files a host
  already holds, took time in the square of the release's size: hours for a
  release of 200,000 records, during which the request (or a host's task) held
  its database transaction open. It now takes time in step with the release.
- A workflow installed from a host's library no longer shows "Changed here"
  straight after it is installed, nor asks to replace it when installed again.
  Whether a workflow is on is each place's own, so its `enabled:` line is no
  longer compared: a library version now carries the hash of its text without
  that line (a migration fills it in for the versions already kept).
- A record's page says where it stands with its server once, not twice.

## v2.4.0 — code steps and Apply changes, workflows you can test, one run page with undo (2026-12-01)

civex 2.4 is the workflows release. A step runs your own code from a file in
the workflow's folder, and what it changes is held until an Apply changes step
writes it. A workflow is built and tested side by side, on a real record or a
made-up one, and a test saves nothing. Each run has one page with what it did
and an Undo, and a host can run and test workflows the same way. Copying a
project and moving files are much faster; custom plugins are gone.

### Upgrading from 2.3

Every change that can break an existing workflow, script, setting, host or
habit, with the one-line fix. Nothing here needs doing for a project that has no
workflows; the database upgrades itself on first start. The sync protocol
version is unchanged, and the new file-pack download is used only where the host
offers it.

**Apply changes**

- **A code step's changes are written by an Apply changes step**, not as the
  step ends. A workflow saved without one gets one at load (before a built-in
  that follows code, before a code step given child records, at the end), named
  `apply`, `apply_2`, … and written into the file at the next save. Nothing to do.
- **Apply is per record.** A record whose run fails before its Apply saves
  nothing its code steps asked for; a `batch` step's failure not tied to one
  record holds back the whole batch.
- **`civex records find` sees only applied changes.** Fix: a step that finds
  records an earlier step made needs an Apply between them.
- `civex records set|create|delete` and `civex file put` still work (they write
  `changes.json` lines); `set.json` and `<record id>/<field>.<ext>` are unchanged.
- On a host, a step's run token is read only.

**Workflow files and steps**

- **Custom plugins are gone.** A `plugin:` step that is not built in, a
  `script:` step, a `cmd:` step and an image with no commands are refused when a
  workflow is saved, run or installed, and `_civex/plugins/` is no longer read.
  Fix: write it as a `run:` or `file:` step; `docs/guides/steps.md#from-a-plugin`
  shows how.
- **A Table step's `field: X` is translated for you** on read and written as
  `inputs: {files: __record__.X}` at the next save (old text kept as `.bak`).
  Any other setting a step does not take is refused, saying what to remove.
- **`civex output` and `civex output get` are removed**, as are
  `$CIVEX_OUT/tables/`, `$CIVEX_OUT/sets/` and `{"output": ...}` lines in
  `changes.json`. Fix: write `$CIVEX_OUT/<name>` (a value), `<name>.csv` (a
  table) or `<name>/` (files) and list `<name>` in `outputs:`.
- **A declared output that is missing fails the step**, naming it; anything
  else left in `$CIVEX_OUT` is scratch. Fix: declare every output a later step reads.
- **A step's request carries `inputs` as a manifest**, not the values. Fix: read
  `$CIVEX_IN/<name>` (a small value is also in `$CIVEX_IN_<NAME>`).
- **A table a commands step gives is typed**, and Save as records skips (with a
  warning) a row whose cell cannot convert. Fix: compare numbers as numbers; read
  the warning for skipped rows.
- **An installed workflow starts off**, and a library install checks its
  lookups. Fix: switch it on in its Settings tab.
- **More is checked when a workflow is saved**: a `lookup` in a collection you
  cannot read, a `with:` that does not fit its `step.yaml`, `uses:` with `run:`,
  an `outputs:` name civex keeps. Fix: correct what the message names.

**Removed**

- **Saved test cases**: `civex workflow test`, `_civex/workflow-tests/`,
  `GET/PUT /workflows/{stem}/tests` and `.../tests/run`. Fix: test on a record in
  the editor, or with `civex workflow try`.
- **The Run on… page** and its app route `/workflows/{name}/run`. Fix: run from
  the records list.
- **`POST /workflows/stand-in`**, and `stand_in` on `POST /workflows/sources`.
- **`POST /workflows/{name}/run` no longer passes a raw `inputs` object to a
  host.** Fix: send `values`.
- **Where a host has its own runner, `POST /workflows/try` and `/try-many`
  answer 501.** Fix: `POST /workflows/trials`.

**Settings, commands and features**

- **`[plugins] default_timeout_seconds` is now `[workflows] step_timeout`.** Fix:
  rename the key; the old table is ignored (default 60).
- **`civex plugin ...` is removed**, and `civex doctor --fix` is
  `civex doctor --repair`. `civex sync library` takes only `workflow`, without
  `--without-plugins`.
- **Bundles and the library no longer carry plugins.** Library items of kind
  `plugin` are deleted by the migration (workflow versions that pinned them lose
  the pin). Fix: before upgrading, copy out any plugin you still need
  (`civex sync library show plugin <name>` on 2.3) and back up the database.
- **The `plugin_editor` and `plugin_install` features are gone**, with
  `/plugins` routes, container plugins and the `civex-plugin-sdk` package. Fix:
  `GET /steps` lists the built-in steps; SDK code becomes a `run:` step.
- **"Failures by plugin" is "failures by step"** (widget `step_failures`); saved
  dashboards are converted.

**Hosts and the Python API**

- **Plugin code paths moved.** `civex.plugins.*` is `civex.workflows.builtins.*`;
  `Plugin*Error` is `Step*Error` (error kinds `step_error`,
  `step_contract_error`); `PluginsConfig` is `WorkflowsConfig`.
- **A host's workflow definitions no longer carry `script`/`script_file`**; a
  step's `run` is its commands (`StepRunner.run_job`, `step_sdk.sdk_files()`).
- **A host that sets `require_step_image` refuses a commands step with no
  image.** Fix: add `image:` (a host may pin a loose one to its digest on save).
- **A host serving files from a bucket should cap each device** at two pushes
  and six part uploads at a time, and may offer `POST /files/pack/download` and
  `GET /audit/earlier`.

**Sync**

- **A device no longer downloads the history from before it was made.** Earlier
  activity is read from the host when you look; against a host without
  `GET /audit/earlier` it is not shown.

### Workflows: code steps

- **Code steps propose, Apply changes writes.** A code step (`run:`, `file:`,
  `uses: ./folder`) no longer writes to the project: what it leaves in
  `changes.json` is checked when it ends and held. **Apply changes**
  (`plugin: civex.apply@1`) writes everything held so far, in step order, through
  the run's account (validation, history, triggers). A later code step sees what
  an earlier one asked for; `civex records find`, child records and built-in
  steps see it only after Apply. For hosts: `HostTrialRecord.unapplied` (additive).
- **What a code step changes, in plain words.** A code step shows a **Changes**
  output; Apply says which steps it saves from; changes are summarised
  ("Creates 14 Selection records · Updates Status on 1 Recording · Attaches 2
  files") in the Test pane and on a run's page, and View opens a table per kind
  of record with old → new.
- **A step's code in a file.** `file: clean.py` runs a file of the workflow's
  folder by its extension (`.py`, `.R`, `.js`, `.jl`, `.sh`) in that language's
  pinned image unless the step or workflow names one; a host writes that image
  into the saved workflow. `run: |` shell commands still run with `bash -e` in
  the workflow's files (`shell:`, `env:`, `working-directory:`,
  `continue-on-error:`), consecutive steps sharing one sandbox.
- **Code a step can start from.** "Start from working code" writes code for the
  step's own inputs and outputs in its language (Python, R, Node, shell), follows
  the inputs as they change and never replaces what is written.
- **A step gets and gives files, one folder each.** What it gets (`inputs:`,
  also `__record__.<field>`) is in `$CIVEX_IN`, what it gives (`outputs:`) in
  `$CIVEX_OUT`: a value is the text file `<name>`, a table `<name>.csv`, files the
  folder `<name>/`. Later steps read them as `<step>.<name>`.
- **Steps can loop.** `for_each: <step>.<output>` runs once per row, element,
  line or file (`$CIVEX_ITEM`, `$CIVEX_ITEM_<COLUMN>`, `$CIVEX_ITEM_PATH`,
  `$CIVEX_ITEM_INDEX`; `[workflows] item_parallel`).
- **Commands that read records and propose changes.** `civex records
  list|get|set|create|delete|find`, `civex file get|put`, `civex schemas`,
  `civex collections` and `civex log`; `find` reads live over a socket
  (`needs.capabilities: [find_records]`, a host relays it with `serve_find`).
- **`civex warn` and `civex fail`.** A warning lets the step go on and the run
  ends **completed with warnings**; `fail` stops it with that message. Warnings
  never hold back the save that started the run (`GET /jobs/warnings`).
- **Reusable steps.** A folder with a `step.yaml` (`name`, `description`,
  `image`, `files`, typed `options`, `run`) is used with `uses: ./folder` and
  `with:` (options in `$CIVEX_PARAMS`, checked on save). `uses: owner/repo/...@v1`
  needs a host's `StepSource`.
- **Prepare.** A step in an image has one Prepare box (`setup:`), a script run
  once on the image and reused for every record; `requirements.txt` in the
  workflow's folder is installed after it. `cache: {paths, key}` keeps folders
  between runs and `needs.resources.scratch` caps disk.
- **Files that are not text in a workflow's folder.** A JAR or a model sits next
  to the scripts (`PUT /workflows/files/{path}`, streamed) and travels with
  publish and install. Up to 100 MB a file, 500 MB a workflow (`[workflows]
  max_file_mb`, `max_files_mb`; 413 over). On a host the bytes are in the object
  store by hash.
- **A terminal in a commands step** opens a shell in its environment with the
  last test's `$CIVEX_IN` (local only, `/terminal/step`).
- **A CSV a step gives keeps its types**, and Save as records converts text cells
  to the field's type; a skipped row is always warned about ("11 rows not saved: ...").
- **Records above and beneath.** `children:` stages the child records (and
  chosen files) beneath each run record in `$CIVEX_CHILDREN`, at most 10,000;
  `context:`, `lookup:` and `group_by:` give a step an ancestor's field or a file
  from another collection; `files:` names the file fields a step is given.
- **Built-in steps.** Files, Table, Value from the file name, Save as records,
  Set fields and Apply changes. Table splits on several separators
  (`delimiters`, `merge_delimiters`); Save as records takes `optional_columns`
  and `value_maps`. `GET /steps` lists them.
- **Artifacts.** `civex artifact upload|get|list` keeps files with a run,
  downloadable as a zip (`GET /jobs/{id}/artifacts`; `HostArtifact` for hosts).

### Workflows: building and testing

- **One page for a workflow.** `/workflows/{name}` has tabs Steps · Runs ·
  Settings, with Start and each step as subpages; Save and Discard appear once
  something changed, and the YAML is "See as text". `/workflows/{name}/edit…`
  redirects.
- **Build and Test, side by side.** Build on the left, where a step's settings,
  code and result open beside the pipeline; a Test pane on the right ("Test run ·
  nothing is saved") with the record to test on, **Test**, what it would do
  ("Would create 3 Calls", each value now and after, files added or removed;
  capped at 50 records and 100 values) and the open step's output and log. Each
  card can run up to itself. Below 1280 px the two stack.
- **Choose a step's kind as you add it, anywhere.** "Add a step", and a "+"
  between steps, open a searchable list (Code file, Apply changes, your step
  folders, the built-ins); the step is made of that kind and wired on its own.
- **Fields are chosen, not typed**, in built-in steps: a setting that names a
  field lists the fields of the workflow's kind, by label.
- **A test as it goes.** Each card says Waiting, Waiting for a runner…,
  Preparing…, Testing… with its time, then ✓ or ✗, and the pane shows the last
  lines printed so far.
- **A step's inputs are slots** ("contour: [ table from Read CSV · 139 rows ▾ ]")
  chosen from a menu of what is available, and a strip between two cards shows
  what the upper step gave, with a preview.
- **Test on a made-up record.** "Make one up…" opens the record form in the Test
  pane; the record is made inside the test and kept nowhere. It needs your own
  right to add that kind of record, not the workflow's.
- **A workflow started with files can be tested**: the files are added once and
  given to every test (on a host, stored first with `PUT /files/batch` and named
  in `POST /workflows/trials`).
- **Values asked for at start.** `inputs:` can declare values with a default
  (`cutoff: {type: value, default: 40}`), read as `__input__.cutoff`; Run and Test
  ask for them, and the API takes them as `values`.
- **The workflows list says what starts each one, in words** ("When a
  Selection's Contour File changes"), and each workflow's last run.
- **Errors are said in words**, never a bare "HTTP 422"; a problem in one step is
  shown on its card with a link to fix it.
- **Leaving the workflow page with unsaved changes asks first** ("Leave
  without saving?"), as does closing or reloading the tab.
- `civex workflow try` and `civex workflow run --sample N --dry-run` try a
  workflow on records and keep nothing.

### Workflows: running and undoing

- **Start a workflow when another finishes.** Under Starts when, tick "When
  another workflow finishes", choose it, and whether only if it succeeded or
  either way. It runs on the records the other ran on and those it created or
  updated, keeping only those of its own kind (after a success, those that
  didn't fail); with none left, it doesn't start. In YAML: `triggers: {workflow_finished: {workflow: <name>, when:
  succeeded|finished}}`. A chain never runs the same workflow twice. On this
  computer the follower starts as soon as the run ends; a host starts its own.
  For hosts: `WorkflowFinishedTrigger`, `Triggers.workflow_finished`.
- **Only for records where …** Tick it under Starts when to hold every start
  that happens by itself (a record added or changed, a schedule, another
  workflow finishing) to a filter; records that don't match are skipped. Run by
  hand runs on what you chose. In YAML: `triggers: {where: <filter>}`. For
  hosts: `civex.workflows.host.passing(project, definition, record_ids)`,
  already applied by `match_triggers` and `enqueue_scheduled`.
- **Run from the records list starts at once.** Picking a workflow for the
  selected records (or "select all N matching", up to 100,000) starts it; a
  `batch` workflow gets runs of up to 10,000 records. A bar above the records
  shows each run you started (state, "37 of 120 records", failures, Stop). For
  hosts: optional `HostRun` `stage`, `mine`, `failed`, `chunks_done`,
  `chunks_total`.
- **One run page**, here or on a host: who started it, how long it took, each
  step with its log, what it was given and gave, failures first, and what the
  run changed with before and after. Stop, Run again, Run again on failed, Run
  fresh. `GET /runs/{id}` carries `failed_at: {step_id, file, line}`. For hosts:
  `HostStep.log`, `HostStep.notes`, `HostWarning`.
- **Undo a workflow run, and undo everything after a point.** Undo on the run
  page says what it would put back, then undoes the whole run as one undoable
  event, on a host too (`GET/POST /runs/{id}/undo`); it does not start the
  workflow again. **Undo after** on an Activity line rolls the project back to
  that moment (`GET/POST /audit/revert-after`); one stopped half way keeps what
  was done.
- **Logs are short**: plain lines, repeats written once with "×N", a failed
  commands step ending with the file and line it stopped at.
- **Upload to host, per file field.** A `file` or `file_list` field can be set
  not to upload (`restrictions: {upload_to_host: false}`): devices keep its bytes
  and it shows as **Kept on devices**; a step on a host that needs it skips that
  record with a warning.

### Workflows on a host

- **A host can make runs itself** (`Project.hosted_runs`: `submit`, `list_runs`,
  `get_run`, optional `cancel`, `rerun`). `civex.workflows.host` is the one module
  a host calls: definitions, what a change starts, when a schedule is due,
  `run_pending`, `try_for_host`, `serve_find`.
- **A host tests workflows on its own runner** (`TriesWorkflows`:
  `POST /workflows/trials`, `GET`/`DELETE /workflows/trials/{id}`), with the
  same results and live step state as a test on a machine.
- **Files chosen when a workflow is run reach a host's run.** The Run dialog
  stores them first and starts the run naming them, as a test does: a host's
  `POST /workflows/{name}/run` takes `inputs` (files stored with
  `PUT /files/batch`, by input name), and answers a run sent with the files
  themselves with how to send them.
- **A workflow a host has stopped says so** ("Stopped after 5 failures · Start
  again"; `StopsWorkflows`, `POST /workflows/{stem}/start-again`).
- **A host with no project folder keeps workflows in the library** (feature
  `workflow_library`): save, switch on or off, delete and edit in the app.
- **Safer to share.** An image must be a plain reference, outputs cannot leave
  `out/`, and a host with no step runner refuses program steps. With the
  `host_rights` feature the Start card says a run uses the repository owner's
  rights.
- **What a workflow needs** (`needs`: capabilities, network, secrets, resources),
  `schedule` triggers (cron, UTC) and `batch: true`.

### Sync and files

- **Copying a project is much faster to start.** Earlier history is read from the
  host when you look (`GET /audit/earlier`), not downloaded, and files start as
  soon as the copy is done.
- **Files come down in packs and in ranges**: up to 100 small files in one answer,
  files of 32 MB or more in 16 MB ranges, up to six at once, with a total that
  follows the records as they arrive. At most about 48 MB is held in memory.
- **Sending files keeps the line full**, in a fixed memory budget (128 MiB, or
  64 MiB under 8 GB of RAM; `CIVEX_SYNC_MEMORY_MB`).
- **A sync with many unsent changes starts sending at once** and says what it is
  doing, in the app and in `civex sync`.
- **A host with files in a bucket keeps one S3 client** per setting and
  credentials, not one per request.

### App and tools

- **Links open in a new tab.** Navigation (sidebar, tabs, breadcrumbs, menus,
  lists) is made of real links, so right-click, middle-click and Ctrl-click
  work.
- **One progress bar per action.** Restoring, deleting, moving and changing many
  records shows one bar that fills once, with a mark at each checkpoint, and
  never goes back. For hosts: `overall` and `stages` on
  `GET /file-access/progress/{id}` (additive).
- **Long deletes, restores and moves can be stopped** and keep what is done;
  whole trees at a time, so another device never sees one half done.
- **"Who can edit" opens the host's people page** for that collection.
- **Health page and `civex doctor --repair`**: one check of the install, the
  database, dangling references and drives; Repair backs the database up first.

### Fixes

- Switching project in the desktop app no longer shows the previous project's
  sync.
- A step run in a container sees its `$CIVEX_IN` folder; a run's log no longer
  begins with the workflow definition.
- A scheduled run can be about the records a schedule selects, or about none.
- A lookup matches exactly one record; groups write to their own folders and
  share one time budget; a server drain and a device drain take only their own
  workflows' runs.

## v2.3.4 — faster copies, spreadsheet import, held-back releases (2026-11-27)

- **A host can read which files a release it is holding back cites.** Who may make releases (the permission that publishes or discards one) can now plan a held-back release's files (`POST /releases/{name}/files/plan`, `ReleaseService.file_plan`): `total` files cited, `available` present, `missing.files` not here, as the release froze them (later edits to records do not change it). A host waiting for files to arrive can use it before publishing. Everyone else still gets 404 for a held-back release; downloads, the zip, the export, the bundle and the citation still need it published (422).

- **Sync: an action sent again after only some of it was answered no longer fails.** When a host settles an action (a record deleted with everything beneath it) of which some entries already have a stored answer (a lost answer or a timeout), those are answered again as before; the rest is applied only if what was answered went in; if it was refused or kept, the rest is answered the same way, so an action is never half done. The second answer no longer collides with the first (a `UNIQUE constraint failed` error that left the push stuck).
- **Sync: pushed deletes of whole trees are applied in bulk.** A host applying a push of deleted record trees (a record with everything beneath it, one action per tree) now writes each tree with the same bulk statements as single deletes, instead of settling every entry on its own (about 10 statements each): about 9x faster in-process (306 to 2,700-3,300 entries per second on SQLite). Answers, history entries (one action per tree, in the order sent) and the resulting records are unchanged; a tree with a record the device never saw beneath it (checked again when it is written, so one added meanwhile counts), or anything else in doubt, is still settled whole as before.
- **`civex sync fetch` no longer says "Every file is here" when files are not on the computer.** Under the default of fetching a file when it is opened, it now says how many files are on this computer and how many are not, and how to keep them here (`civex sync keep <collection>` or `civex sync files all`, then `civex sync fetch`). A host's message says "Every file the server has is here" only when that is so.
- **Connect from the app on a computer that already joined that address for another project.** Whether to ask to be approved is now decided by asking the authority whether this project's own device is known there (not by whether the computer once joined that address), so a second project, or a revoked device, gets the code to approve instead of "This computer hasn't joined that server". The app and the CLI follow the same rule. A host answering 401, 403 or 404 to a request to join (a private project answers like a missing one) now says the project wasn't found or is private and to sign in or use an invite, instead of "not a civex sync server".
- **Sync: deletes already made by someone else are not counted as the computer's own.** When a computer pushes deletes of records that were already deleted on the server, the server's answer says so (`already_done`, kept with the change so a resend gets the same answer), and the computer keeps that flag on its history row. History then counts only the deletes that were its own (12,250 of 20,000) and adds "7,750 already deleted on the server by <who>" (the latest delete of that record since it was last restored; "from another of your devices" when it was the same person), on the computer and on the server's own history alike. History events carry `already_done` (`count`, `by`, `own`, `own_devices`). Only a plain delete is flagged, never one of an action's entries, and the server still writes the second delete down, so undoing the computer's change leaves those records deleted.
- **Discard a release that was never published.** A host can now hold a release back as it is made (`publish=False` on `POST /releases`): it is frozen exactly as it was then, but can't be cited, downloaded or copied (answered 422) until `POST /releases/{name}/publish`. While held back, `POST /releases/{name}/discard` removes it as if it had not been made: its name is free again, it stops owning its files and bundle (clean-up removes what nothing else uses) and history records the delete. A release that was published (or is withdrawn or yanked) is refused with 409 and is yanked as before. A held-back release is not seen by callers who may not make releases, can be neither withdrawn nor yanked (409: discard it), and gives out no files, manifest or citation. Publish and discard take the release's row lock, so racing each other, one wins and the other fails cleanly. Releases carry `published_at`; those made before this change count as published. Needs the same permission as making a release.
- **Sync: deletes already made by someone else are shown as theirs.** When a computer pushes deletes of records that another change had already deleted on the server, the server's answer now says so, and the computer's history counts only the deletes that were its own (for example 12,250 of 20,000) and notes "7,750 already deleted by <who> on the server", instead of listing all of them as its own synced change next to the other person's. The server still writes the second delete down, so undoing the computer's change leaves what the other person deleted; a resent change gets the same answer. History events carry `already_done` (`count`, `by`); push answers carry `already_done` for such a delete.
- **Bucket credentials from named environment variables.** `[store.s3]` (and `S3Config`) can name the environment variables that hold the keys: `access_key_env`, `secret_key_env` and optionally `session_token_env` (the names, never the keys). They take precedence over `profile`; a named variable that is unset or empty is a configuration error rather than a fall back to another source. A host can hold several buckets with different credentials in one process, since civex only reads the variables and never writes to the environment. Buckets with different variable names are no longer treated as one account for server-side copies.
- **Limits on spreadsheets brought in.** The import wizard now refuses, naming the limit and before parsing, a file over 50 MB, an old-format .xls over 10 MB, an Excel file that unpacks past 200 MB or is packed over 100 times tighter than a real one (as a whole or in any part; judged by the file's contents, not its name), a cell over 32,767 characters, and a sheet with over 1,000,000 rows or 1,000 columns (`[import]` in `config.toml`: `max_file_mb`, `max_xls_mb`, `max_unpacked_mb`, `max_ratio`, `max_rows`, `max_columns`). Excel files are streamed rather than loaded whole, and a large file is passed over once and then read part by part, instead of from its first row for every part. The read-through copies are kept in a folder capped at 2 GB; with more large imports at once than fit, copies are made again (correct, slower). What is brought in is unchanged.
- **Typed confirmation only for large deletes.** Deleting records in bulk now asks for the confirmation to be typed only when the delete is large (over 25 records in all, counting everything beneath the chosen ones); smaller deletes get a plain confirm, and can be undone from Recently Deleted as before. The host decides: new `POST /records/delete-preview` takes the same selection as the other bulk actions and answers how many records would go, how many of them only because they sit beneath a chosen one, and `confirm` (`plain` or `type`).
- **Faster restores into a host.** Records restored together with what was deleted with them (a record and its children, one action) are now written in bulk like single restores, instead of one record at a time: about 25 times faster on a 3,000-record test (4,000 against 160 records a second). Answers, history and conflicts are unchanged; an action with any record that cannot go in bulk is settled whole as before.
- **App wording: "project", not "repository".** The web app's Connect page and sync settings now say "project" where they said "repo" or "repository". Text only; addresses, API paths and keys are unchanged.
- **Connect to a host from the app.** A new `/connect?url=` page joins a
  project to a repository on a host: paste its address (the page's own address
  or its `/data` sync address), and it says first what will happen (an empty
  project becomes a copy; one with data can only fill an empty repo), opens the
  host's approval page with the code filled in, carries on by itself once it is
  approved, shows the copy, and lands on Home. Reached from Home on an empty
  project, the Ctrl+K palette and Settings -> Sync. `GET /api/remote` and
  `POST /api/remote/connect` now return the approval page's `verify_url`,
  kept only when it is an http(s) page on the authority's own origin (also in
  the CLI); `GET /api/remote` says when a refusal means no access, and
  `GET /api/remote/known` whether this computer joined an address before.

- **Two people deleting the same records no longer double-count.** When a
  push and another person's bulk delete (or two bulk deletes) hit the same
  records at once, both wrote a delete in history, so undoing one batch also
  brought back records the other had deleted. A delete or restore now puts in
  history only the records its own write changed (the second is a no-op for
  records already deleted or restored), so undoing a batch restores exactly
  what that batch deleted. Undoing a delete (a batch or one entry) also leaves a
  record another change deleted too, as "Deleted again by another change". A pushed delete of a record
  already deleted by another change is written down too (the record is not
  changed); a resend of the same change is not.
  PostgreSQL and SQLite.

- **Sync: copying a project onto a new computer is much faster.** The copy
  read the project 200 records per request, one request after another, and
  wrote each record on its own. Now an authority that says it cuts snapshot
  pages by size (capability `snapshot_pages`, no protocol change; older
  authorities and devices are served as before) sends up to 8 MB per page, the
  next page is read while the current one is written, and a page of records is
  written in a few statements instead of one by one. A new migration adds an
  index on `records (created_at, id)`, the order a copy is read in, so reading
  page after page no longer re-sorts what is left (a plain `CREATE INDEX`: it
  blocks writes to `records` while it builds, so on a large project run the
  migration at a quiet time). A copy cut short is still finished by copying
  again. The authority reads a page in chunks and stops at the byte budget, so
  a request never holds more than that, however wide the records; a device
  whose big-page request is refused by an older authority asks for 200 from
  then on.
- **Sync: a blank copy only downloads.** A computer that copies a project owes
  the server only files it stored itself; files that came with the records it
  pulled were counted as owed, so the copy flipped between "Copying the
  project" and "Sending files to the server" (really asking about files it
  never had) and blamed the computer for files the server lacks. They are now
  never sent or asked about. Files the server doesn't hold are reported apart:
  `files_arriving` (a record citing them changed within `sync.arriving_hours`:
  the device that added them may still be uploading) and `files_missing`
  (after that), neither this computer's to send. The status also carries
  `files_not_here`, what keeping every file would download.
- **Sync: a new copy fetches files when they are opened.** A project made by
  joining an authority sets `sync.download_files` to `opened`; existing
  projects, and settings that don't name it, keep `all`; choosing `all` still downloads every
  file in the background.
- **Sync: file download progress counts the whole run.** The bytes and speed
  shown while downloading restarted with each pass of the run, so a finished
  download could show a few kilobytes beside hundreds of files.
- **Files: a release plan counts the files the store lacks.**
  `POST /releases/{name}/files/plan` carries `missing: {files, bytes}`, the
  files neither reachable here nor fetchable from a server.
- **Sync: a computer that downloads files when opened looks at the server once
  the copy is done.** It asks which cited files the server holds (a page at a
  time, later only for newly cited ones), so files the server lacks are counted
  as arriving or missing and not offered for download. An export of a project
  bundle fetches the files it lacks from the server first, and reports those the
  server hasn't got either (`files_not_on_server`).
- **Files: a release's files can be listed.** The file inventory
  (`FileAccessService.listing`) failed on a release's frozen records; it now
  lists them, by where each file is.
- **Files: a file past the arriving window is "Missing"** in the app on a host;
  "not uploaded yet" is said only while a file is still arriving.
- **Sync: failed joins are counted per project.** The limit on failed joins and
  sign-ins was one per process, keyed by caller address alone, so on a host
  serving many projects junk joins on one made joins on another answer 429
  (and callers behind one proxy address locked out every project). It is now
  counted per project and caller; the limit is unchanged.
- **Sync: a device's push bookkeeping is written in bulk.** After a push the
  device recorded each answer (and, when its own changes came back in the feed,
  each number) with a read and a write per change; it now writes them together.
  Same values recorded, same order of effects; a 70k-record bulk delete pushes
  about 35% faster end to end.
- **Sync: a change already true is dropped, not written again.** A pushed delete
  of a record already deleted on the authority, a restore of one already live,
  or an edit or move that leaves a live record as it is, is acknowledged and
  writes nothing (no second history entry, no settling entry), and a run of
  deletes or restores that overlaps what is already done stays one bulk write of
  the rest.
- **Sync: a record that breaks a data rule is taken in and flagged.** A required
  field left empty, or a value outside its field's restrictions (min/max,
  choices, length, date range or precision), no longer refuses a pushed record:
  it goes in as sent and the answer carries an `unfit` item per field (a new
  conflict kind, code `data`). The authority's rules decide, so data saved
  under older rules can arrive flagged. Still refused: a value of the wrong kind
  (a list in a text field, a malformed date), a taken unique key, a missing
  reference, and, for now, file (`accept`, `max_size`) and geo restrictions. The
  pusher's item clears when the copy is level with the authority and the record
  no longer breaks the rule (fixed, deleted or the rule relaxed elsewhere).
the git tag (resolved via setuptools-scm into `civex.__version__`); this
file is release notes, not a second place to track the number.

Within a release, put breaking or migration-relevant changes under their
own `### Breaking` heading first — schema/DB migration changes (see
PRODUCTION_READINESS.md item 1) always belong there, even when handled
automatically, since that's what someone upgrading needs to scan for.

v0.0.1 through v1.0.3 were tagged and released without this discipline in
place. Rather than leave the changelog's most recent entry frozen at
v0.0.3 while nineteen undocumented tags shipped past it on PyPI, v1.0.4
below is a single retroactively-written entry consolidating everything
that shipped across that whole range — not nineteen fabricated
per-tag entries reconstructed after the fact. Discipline applies starting
from the next tag forward.

- **Import a spreadsheet in the app.** The records list's New menu has "Import
  spreadsheet": choose a CSV, TSV or Excel file (it is sent from the browser, so
  it works embedded in a host), say which column goes in which field (a new kind
  of record gets a field for each heading, with a type guessed from the first rows
  that can be changed), and see what will happen before anything is saved: how
  many records are added, changed or not saved, and why each row that won't work
  won't. Importing again can update the records already there by a column, leave
  them, or add new ones. A large file is read and saved in parts with progress,
  and the whole import is one event in History. New endpoints `POST
  /api/import/inspect` and `POST /api/import/run` (`check` saves nothing and gives
  the counts the save will give). There is no second import engine: it runs the
  Table and Save-as-records steps, which gained what it needed: Table reads a part
  of a file (`skip_rows`, `max_rows`, `only_columns`) and every cell as written
  (`as_text`, so `007` stays `007`), and Save-as-records matches a table's rows
  with one question per few hundred rows instead of one per row, saves rows at the
  top of a collection (no record to run on), converts each cell to its field's
  type naming the rows it can't (`as_written`), and counts the keys of earlier rows
  so a file saved in parts repeats nothing (`earlier`, `first_row`). Saving many
  records in one run no longer slows with every record (the run's list of touched
  records was searched from the start each time).

## v2.3.3 — bulk delete and restore over sync, files on a host (2026-11-26)

### Changed

- **Files on a host have no drives.** Where a host offers accounts and no drives,
  the Files tab, a record's files and exports show no drive, volume or storage
  location, and no way to change a drive, free up space or manage folders. A
  file that isn't there yet says it will appear when the device that added it
  next syncs (naming the device when known); one
  that can't be reached right now says "Temporarily unavailable. Try again
  shortly." Moving files between drives (`/file-access/gather`, a release's
  `files/gather`) answers 501 where there are no drives. Desktop and self-hosted
  projects are unchanged.

### Fixed

- **Sync: failed joins are counted per project and caller.** On a host with many
  projects, failed joins on one project no longer lock the same caller out of
  the others, and behind a proxy one address no longer locks out every project.
  Limits are unchanged.

- **Sync: deleting several records that have children in one call no longer
  half-applies.** A delete (or exact restore) of two or more trees logged its
  entries level by level, so the authority settled each parent alone, refused
  it for the child sent with it (`conflict`: something added beneath it), and
  left the parents live. Each tree's entries are now logged together, and a
  device sending a log made level by level (its own, from before) keeps every
  tree whole within one request, and the authority gathers a push's entries
  of one action that arrive apart. A 2.3.x device that already splits a tree
  across separate requests is not fixed on the server: update it.

- **Sync: a pushed bulk delete or restore of records is written in bulk.** A run
  of single-record deletes (or restores), as a bulk action on a device sends
  them (each with its `op` and `batch`), is checked together (what is held,
  children, hidden referrers, data rules and keys on a restore, permissions) and
  written with one UPDATE per stamp, one numbering, and one insert each for
  history (with its batch) and answers. Anything not certain (not here, already
  deleted, edited on the server, a record beneath it, a clash) is settled one at
  a time as before, with the same answers and rows. Settling a record's delete
  or restore no longer discards everything the push holds. Measured on
  PostgreSQL, authority only, about 0.3-0.4 ms per record instead of 17-19 ms.
- **Sync: a device applies a bulk delete, restore or edit from the feed as a set.**
  A pulled page's runs of like record changes (deletes, restores, makes, edits)
  are written in a few statements for the run (one history insert, one
  `UPDATE ... IN` per stamp for deletes, one read of the records) instead of
  six to eight per change; a change that is not plain (held, ours, repeated,
  moving a record, arriving) goes one at a time in its place. Results, holds
  and conflicts are unchanged. `benchmarks/bench_bulk_pull.py` measures it.
- **Sync: a refused schema or field change is kept and marked, not put back.**
  When the authority's data or structure refuses a schema or field change (code
  `data`), it answers `rejected`, writes nothing to the feed, and refuses the
  whole action it was part of. The device keeps its version until the person
  sends it again or discards it (which takes the server's version). No protocol
  bump: an older device given `rejected` for a structure change keeps its
  version but does not hold the server's later changes to it, by design.
- **Store-to-store file copy for hosts.** `civex.context.copy_objects(source,
  destination, shas, on_progress=, commit=)` copies content-addressed files
  between two stores from `make_store` and returns a `CopyResult` (`copied`,
  `skipped`, `absent`, `bytes_copied`, `methods`). Drive to drive hard-links
  on one filesystem, else copies; bucket to bucket on the same endpoint,
  profile and region is a server-side `copy_object` (`upload_part_copy` past
  5 GiB); anything else streams with no temp file (multipart from the ranged
  reader into a bucket). Shas are validated, files the destination holds are
  skipped, a source whose bytes don't match its name is refused, and the
  destination's inventory is written as a put writes it.
  `ReleaseService.write_copy` takes an optional `on_progress(done, total)` in
  bytes.

- **Structure changes need unrestricted read; collection delete checks hidden
  referrers.** `Permissions` now drops `change_structure` whenever read is
  limited to some collections (kind create/rename/templates, field add/update/
  restore/delete, collection create/rename/restore), so the services, the data
  API and a sync push (`refuses`) all meet one rule. Deleting a field also needs
  `delete` (`action_for`, the service and a push). Deleting a global collection
  (or making it local) is refused while records the caller cannot see point
  into it. A push follows the same rules: a record delete or purge with hidden referrers, and a collection delete or global-to-local change with any live referrers (one shared rule, `RecordService.collection_referrer_block`), is refused. An explicit `release` grant is withheld from restricted readers too. Documented that revoking a
  device or narrowing access never wipes what it already synced.

- **Files still being uploaded show as "Uploading", not "missing".** On an
  authority, a file not here is `arriving` (record location state, `arriving`
  in the Files tab's places, and not a `missing_file` in the data check) for
  `[sync] arriving_hours` (default 24, 0 = no allowance) after a device sent a
  change that was taken (applied or merged, never refused) and that added or
  changed that very file on that record. An unrelated edit, or a refused
  change, does not start the wait; after it, or once the file is uploaded, it
  is as before. One batched lookup per page of records, only when one cites a
  file not here. The push path does no extra work beyond one more index on
  `sync_ops` (migration `a4e9c2b7d6f1`). Building it blocks writes to
  `sync_ops` while it runs, which on an authority with a very large change
  history can take a while: run the upgrade when pushes are quiet.
- **Records created and then deleted before their first upload no longer slow a
  push 15-fold.** The authority took a record that arrives already deleted one
  at a time (about 9 ms each); it now writes it in bulk with the rest of its
  run, as it does a live one, to the same rows (a deleted record holds no
  unique key and its references are not asked about, as before). The client
  still sends such records as they are: they are in the trash, and the server's
  copy is what lets another device restore them and see their history.
- **Checking that records still differ on a uniqueness key is a query that
  stops at the first duplicate, and runs only when it can have changed.** It no
  longer reads every record of the schema into memory under the push lock, and
  a schema change that does not touch its keys (a label, a description) skips
  it. The answers are the same.

## v2.3.2 — bundle import fix (2026-11-25)

### Fixed

- Importing a bundle no longer fails with "from_filename: there is no field '…'" when a field's `from_filename` rule reads a file field listed after it. The rule is now set once every field exists, as `filename_template` already was. This also fixes copying a hub release.

## v2.3.1 — release screens left to the host (2026-11-24)

- **civex no longer has a release wizard.** The "New release" page and button
  are gone from the app (they appeared only on a host, where the host's gate
  refused the final request). The read-only views (list, a release, compare,
  downloads) and the whole engine and API stay.
- **`onRelease` embed option.** In the records list, "Release these…" now hands
  the selection to the host: `mount(el, { onRelease(scope) {...} })`, where
  `scope` is the JSON of `ReleaseScopeRequest` (`{ records: [...] }` or
  `{ query: {...} }`). Without a handler the item is not shown.
- **A scope on the allowed surface.** `ReleaseScope` now lives in
  `civex.domain.release` (still importable from `civex.services.release_service`),
  and `ReleaseScopeRequest` in `civex.server.models`, so a host can build a scope
  and call `release_svc.create` / `plan` without importing `civex.services`.
- **Records by when they were added.** Every record query (listing, counts,
  exports, release scopes and plans) takes `created_after` / `created_before`
  (ISO 8601, naive means UTC; after is inclusive, before exclusive). A stored
  release scope keeps them as ISO strings. Selecting by kind already worked
  (`schema` / `schema_name`).

## v2.3.0 — upload speed, hub-only releases, embeddable data views, sync fixes (2026-11-24)

#### Breaking

- **Releases are hub-only and never synced. Sync protocol 6.** A release is
  published on a host (a civex hub), not made on a personal device, so it no
  longer travels. A host that wants releases turns on the new `RELEASES`
  feature (off by default; not in `LOCAL_FEATURES`). Every `/releases` route
  (making, correcting, withdrawing, yanking, listing, reading, comparing, the
  files, the bundle) and the app's Releases pages are gated by it: with it off
  they answer **404** (a project on a host that mounts the router without the
  feature answers 501), and the app hides them.
  - **Sync:** the authority never feeds or snapshots a release, hello counts
    leave them out, and a push of one is refused (`rejected`, code
    `not_synced`, "Releases are published on a civex hub"); a protocol 3-5 peer
    that sends one is refused the same way and one that asks for
    `/snapshot/release` gets an empty page. A device no longer sends releases or
    counts them as unsent, and release-owned `file_references` are not files it
    sends or fetches (they stay on the host that made them, so clean-up still
    keeps them). Update the authority first. Releases already held by an
    authority keep working there (REST); they are just not fed.
  - **Desktop:** the whole `civex release` command group is gone (it only
    says "Releases are published on a civex hub"), as are the app's release pages
    and the explorer's "Release these...". **Releases an older civex made on a
    computer are no longer listed, verified, cited, compared or exported there**
    (their rows and bundles are left in the project, untouched; nothing converts
    them). Take a hub's release with `civex clone <repo-url> --release NAME`.
  - **A new `RELEASE` permission** replaces `change_structure` for making,
    correcting, withdrawing and yanking. A host that says nothing about it gets
    it wherever `change_structure` goes (roles behave as before); granting it
    alone allows releasing without editing the structure, and `lacking` it
    takes it away alone. `GET /releases/{name}/bundle` now answers 200 with one
    bundle that includes the release's files (it was a redirect to a bundle of
    records only).
- **No migration.** Nothing is converted: existing release rows, their
  bundles and file ownership are untouched.

#### Added

- **`civex clone <repo-url> --release NAME`** downloads a hub's release bundle
  (records and files, streamed to disk in chunks) and reads it into a **new**
  project that follows nothing. It starts read-only (`[project] read_only` in
  config.toml; `--writable` to allow changes); `--token` (or `CIVEX_TOKEN`)
  authorises a private repository. Workflows and plugins in the bundle are not
  installed. Over plain HTTPS it is the same as downloading the bundle and
  running `civex bundle import`.

#### Added (bulk file upload)

- **Small files go many to a request.** Files under 8 MiB are sent in packs of
  about 32 MiB or 100 files (`PACK_BYTES`, `PACK_FILES`), four packs at a time,
  to `POST /sync/v1/files/pack` (capability `file_packs`, no protocol bump). The
  authority reads the body as it arrives (never whole in memory), hashes and
  stores each file, and answers per file, so one that fails (hash mismatch, a
  full drive) keeps the rest: the sender confirms exactly what was answered
  stored. A pack is one HTTP request. An authority without the capability is
  sent one file per request as before. Over SQLite the authority commits before
  each wait for bytes (one writer); elsewhere every 25 files; a pack records its
  files in the inventory in one statement.
- **Big files go in parallel parts.** A file over two parts (32 MiB) is read once
  and sent in 16 MiB parts, four at a time, at most four parts in memory. In a
  bucket (`direct_files`) those are S3 multipart parts (files over 32 MiB now go
  multipart instead of one PUT; before, up to 5 GiB went as one stream). On an
  authority with files on drives the same shape is `POST /files/{sha}/parts`,
  `PUT /files/{sha}/parts/{n}`, `POST /files/{sha}/parts/complete` (capability
  `file_parts`): parts are written in place, an interrupted upload is picked up
  by asking which parts are held and sending only the rest, and the whole is
  hashed once at the end. A big file is never packed or mixed with others.
  A 429 or 402 on any of these still stops the pass and backs off.
- `benchmarks/bench_bulk_files.py` times a many-small or few-huge upload to an
  authority in its own process, files on a drive or in a bucket.

#### Changed (bulk file upload)

- Where `direct_files` is on, small files are not packed: a pack streams bytes
  through the authority, and direct is what keeps them off it. They go one
  presigned upload each, four at a time, as before; only big files change
  (multipart, in parallel).
- The authority commits a streamed file (`PUT /files/{sha}`) before answering,
  so a write lock is not held while the next upload is read (on SQLite parallel
  uploads could stall until their timeout).

#### Changed (one client transport)

- **Every call to an authority goes through one HTTP client**
  (`services/http_wire.py`): connect/join, device sign-in, sync, files, packs,
  parts, storage URLs, the library and `clone --release`. It keeps one
  keep-alive connection per thread and host (a pass no longer pays TCP and TLS
  for every request), sends `Accept-Encoding: gzip` on JSON calls, and never
  takes the session to another host on a redirect or gzips file bytes.
  A push body is gzipped only when the server's `hello` lists the new
  capability `gzip_requests`; older servers get plain JSON as before.
- **One status table.** 429 and 503 wait what `Retry-After` says (seconds or a
  date, capped at 120 s, +-25% jitter) and send the same request again inside
  the pass, a bounded number of times; network errors, timeouts and other 5xx
  back off exponentially with jitter. 402 and 413 are refused at once with a
  message ("this change is too big to send in one go"). A call that still
  fails carries `SyncError.retry_after`, which the background worker waits on.
- **Timeouts by call type:** pushes 120 s (`CLIENT_PUSH_TIMEOUT_SECONDS`),
  other JSON calls 60 s, uploads 120 s, finishing a big file 600 s.
- The background worker jitters the poll interval, the sync interval and its
  failure back-off, so devices that failed together do not retry together.
- **Pushes are batched by bytes as well as entries** (about 2 MiB serialized,
  never splitting an action; an oversized action goes alone), and a push that
  the server answered short now carries on with the rest in the same pass
  (stopping when an answer settles nothing).

- Review fixes: the client honours the system and environment proxies
  (`HTTPS_PROXY`, `NO_PROXY`, ...; a CONNECT tunnel for https) including for
  `clone --release`; a call that is not safe to repeat (join, device sign-in
  start, finishing a big file, publishing) is resent only on 429/503 or when
  it never went out, and says so when its answer was lost; connections are
  pooled across threads (at most 8 idle per host), released when a download is
  closed and closed when a sync pass ends, so big uploads leave no sockets.
- **Clone/connect without an invite signs in in the browser even when this
  computer joined that server for another project.** Each project is its own
  device, so the client now asks the server whether it knows this device
  instead of guessing from a per-machine record. Device refusals carry a
  machine-readable code (`not_a_device`, `clock_skew`, `bad_signature`) in an
  `X-Civex-Code` header; the message text is unchanged for older clients. A
  revoked device signs in again the same way; other refusals keep their messages.

#### Changes

- **A first upload that was interrupted always resumes.** A project whose
  history was all settled with another server set no changes aside for the
  upload, so nothing marked it unfinished: after the connect failed (or either
  side restarted) the next sync sent nothing and the new server kept only the
  part that had gone. `sync_meta.seed_open` (automatic migration) now records
  that an upload began and is cleared when it finishes; the next sync or
  connect finishes it, using the seed acks to skip what was answered. A sync
  also says so (`notice`) when the server is behind where this copy had followed
  it, instead of quietly sending nothing.
- **A first upload to a hub is much faster.**
  - A first upload (seed) that is interrupted or reconnects **resumes after what
    the authority already answered** instead of sending the whole project from
    the start: each answered batch is remembered (new table `seed_acks`, added
    by an automatic migration; cleared when the seed finishes) and left out
    next time.
  - Records go in batches of 250 (was 100); the authority takes at most 500.
  - Files: the slice's locations and sizes are looked up in one query; files up
    to 8 MiB (`sync_service.LARGE_FILE_BYTES`) go four at a time over HTTP and
    are confirmed and committed in groups (50 files or 2 s); a larger file is
    always sent alone, one at a time, and confirmed and committed as soon as it
    arrives. A failed upload still keeps the files of its group that arrived.
  - The Files page's list (`POST /api/file-access/files`) keeps an answer that
    took 0.3 s or more for 3 s, so the screen's refreshes while sync runs don't
    each recompute every file; any other `/file-access` call drops it.
  - `benchmarks/bench_first_upload.py` measures it on PostgreSQL.
- **An authority writes a pushed batch of new records in bulk.** A run of
  records made new (no parent, no uniqueness key, no references to other records)
  is validated against schemas and collections read once per run, then written
  with one statement each for the records (and their file and record
  references), the history rows, the answers kept and the feed numbers (one
  `head_seq` update), instead of about 11 statements per record. On PostgreSQL
  with 200k records already held, a seed batch of 250 went from about 7.0 ms to
  0.4 ms per record on the authority. The answers, the rows and the numbers are
  those of settling each change alone (tests compare the two); anything else (a
  refused or invalid change, a clash, an edit, a delete, a child record, one
  whose id or entry appears twice in the push) is settled one at a time as
  before, in the order sent. The first upload's client does one lookup of open
  refusals per batch rather than one per change (0.65 to 0.14 ms per record on
  PostgreSQL). `benchmarks/bench_bulk_push.py` measures both.
- **The bulk write takes records with a parent, references and uniqueness
  keys.** A record under a parent (stored, or made earlier in the same push), one
  citing other records, or one in a schema with a uniqueness key is written in
  bulk too. A push reads once, with one query, where every record it sits under
  or points at is, and, per collection and schema, which uniqueness keys nothing
  stored holds; records the push makes are added as it goes, so a child is judged
  with its parent there and two records sharing a key in one push are settled
  one at a time (the second is refused as before). Records the batch refuses, a
  parent that comes after its child, a parent in another collection and callers
  limited to some collections take the one-at-a-time path as before. Changes
  settled one at a time also use the schemas, collections and records read for
  the push instead of reading them again. Answers and rows are identical
  (`tests/sync/test_bulk_push.py`). `bench_bulk_push.py --shape parented` times
  the parent/child shape.

### Workflow steps (breaking)

#### Breaking

- **The built-in workflow steps are redesigned for people who don't program, and
  every step now has a version.** Eleven steps became five, in three groups
  ("Bring in", "Work out", "Save"), named in a workflow with their version:

  | New step | Replaces |
  |---|---|
  | `civex.files@1` (Files: chosen when run, a folder on this computer, or a field of the record) | `civex.load_file_list`; workflow `inputs: {x: {type: files}}` |
  | `civex.table@1` (Table: CSV, TSV or Excel from a Files step or a file field) | `civex.load_file` + `civex.parse_table` |
  | `civex.value_from_filename@1` | `civex.extract_from_filename` |
  | `civex.save_records@1` (Save as records: rows or files; `if_exists` update, skip or add_new) | `civex.rows_to_records`, `civex.upsert_records`, `civex.create_records_from_files`, `civex.match_files_to_records` |
  | `civex.set_fields@1` (Set fields on this record) | `civex.save_field`, `civex.save_fields` |

  `civex.get_field` is gone as a step: any setting of any step may be written
  `{from_field: name}` to take its value from a field of the record the workflow
  runs on. The old ids no longer run; an id without a version means version 0.
- **Workflow files are upgraded automatically.** When civex loads a workflow
  file written for the old steps (or a workflow is pasted, shared or saved), it
  rewrites it for the new ones: old steps are mapped one to one, `load_file` +
  `parse_table` merge into one Table step, and `inputs: {x: {type: files}}`
  becomes a Files step named `x` with the later steps rewired. The old file is
  kept beside it as `<name>.yaml.bak` (not a workflow, not synced) and the change
  is logged. Comments in the file are not kept in the rewrite (the backup has
  them). A workflow that can't be mapped by itself (a step of your own reading
  `load_file`'s file name, say) is left untouched and the error says which step
  to edit. A workflow naming a step version this civex doesn't know is refused
  ("needs a newer civex") rather than guessed at, since workflow files sync
  between computers. Future contract changes follow the same path: a new step
  version plus an upgrade function (`workflows/upgrades.py`), with golden tests
  per version (`tests/workflows/test_step_upgrades.py`).
- **Run-time files are asked for by a Files step.** A run's files are given under
  the step's id (`civex workflow run x --input <step id>=*.wav`; the run dialog
  and the API use the same name). The old workflow-level `inputs` of type `files`
  are upgraded into such a step; plain `value` inputs are unchanged.
- **Table reads commas, tabs or semicolons by itself** when no separator is
  given (the old Read a table step assumed commas).

#### Added

- **Read a folder on this computer.** A Files step set to a folder (or the run
  dialog's "choose a folder on this computer") reads the files from disk itself:
  nothing is uploaded, files whose content is already stored are skipped (by
  content hash) and the run shows its progress. It needs the new
  `server_path_import` feature, on for a computer's own civex and off on a host
  (a hub never reads host paths), and a built-in-only host function
  (`store_folder`) that no plugin gets from a permission action.
- **Table reads Excel (`.xlsx`) files**, and several files at once.
- The workflow builder offers the steps in their three groups, shows a step's
  settings only when they apply (the folder, once "A folder" is chosen) and lets
  a setting take its value from a field of the record.

### Sync server policies and fixes

#### Sync server policies (no protocol change)

Server-side only, or advertised in `hello`; older devices keep working.

- **One page budget for every paged read.** Feed, snapshot and history pages
  stop at 2 MiB of entry payload as well as at `limit` (now an "at most"), and
  `more`/`next` is decided in one place (`domain/sync_page.py`) as "the page
  stopped before the end". Only the rows of a page are loaded. An action is
  kept whole while it fits a page (up to 5,000 entries); one over the budget
  alone is cut and says `more: true`. Fixes the feed cutting an action of
  over ~400 entries and answering `more: false`.
- **One request-deadline policy on `/sync/v1`**, at router level so a host that
  mounts `api_routers` gets it: on PostgreSQL `SET LOCAL lock_timeout` (30 s)
  for the feed lock and numbering, and `statement_timeout` (15 s) for
  hello/feed/snapshot reads (never session-level; numbering a backlog is exempt
  from the statement timeout). A wait that runs out is `503` with
  `Retry-After` (`BusyError`), also on a docker-managed project. A push that
  has run for 10 s (`PUSH_BUDGET_SECONDS`) finishes its current action and
  answers for what it settled; the device sends the rest next.
- **One wire-encoding policy for JSON routes.** `push` accepts a
  `Content-Encoding: gzip` body, read after the caller is authenticated and
  inflated off the event loop up to 64 MiB (`CIVEX_SYNC_MAX_REQUEST_BYTES`;
  over it: `413` `{"code": "too_large"}`); every other route answers `415` to a
  compressed body. `hello` advertises `gzip_requests`. JSON answers over 1 KiB
  are gzipped for a caller that sends `Accept-Encoding: gzip`, except those of
  `push`, `join` and `device-login` (a host in front reads them). Files, packs,
  parts and downloads are never compressed.
- **File parts no longer race.** Beginning or finishing the parts of one file
  takes a per-file lock (a lock file on the volume naming its owner's process
  id and start time, valid across processes and on Windows; a stale one is
  taken over by one waiter at a time); two `begin`s never wipe each other's
  parts, `finish` is idempotent (the file already stored is success, not a
  507), and a part that lands after the file was stored is accepted. A part and
  a finish for the same file never overlap: whichever sees the other's marker
  backs off with a retryable 503 (`upload_busy`).

#### Other changes

- **File uploads work when civex is embedded in a host.** The browser uploads
  (a file on a record, files into a collection) are XHR so they can show
  progress, which skipped the host's sign-in and answered 401. A host now
  supplies request headers for them: `headers()` in the mount options
  (`embed.tsx`), or `window.__CIVEX_HEADERS__` on a page civex serves.

- **A file field's attachment list reads properly on a phone.** The file
  name now takes the row's width (cut with an ellipsis, full name on hover)
  and the size and remove button wrap beneath it instead of squeezing the name
  away; sizes use KB, MB or GB (55707.6 KB is now 54.4 MB); a file with no
  name shows its short hash.

- **A restore of a record the server once refused goes in as a restore.** A
  device remembered that a server had refused a record's create even after a
  later fill of a server (following another one, or filling the same one again)
  had sent the record and been taken. Every later edit or restore of it was then
  sent as a create of the record as it is: a restore made after pulling a
  delete from the server met that delete as an "edit" and was refused with the
  rest of its tree ("deleted on the server, and edited here", "part of one
  change that could not go in whole"), and the records went back to deleted.
  Filling a server now notes, on the refusals of what it took, that it was
  taken (new column `sync_conflicts.taken_at`, with an index on
  `sync_conflicts.entity_id`; how a person settled a refusal is left as it was,
  so letting one go can still be undone), and a refusal of the same thing by a
  server filled again after a reset says it is missing there again. Copies
  that already hold such stale refusals are not repaired (re-clone them).
  Also: following another server settles what was waiting for review as
  `followed` (it wrote "followed another server", longer than the
  column, so a device on PostgreSQL could not follow another server).
- **Undoing a bulk action is one step, however big, through one code path.**
  Restoring what a bulk delete took stopped at 5,000 records (and eight rounds
  of parents first): a delete of 69,574 records offered "Restore" and then
  brought back 5,000, "5,000 records in all". There is no cap now, and undo is
  no longer a path of its own: `RecordService.apply_changes` takes a set of
  record changes (delete, restore, put fields back), plans it in memory from
  the few columns it needs, writes it a chunk at a time (5,000 ids, 2,000
  history entries per statement, a fixed number of statements per chunk, never
  one per record) and records it with the new bulk history writer. Bulk
  delete, bulk edit's chunks, restore-all, a restore from Trash and the undo
  of any bulk action (`revert_batch`: now a bulk edit, a delete or a restore;
  the inverse change set is read from the batch's history) all use it, and the
  old per-kind paths (one-at-a-time reverts, the eight-pass loop, a history
  entry per `log_change`) are gone. What is left deleted is only what is
  genuinely held back (a collection, schema or record above it that is deleted
  and not coming back, or a clash of unique values) and is counted; unique
  keys are checked a chunk of records at a time instead of per record. The
  preview and the restore are the same computation, so the dialog's numbers
  are exactly what happens. An undo is one step and one batch in history; each
  tree it restores is its own action when sent, so one refused tree splits
  nothing else, and a preview runs the same checks as the undo (referrers,
  permissions, `force`). The History restore dialog shows the true
  count and a busy state. `GET /audit/restore-all` no longer has a `truncated`
  field. History entries go in with COPY on PostgreSQL (about 30k rows/s through the
  driver, against 5k/s before). Measured on PostgreSQL with 69,572 records:
  delete 10 s, undo preview 3.6 s, undo 8 s, redo 13.5 s.

- **Faster pushes to an authority.** A push of 100 changes ran about 17
  statements per change (20 for edits), all under the feed's lock; it now runs
  about 10 (13 for edits): what the push asks one change at a time (was it sent
  before, the record it names, the feed's row) is read once for the whole push,
  and the feed's counter comes back from the statement that raises it. Asking
  which of 1000 files the authority lacks (`missing_files`) was 1000 statements
  and is now 4. Same answers, order and audit; no change to the wire. Measured
  by `benchmarks/bench_push.py` (PostgreSQL: 1.37 s to 0.85 s for 100 new
  records, 535 ms to 37 ms for 1000 hashes).
- **Sending a large project's files shows one total from the start.** The
  total of the "files sent" bar used to grow, because each background pass
  only counted the files it had already asked the server about, and the
  server was asked about every file still owed, again, on every 20 s pass
  (tens of thousands of `files/missing` calls on a big first upload, all
  charged against the upload time). The total (files, and their bytes) is now
  one aggregate query over the references and the file inventory, so the bar
  reads "x of N files · a of b GB" from the first moment and holds steady.
  A pass asks only about the slice of files it is about to send, time spent
  asking no longer counts against the upload budget, and a file the server
  already holds counts as done; one that can't be read here is shown apart
  ("N not readable here"), never as sent. An `everything` pass still checks every file,
  so one the server has lost is found and sent. Resumable and idempotent as
  before.

## v2.2.0 — hidden collections and filtered sync, hosted chrome, CLI sign-in (2026-11-23)

### Breaking

- **Sync protocol 5.** A device whose person may not read every collection must
  be on protocol 5: on protocol 4 the authority answers 426 ("update civex on this
  device"). Update such devices (and the authority first). A device whose person
  reads everything still works on any supported protocol (3 to 5).
- **Migrations (applied automatically, all small and additive):** `a3c7e1d9f5b4`
  adds `code`, `retries` and `retried_at` to `sync_conflicts`; `c8d2f4a6b1e7`
  adds `ignored_missing_files`; `e7a1c5d9b3f2` adds `misses` and `retry_at` to
  `server_lacks`; `d9e3a5c7f1b4` adds `sync_meta.readable` (what a device was
  told it may read); `f3b8d6a2c9e1` adds a partial index on the changes a first
  upload has set aside (empty in practice), so asking whether one is unfinished is a
  lookup, not a scan of the audit log. On a large PostgreSQL project it
  briefly blocks history writes while it is built, during the upgrade.
- **New feature flags hosts must know about:** `settings`, `settings_appearance`,
  `settings_retention`, `settings_map`, `settings_advanced`, `settings_devices`
  and `settings_members` (all on locally; a host that lists its features must
  add the ones it wants). `/remote`, `/remote/files*` and `/remote/conflicts*`
  are now gated on `remote_dial` and answer 501 on a host without it. New
  permission actions: `add_files`, `delete_files`, `notes`, `views`,
  `manage_devices`.
- **Documented limits.** Taking access away cannot claw back what a device
  already copied: it stays on that computer. A grant made after a device finished
  downloading history does not backfill earlier Activity history for that
  collection: the device gets the records, but Activity shows only later changes.


### Added

- **A record shows where it stands with the authority.** `GET /api/records/{id}/sync`
  answers `synced` (authority number and when), `pending` (changes not yet sent),
  `first_upload`, `refused` (with the authority's reason), `conflict`, `not_connected` or
  `held_here`, plus how many of its files are not sent: one grouped read of the record's
  own audit entries. The record page shows it (with a link to review a refusal or
  conflict) and `civex record show` prints the same line.
- **An unfinished first upload shows.** `/api/remote` and `civex sync status` report
  `seeding` (changes still to go), the app's sync button says "finishing first
  upload", and its progress appears in `progress`.
- **Finer permissions for hosts (C3a).** `civex.domain.permissions` gains
  `ADD_FILES`/`DELETE_FILES` (`MANAGE_FILES` stays as an alias for both), `NOTES`,
  `VIEWS` and `MANAGE_DEVICES`; every action, `READ` included, can be limited to
  collections (`Permissions.of(..., read_collections=...)`, `read_scope()`). A
  collection the caller cannot read is absent everywhere (lists, counts, search,
  summaries, dashboards, exports, history, notes, files) and a direct request for
  it is a 404, enforced once at the session (`civex.db.read_scope`). Saving a
  record that cites or lets go of a file takes `add_files`/`delete_files`;
  `/remote/authority*` takes `manage_devices`. Hosts that say nothing about
  `notes`/`views` keep them following `write_records`. New
  `Project.push_accepted` host callback, called once after a device's push is
  committed. See `docs/guides/hosting.md`.

- **Sync respects what a device's person may read (C3b, sync protocol 5).** The
  authority sends a device only the collections its person may read: the feed, the
  copy a joining device reads, the counts and the files. A record moved out of
  sight reaches the device as its removal, one moved into sight as its creation, in
  full. Pushes into, or pointing at, a collection the device may not read are
  refused (not taken). When access is widened the device catches up by itself
  (`hello.readable`, `snapshot?dataset=`, `sync_meta.readable`, a migration);
  when it is narrowed the authority stops sending, and what the device already
  holds cannot be taken back. The feed reports `through`, so an unseen run of
  changes does not hold a device in place, and one request looks at no more than a
  bounded number of entries. A device whose person may not read everything must be on
  protocol 5 (older ones are told to update); a record moved while its collection was
  out of sight is read when the collection is given. See `docs/guides/sync.md` and
  `docs/guides/hosting.md`.
- **`civex files missing`** lists files records cite that this project never
  stored and nothing can supply (no copy here, none on the server), by
  collection and field. `--ignore <hash|all>` stops the warnings (the records keep
  citing them; reversible with `--unignore`, and forgotten by itself when the file
  turns up). `--remove <hash|all> [--dry-run]` clears them from the records as
  ordinary edits (history, sync), one event in Activity; a record whose required
  field would be left empty is left as it is and named. Never touches a file that
  exists here or that the server holds. Also `GET/POST /api/remote/files/missing`
  (`/ignore`, `/unignore`, `/remove`), an Ignore action on the app's missing-files
  notice, and an "Ignored" line in `civex sync status`.
- Settings features a host can switch off, because a host owns all settings:
  `settings` (the whole Settings area), `settings_appearance`,
  `settings_retention`, `settings_map`, `settings_advanced`, `settings_devices`
  and `settings_members`. A local project keeps all of them. A section feature refuses
  only the routes that edit that section's stored settings (never the operational
  `/remote/authority*` or `/retention/*` routes a host drives); `settings` off
  turns every section off and refuses editing the identity; `GET /api/status/features`
  lists them all.
- A page whose feature is off is blocked, not just hidden from the navigation:
  the terminal, plugins, workflows, runs, AI, database, storage, updates, logs
  and each settings section show "Not available here". The top-bar sync button
  and `/sync/review` appear only for a project that follows a remote, which a
  hosted authority does not.
- **Device sign-in from the CLI.** When the authority sends a `verify_url`, `civex
  sync connect` shows "Open <url> and enter the code XXXX-XXXX" instead of only
  `civex sync device approve`; authorities without a page keep the old hint.
- **`civex clone <url>` needs no `--invite`.** Without one it signs in as a
  device (shows the code, waits for approval, then copies).
- **`civex auth status`** shows the authority, this device's name and id, whether
  it has joined, and the last sync error.
- **Upgrades say so.** Upgrading a project's database can take minutes on a
  large one. The desktop app now shows a page ("step X of Y", what each step
  does, elapsed time) before opening the project, instead of timing out after
  30 s; `civex serve` migrates before it starts listening and prints each step;
  the CLI prints "Upgrading this project's database (step X of Y)" to stderr
  when there is something to do (and stays quiet otherwise). SQLite projects
  take a file lock (`<database>.migrate-lock`), so a second civex process waits
  instead of migrating the same file at once. For hosts, `civex.db.migrate`
  gains `ensure_schema_current(..., progress=)`, `pending_migrations(engine)`
  and `reporting_progress`.

### Changes

- A host can draw civex's chrome itself. The boot object (`window.__CIVEX__`,
  `render_app_page(boot=...)`) accepts `chrome: "embedded"` (no top bar, footer,
  left rail or Settings item), `theme` (CSS custom properties set on `:root`)
  and `brand` (`name`, `logo_url`). A new `app.header` extension slot draws the
  host's header and tabs at the top of every page, and each route change is
  told to the host as a `civex:navigate` event on `window` (also
  `window.__CIVEX__.navigate.on(fn)` for extensions). Without these the app
  looks as before. See `docs/guides/hosting.md`.

### For hosts

- **Converting `records` to hash partitions is public.**
  `civex.db.migrate.convert_records_partitions(engine, partitions=8)` lays an
  existing PostgreSQL `records` table out as hash partitions, and
  `records_partitioning(engine)` reports the layout (`RecordsPartitioning`), so
  a host no longer imports `civex.db.partitioning`.
- **The dial-out routes are all gated on `remote_dial`.** `/remote`,
  `/remote/files*` and `/remote/conflicts*` now answer 501 on a host without it,
  like `/remote/connect` and `/remote/sync`; the app's status poll stops asking
  there.

### Fixed

- **An interrupted first upload is finished by the next sync.** A project seeding an
  empty authority that was stopped part way (restart, dropped connection) left its
  remaining changes marked `seeding`, sent by nothing, with `pending: 0` and no error.
  Any sync (background, `Sync now`, `civex sync`) now finishes it first, whatever the
  cursor, sending the whole project again except what other devices made (it resends from the start, as
  the authority answers what it already holds); projects stranded this way heal on
  upgrade. A failure while connecting is now recorded in `last_error`.
- **Sending files could never start on a large project.** The pass's time budget
  included asking the authority which of tens of thousands of files it lacked, so it was
  gone before the first upload, every pass. Files are now asked about and uploaded page
  by page, and a pass always sends at least one.
- **Asking which files a project cites no longer scans them all per page.** On
  PostgreSQL the page query ran a `DISTINCT` over every file reference joined to records
  for each 1,000 files, slow (about 70 s for 77,000 files) and enough to exhaust the
  database container's shared memory ("could not resize shared memory segment"). A page
  now reads only its own stretch of the `sha256` index and stops at the limit.
- **Settings → History storage tells the truth on PostgreSQL.** It said "stored
  compactly" and showed no size, though tables never shrink there on their own.
  It now shows the project's size and an estimated unused part, and Reclaim
  space runs VACUUM FULL on the mostly-empty tables (off for hosts without
  `db_admin`).
- **Sync's file download works on PostgreSQL.** The step that picks a collection
  for each missing file failed with `function min(uuid) does not exist`; it now
  works on both databases.
- **Undoing a bulk edit is more exact.** Records dropped between plan and save
  are reported as left, not counted as undone; the entries of a batch are undone
  in write order; a record changed by an earlier restore or delete in the same
  undo is read again before a later entry for it is judged.
- **A busy database is no longer reported as a broken one.** A SQLite
  "database is locked" during sync was shown as "this computer's database isn't
  in the shape civex expects ... failed (will not retry until fixed)". It is now
  a transient "another civex process is using this project" failure: the sync
  waits up to 10 s for another sync on the project (`civex sync` says so and
  skips when it is still running), and retries a lock error a few times (1, 3 and
  6 s) before giving up, to be tried again by the background worker. A truly bad
  schema is reported as before.
- **Files that can't be sent no longer log one INFO line each, every sync.** One
  summary line per pass (count, a few ids); each file is at DEBUG. Files this
  project never stored (records cite them, no drive ever held them) are named in
  the summary with the collections whose records cite them, and listed in
  `civex sync status` and after `civex sync`.
- **Changes the authority refused for permission are sent again by themselves.**
  The refusal now carries `code: "permission"` (in the `conflicts` item of the
  push result; older devices ignore it, and an older authority sends none, so
  nothing is sent again by itself from it). A permission refusal is sent again 15
  minutes after it, then after 1 h, 4 h, 16 h, then daily, so a change that is
  still forbidden is not asked every sync. Other refusals (a value that breaks a
  rule) are left for a person. The sync report and `civex sync` say how many
  refused changes wait and print `civex sync resolve --all --take retry --kind
  rejected`.
- A project holding file references nobody has the bytes of no longer shows
  "Downloading files 0 of N" forever. A file the server said it hasn't got is
  remembered in the project (not in worker memory), asked for again only after a
  wait that doubles from 10 minutes up to a day, and at once when a change to a
  record citing it arrives. It is counted as "N files are missing everywhere"
  (`files_missing` in `/api/remote`, `civex sync status`, Settings, pointing to
  `civex files missing`), not as downloading, and `--ignore` hides it from both
  counts. No wire change.

## v2.1.0 — big collections stay fast, hosting hooks, partitioned PostgreSQL (2026-11-22)

### Breaking

- **PostgreSQL: `records` and `audit_log` are partitioned** (migration
  `b5d8f1a3c6e2`). `records` becomes `PARTITION BY HASH (id)` with 8 partitions
  (all indexes and foreign keys kept) and `audit_log` becomes one partition per
  month plus a default one. A database that already has data is copied into the
  new layout inside the migration: writers wait for the copy and index build
  (about 50 seconds per million records, see
  `docs/contributing/records-partitioning.md`), readers only for the final swap.
  A new database converts in milliseconds. Opt out with
  `CIVEX_RECORDS_PARTITIONS=off` / `CIVEX_AUDIT_PARTITIONS=off` (or `[db]
  records_partitions = 1`) before the migration runs; SQLite is unchanged.
  Hosts should call `civex.db.migrate.ensure_audit_partitions(engine)` daily
  to create upcoming months (civex also does when a database is migrated).

### Upgrading

- On PostgreSQL, migration `b5d8f1a3c6e2` rewrites `records` and `audit_log` in
  one transaction. Plan for writers to wait about 50 seconds and about 2.5 GB
  of WAL per million records (and as much free disk again, until the swap);
  readers are blocked only at the swap. A new or empty database is unaffected.
  Run `civex db migrate` in a maintenance window for a large database.
- `CIVEX_RECORDS_PARTITIONS` sets the number of hash partitions of `records`
  (default 8; `off` keeps one table). `CIVEX_AUDIT_PARTITIONS=off` does the
  same for `audit_log`. Set them before the migration runs.
- A host that embeds civex should call `civex.db.migrate.ensure_audit_partitions(engine)`
  regularly (daily is enough) so the next months' `audit_log` partitions exist.
- Sorting a field in descending order now lists records that tie on that field
  newest first (it was oldest first). Ascending sorts are unchanged.

### Changes

- Lists scale to a million records. Every filter, sort and uniqueness check
  reads a field's value through one expression, so a per-field index can serve
  it. civex keeps indexes for fields in a uniqueness key, plus any listed in
  `[db] indexed_fields`, builds them in the
  background (never inside a request), refreshes planner statistics, and on
  PostgreSQL uses a GIN index for equality. `civex db indexes --reconcile`
  does it in the foreground. Part of this is the visible tie order above.
- Listing a collection's files, the export preview and plan, and bulk edits no
  longer load every record: on a 250,000-record project listing files went
  from minutes to about a second. A bulk edit is planned over the set and saved
  in chunks, each its own transaction, so the write lock is held for about
  100 ms at a time instead of the whole edit.
- Undoing a bulk edit works the same way: over the set, a chunk at a time
  (200 records in 0.2 s instead of 10 s; 50,000 in about 40 s). Conflicts and
  refused values are left and reported as before.
- Dates in the web app follow one pattern, DD/MM/YYYY by default, chosen in
  Settings, Appearance.
- Documentation: `CLAUDE.md` is cut to the rules and traps, and there are design
  and measurement notes for billion-row collections and for the partitioning.
- `civex.rows_to_records` can match rows to existing records by a key
  (`match_on`, defaulting to the kind's first unique key), so running a workflow
  again on the same table updates or leaves records alone instead of making
  them twice. Outputs are `created`, `updated`, `unchanged` and `skipped`;
  `civex.upsert_records` runs the same code.
- Replaying an audit entry whose id already exists (push, feed pull, backfill,
  concurrent replays) stays idempotent on the partitioned `audit_log`; PostgreSQL
  tests now cover it. No behaviour change.
- New records, history entries and file references get time-ordered ids
  instead of random ones, which keeps inserts fast once the id indexes outgrow
  memory (3-4x the insert rate and 3x less WAL at 5M rows, more at larger
  sizes). Existing ids are unchanged, and the first 8 characters of an id
  (the short id civex prints and accepts) stay as distinct as before: the ids
  are a UUIDv8 with a wrapping microsecond clock first, not UUIDv7, whose first
  8 characters would be the same for every row made in a minute.

- `civex.db.migrate.schema_status(engine)` reports whether a database is at
  this civex's head, behind it, or from a newer civex, without migrating,
  stamping or locking anything. It uses one connection and one read of
  `alembic_version` (head is computed once per process), and examines
  whichever schema the engine's connections default to, so a host routing
  tenants with a PostgreSQL `search_path` can ask about each one cheaply, for
  example to report a fleet's state before a release or to refuse a stale
  tenant. Part of the public surface for hosts, with `ensure_schema_current`
  and `missing_structure`. `civex db status` and `civex serve`'s pre-flight
  use it too.

### Added

- `Permissions.denied` and `Permissions.without(actions, collections)` refuse
  an action in named collections even where the role allows it project-wide, so
  a host can say "write everywhere except these" and collections made later are
  not left out. `can` and `require` honour it.
- Record lists page by cursor as well as by offset: `cursor` / `next_cursor`
  on every records list, sorted or not, searched or not. A deep page costs what
  the first does, and records added or removed while paging neither repeat nor
  skip. `offset` still works. Exports of sorted lists no longer page by OFFSET.
- `estimate=true` on record lists and on the new `/records/count` and
  `/collections/{name}/records/count` endpoints answers totals from the
  PostgreSQL planner (no scan), reporting whether the figure is estimated;
  exact elsewhere.
- Three features name what touches the server's own machine, so a host serving
  many projects can leave them out instead of blocking routes by hand:
  `server_path_export` (exports written to a folder on the server: `POST
  /bundle/save`, `/file-access/export`, `/file-access/exports`,
  `/file-access/exports/remove`, `/releases/{name}/files/export`, `/releases/{name}/save`),
  `plugin_install` (installing plugins and workflow definitions from an imported
  bundle) and `remote_dial` (the `/remote` routes that connect out to another
  civex: connect, sync, the library; the authority routes for devices that
  connect in stay). All three are in `LOCAL_FEATURES`: `civex serve` and the CLI behave as
  before.
- Without `plugin_install`, `POST /bundle/import` still reads in schemas,
  collections, records and files, but writes no plugin and no workflow; the
  answer's new `plugins_dropped` and `workflows_dropped` say how many were left
  out. `GET /bundle` and the other downloads already stream to the client with no
  server path, and stay available everywhere.
- A service hosting many projects can give a `Project` a `read_engine` (a read
  replica's engine). Routes that only read and tolerate a replica's lag (listing
  and getting records and collections, searching, counts, record summaries and
  points, the CSV export of a collection, a view preview, record counts and
  growth in analytics) are answered from it, in a read-only transaction.
  Everything else uses the primary. `Project.needs_primary` (or
  `request.state.needs_primary`) keeps one request on the primary. Unset, and
  always on SQLite, nothing changes.
- `civex.usage.project_usage(engine)`: a public, read-only, bounded-cost
  measure of a project for a host that meters many of them. It returns stored
  bytes and files (each file counted once however many drives hold it) and a
  record count: exact on SQLite, the planner's estimate on PostgreSQL (a
  capped count if the table was never analysed). It honours the engine's
  `search_path`, runs under a statement timeout, and reports a figure it could
  not measure as `None`.

## v2.0.1 — updating right after a release, a quicker desktop app (2026-11-19)

No database migrations.

### Fixes

- Updating to a release in the first few minutes after it was published
  failed with "only civex[desktop]<=2.0.0rc15 is available". The update check
  asks PyPI directly, so it saw the new release at once, but uv installed from
  its own copy of the package list, which it keeps for up to ten minutes. Both
  `civex update` and the desktop app now have uv fetch a fresh list for civex
  before installing.
- In the desktop app, **Open project** or **New project** from inside a
  project left the first project's server running. Its background work (sync,
  file moves) then ran against the folder of the project opened next. The
  window now runs one project at a time and stops the previous one first.
- The desktop app's "couldn't open this project" page no longer suggests
  `pip install`. It names the log file and `civex doctor`, and has a way back
  to the start screen.

### Changes

- **Back to the start screen.** In the desktop app, **Project ▸ Start screen**
  returns to opening, creating and recent projects without restarting the app.
- **A quicker desktop app.** The launcher no longer starts civex just to ask its
  version each time the app opens (it reads it from the installed package,
  saving a second or more). Opening a project from the start screen takes about
  0.4 s instead of 2 s, because the server's code loads while the start screen
  waits. Switching between projects takes about 0.3 s.
- Stopping a server (closing the desktop app, switching project, Ctrl+C on
  `civex serve`) no longer waits up to two seconds for the sync worker.
- The install guide says `uv tool install --force "civex[desktop]"`, as the
  command line does, for adding the desktop window to a civex installed with uv.

## v2.0.0 — sync between machines, a workflow builder, files on drives or in a bucket (2026-11-18)

civex 2.0 lets a project be kept on several computers through one server.
Workflows can be built in a form without knowing YAML, files can live in an S3
bucket, exports and file moves ask fewer questions, and the desktop app installs
and updates itself. This entry covers everything since v1.2.0, including what
the release candidates (2.0.0rc1 to rc15) carried. If you are upgrading, read
**Breaking** first.

### Breaking

- **Database migrations.** They all run by themselves when a project is first
  opened, and existing data is kept. If you upgrade a SQLite project by hand,
  have about its size free on the disk, because `records` is rebuilt
  (`c4d8e2f6a9b3`). The migrations, in order of area:
  - sync: `c9e1f4a7b3d2` (sync tables, `audit_log.apply_state`),
    `d6c2a8f41b07` (conflict context), `a8c4e2f6b1d9` (device keys),
    `c1e8f4a2b7d3` (join requests), `b5e1d8f2a647` (which device a change came
    through), `a7c3e9f1b5d2` and `d2f6a9c4e8b1` (which files the server has
    and lacks), `b2d6f8a3c517` and `e6a2c8f4d1b7` (the shared library and its
    versions);
  - history: `e8b4f2c6a917` (entries that store only what changed, written in
    order), `f1c3a5e7b902` (one action's entries kept together),
    `a4d9e2c7f310` (an index for converting old history);
  - files: `c3f7a9e1d5b8` (a file may have copies on several drives),
    `f7b3d9e2a6c4` (each record's file points at one copy), `b9d4e7f2a1c6`
    (when a copy was checked against its hash);
  - exports: `d9f3b1c7e4a2`, `e1a7c5b8f204`, `f4b8d2a6c139`, `a1e5c9d3f7b2`
    (saved exports, their tables and how they are handed over),
    `c8e2a4f6d913` (a view's file layout);
  - records: `b3c7d1e9f5a2` drops each collection's schema list (see below),
    `c4d8e2f6a9b3` checks a record's parent and collection at commit, and
    `bc183bbafef8` turns a lone file stored in a `file_list` field into a list
    of one.

  History written by v1.2.0 and earlier is converted to the new compact form
  in the background after the server starts. `civex history compact
  [--vacuum]` converts it straight away.
- **A collection holds records of every schema.** The schema checklist is gone
  from the collection forms, from the CLI (`--schema` on `collection
  create|update`, and `collection add-schema`) and from the API. Migration
  `b3c7d1e9f5a2` drops the `dataset_schemas` table and every list in it. A
  schema made after a collection can be used in it at once.
- **`civex dump`/`civex restore` are replaced by bundles** (see *Records and
  schemas*). `GET /dump` and `POST /restore` are gone. To read a YAML dump
  from an older release, use that release.
- **The guided import is gone.** This was the spreadsheet and folder wizard
  under **New ▸ Import data…** and a schema page's **Import data**. Add
  records from the **New** menu. To bring in a folder of files, use a workflow
  (`civex.create_records_from_files`, `civex.match_files_to_records`). The
  workflow builder has starting points for both.
- **A workflow run that fails keeps none of its writes.** A run happens
  inside a savepoint and is committed once with its outcome. If a step fails,
  every record change the run made is undone. Before, it kept what the steps
  before the failure had written. A run you stop on purpose still keeps what
  it got through. `ctx.commit()` now does nothing and warns.
- **Plugins need `civex-plugin-sdk` 0.3** (`>=0.3.0,<0.4`; wire protocol 3).
  civex still runs plugins written for protocols 1 and 2. Built-in plugins
  now run through the same protocol, so an error from one arrives as a
  `PluginExecutionError`; its kind (`validation_error`, ...) is kept. A
  plugin's process is now kept between runs, so state at module level lasts
  from one run to the next. See *Workflows and plugins*.
- **Values are checked more strictly**, wherever they are written (the app,
  the CLI, `civex.open()`, workflows and sync):
  - An `integer` or `float` field refuses anything that isn't a number, even
    with no restrictions. It used to store `"deep"`. `civex.upsert_records`
    now reports such a cell as a skipped row.
  - A `file_list` field refuses a lone file, a `file` field refuses a list,
    and neither takes a value that isn't a stored file. Migration
    `bc183bbafef8` repairs values already stored.
  - On a `file_list` field, `civex.match_files_to_records` now **adds** the
    file to the list instead of replacing it.
  - A `field=value` filter without a schema raises `ValidationError`. It used
    to match nothing.
  - A file field's name template is the file's stem, and the file always
    keeps its own extension. `{ext}` is refused, and a trailing `.{ext}` is
    dropped when the template is saved. Older templates still render.
- **Exports and file moves:**
  - The `files_scattered` answer (409) and `FilesScatteredError` are gone,
    because an export folder is now always made (see *Exports*).
  - Files in an **Open as a folder** export that are linked to the stored
    file are read-only.
  - The *grouped* layout is no longer offered. Exports and views saved with it
    still run.
  - `civex files gather --include-shared` is a hidden no-op: every picked
    file moves.
- **The desktop app is a launcher** that installs civex the first time it
  starts (see *Desktop app and updates*). The `civex-desktop` command is gone;
  `civex desktop` opens the window from a terminal.

### Added: sync between machines

- **A project can follow a server** (an *authority*: any `civex serve` with
  serving turned on). Changes merge field by field. When two people change
  the same value, the server's value stays and yours is kept for review. A
  retry is safe and a dropped connection resumes. The commands are
  `civex sync …` and `civex clone`, the app has Settings → Sync, and the
  Syncing guide walks through it.
- **Sync runs by itself** while the server is up, and with `civex sync
  watch`: after changes, on an interval, and backing off while the server
  can't be reached. The status bar shows a sync that is running, failing or
  waiting for review. Failures are said in plain words; the technical text
  is in the log and behind *Technical details*.
- **Running a server for other devices:** `civex sync authority enable`.
  Other machines reach only `/api/sync/v1/`. `civex serve --sync-only` serves
  just that, for a server behind an HTTPS proxy. Devices connect over
  `https://` only (`http://` only to this computer), or over **`ssh://`**:
  the far machine runs `civex sync ssh-serve` through your own SSH login, and
  nothing stays running there between syncs.
- **Devices join by invite or by asking.**
  - An invite (`civex sync device invite <name>`, starting `civex_inv_`)
    works once and expires after 24 hours by default.
  - A device can instead ask to join. It shows a code, which an admin
    approves with `civex sync device approve`, or under Settings → Sync →
    *Asking to join*.
  - Either way, the device makes its own Ed25519 key, which never leaves it,
    and signs in with it for a session of a few minutes. A different server at
    the same address is refused before anything is sent.
  - `civex sync device list|cancel|revoke`. Revoking takes effect at once.
- **Reviewing what didn't go in.** A clash, a refused change or an edit that
  met a delete is settled on the record's own **Resolve** tab:
  - Their value is on one side and yours on the other, the differences are
    marked, and the middle is the usual input. You can also type a value of
    your own.
  - **Start review** steps through every record waiting.
  - `/sync/review` lists them, with **Keep theirs for all** and **Undo**.
  - A refused record shows the field to fix, and fixing it sends it. **Send
    again** waits for the server's answer.
  - The same is available from `civex sync conflicts|resolve|reopen`.
- **History says who and through what.** A synced change keeps who made it
  and which device sent it ("l2 via backup"). The author's name is set per
  project with `civex sync user` or in Settings → Sync.
- **Files sync separately from records**, in the background, so a sync takes
  seconds however much the files weigh.
  - The status bar shows files going up (bytes, speed, time left), offers
    **Send now** when some can go, and lists *missing* files (on no drive here
    and not on the server) separately, naming the computer that added them.
  - Each collection keeps its files on this computer or fetches them when
    they are opened. **Free up space** removes this computer's copies of files
    the server holds. Commands: `civex sync files|keep|free|fetch|send`, or
    Settings → Storage → Collections.
  - **Their files** filters by *On the server* and *Not on the server yet*.
- **Shared workflows and plugins.** A person publishes and others install;
  they are never synced as they change. Every version is kept, and a workflow
  pins the plugin versions it was published with. An install is checked
  against the workflows already here first, and plugin code is shown and must
  be trusted before it is installed. Devices may publish only once allowed
  (`civex sync device allow-publish`), and the server accepts plugins only
  with `[sync] library = all`. Commands: `civex sync library
  list|show|publish|install|remove`. In the app it is part of the Workflows
  page.
- **Versions are shown, not enforced.** Settings → Sync and `civex sync
  status` show which civex each side runs. Whether two machines can sync is
  decided by the sync protocol (3) alone, so updating the server doesn't cut
  devices off. A server that will stop accepting an older civex says so first
  (*Update civex soon*).
- A project either serves devices or follows a server, never both.
- A device that fell behind a server whose history was pruned copies the
  project again instead of skipping changes. A first copy shows its progress
  and fetches history afterwards in the background.

### Added: files and storage

- **Files in an S3 bucket** (or MinIO and the like), in every install. Set
  `[store.s3]` in `config.toml`, or use Settings → Storage → Tasks → **Use a
  bucket…** or `civex store bucket check|set|show|clear`.
  - The bucket is tried first.
  - A project switches only while the place it leaves holds none of its
    files.
  - Credentials come from the environment or an AWS profile, never from
    `config.toml`.
  - Where the bucket allows it, uploads and downloads go straight to it by
    presigned URL, for the app and for syncing devices (`direct = false` turns
    this off).
- **A file may have copies on several drives, and each record's file points
  at exactly one.** Where a record's file is, what a drive holds and what a
  move frees are now facts instead of a pick among copies. A move copies only
  what isn't on the target already. Clean-up removes only copies nothing
  points at.
- **Their files**: the records explorer can show the files of the records it
  lists, and everything beneath them, using the same filter. You can filter
  by place and by kind of file, tick files, and **Move to drive…**,
  **Download** or **Free up** the files. A record page links to it too, and
  `/collections` gets an **All records** tab covering every collection.
- **Adding files goes in batches** (`PUT /files/batch`), so 300 files are a
  few requests. If one file fails, what went in is kept and you are offered
  the rest. A file and its record save as one request: if the record is
  refused, the new file is removed.
- File moves show each stage while they are prepared, count files already on
  the target as "already there", and are described in one sentence ("Moves 3
  files (3.0 KB) onto archive, and frees 2.0 KB on other drives").

### Added: exports

- **Saved exports** start from a schema and take its records and everything
  inside them. Each export is a page of its own on the new **Exports** page
  (`/exports`). They are managed there, and from `civex schema exports …` and
  `civex files list|export|gather --export`. An export is saved with how it
  is handed over (**Open as a folder**, **Put on a drive** or **Download as a
  zip**), so running one from any Export menu needs no dialog.
- **Tables beside the files, or instead of them**, in csv, tsv, xlsx, json or
  jsonl: one of every record, one per folder of a kind, or a record's own
  details sheet, with your choice of name and columns. The preview shows each
  table in the folder it will be written to.
- **Open as a folder always makes one folder.** Files that can be linked are
  linked, and the others are copied after checking there is room, so files
  spread over several drives no longer stop an export. The editor has two
  steps (What, then Finish), and a **Put all the files in one folder** box
  next to the live preview. Files that can't be reached are listed before you
  start. An export started from a list begins as just that list's table.

### Added: workflows and plugins

- **A workflow builder.** **New workflow** offers starting points (fill a
  field from a file's name, put files on matching records, records from a
  table, and more) and opens a form.
  - Each step is chosen by name, and its settings are lists of your own
    fields and schemas.
  - Each step is said as a sentence filled in with what you chose.
  - **YAML** switches to the file and back, keeping its comments.
- **Patterns from an example.** Click the parts of a real file name instead
  of writing a regular expression. Every name is shown with the value it
  gives.
- **Live preview.** What is on screen runs, saved or not, on the five records
  of its kind changed most recently, about half a second after each edit.
  Nothing is kept (`POST /workflows/try-many`).
- **On and off.** A workflow made in the app starts off. **Turn it on** once
  the preview fails on none of its records, or use `civex workflow
  enable|disable`.
- **Each workflow has a page** (`/workflows/<name>`) with Overview, Sharing
  and Preview tabs. The Workflows page is one list (search, filter by sharing,
  sort).
- **Fields filled from a file's name when the record is saved.** A text,
  number, date or datetime field can carry a rule (Rules → **Filled from file
  name**, or `--from-file FIELD --filename-pattern PATTERN`). A pattern such
  as `DDMMYYYY_HHmmSS` fills the field before validation, so it can be part of
  a unique key.
- **Plugins:**
  - A plugin's `print()`s and stderr reach the run's log.
    `ctx.progress(done, total, message)` shows in the status bar.
  - Files go to plugins by path, in one folder per run (`ctx.file_path`,
    `ctx.store_path`, `ctx.run_dir`; `CIVEX_RUNS_DIR` moves it) instead of
    base64.
  - A plugin's contract is written into its header (`[tool.civex]`, `civex
    plugin check --write`), so discovery doesn't need to run it.
  - A plugin's dependencies are locked the first time it starts
    (`<plugin>.py.lock`), so updating civex no longer rebuilds every plugin.
  - Capabilities are permission actions (`read`, `write_records`,
    `manage_files`, `delete`).
  - The new `ctx.patch_record` changes only the fields given.
- **Runs:** delete runs, whether waiting, running or finished (`POST
  /jobs/delete`, `civex automation delete`, **Delete N…**). Ticking a page of
  runs offers **Select all N matching**. The status bar shows the step a run
  is on.

### Added: records, schemas and history

- **Bundles** move a project's data to another project: `civex bundle
  export|show|import`, `GET /bundle`, `POST /bundle/import`, and **Export
  bundle…** / **Import bundle…** on the Collections page.
  - A bundle is a zip of schemas, collections, records (ids kept, so nesting
    and references survive), and optionally files, workflows and plugins.
  - Importing matches schemas and collections by name and records by id, so
    the same bundle can be imported again.
  - Every record goes through the usual checks and history, and the import is
    one event in Activity.
- **Moving records** to another collection, or inside another record there:
  **Move to…** on the explorer's selection bar, `civex record move|move-all`,
  `POST /records/move`. A record keeps its id, values and history and takes
  everything beneath it. The move is refused whole if a reference would break,
  a uniqueness key is taken, or the kind can't sit there.
- **History stores only what changed** in an edit. A large history takes a
  fraction of the space, and Settings → Database → *History storage* can
  reclaim the space freed (SQLite).
- **Records under a deleted record** are found and can be put back (`civex
  record orphans|restore-above`, Settings → Database, a banner on the record
  page). `civex doctor` counts them.
- **The Python API:** `civex.open(path)` opens a project in your own process,
  with the same services the CLI and server use and no server needed.
  `with civex.open(...) as project:` commits on success and rolls back on an
  error. See Guides › Running civex › From Python.
- **Download names from the records above.** A file's name template can use
  fields of the records above it and reach through a reference
  (`{species.common}_{site}_{take:02}`). Values are inserted from a searchable
  list.
- **The schema page is simpler.**
  - Fields are wide rows that open in place.
  - **Add field** shows the kinds as large cards.
  - Only the kind's main rule shows inline; the rest is behind **More rules**.
  - The app calls the two names **Name** and **Key**.
  - Naming and Uniqueness are one **Records** tab.
  - Every record form ends with **+ Add field**.
- **Starting a collection** is a short guide with its own **New schema…**
  button.
- File columns in the records table show the file's name and size, not JSON.
- The docs open with one page on schemas, records and collections, use one
  survey example (Site › Visit › Sample) throughout, and have a new How-to
  section. The AI assistant explains things the same way, and proposes a
  record when someone describes one thing rather than a kind of thing.

### Added: desktop app and updates

- **Update from the app** (Settings → Updates, and a notice in the status bar):
  - civex closes, installs the new version and starts again.
  - This works for the desktop app and for `civex serve` installed with uv,
    pipx or pip (`GET`/`POST /api/update`).
  - Other servers running from the same copy are stopped and started again,
    after asking.
  - `civex update --pre`, or *Include pre-releases*, installs release
    candidates.
- **Settings → Logs and `civex logs`** collect every log civex keeps on this
  computer in one place.
- **Size** in Settings → Appearance (80% to 125%). In the desktop app, ⌘/Ctrl
  with + − 0 changes it too.
- A database from a newer civex is explained (what it is and what to do)
  instead of failing every request. `civex serve` refuses to start on one.

### Added: for hosts and developers

- **One project per request:** a server serves the project it is asked for
  (`deps.current_project`, `app.state.project_resolver`). Settings are saved
  through a `ConfigStore`. Background jobs open contexts through a factory.
- **Features** (`domain/features.py`, `GET /api/status/features`): a host
  that offers less leaves those routes out, answers 501 in plain words, and
  the app hides what isn't there.
- **Permissions** (`domain/permissions.py`, `GET /api/me`): read, write
  records, change the structure, add files, delete, and manage members,
  everywhere or in named collections. The services refuse with a 403, and the
  app switches off the controls you may not use and says why. A project in a
  folder allows everything, as before.
- **Served under a path** (`/p/<owner>/<project>/`): the page's `<base
  href>`, a boot object, five extension slots and `@civex/ui`.
- **`civex.testing`** ships the sync harness, including the convergence and
  invariants scenarios, a test server and a fake bucket. CI gains a PostgreSQL
  job, and real v1.1.4 and v1.2.0 databases are upgraded in the tests.
- The store protocol is split into `ObjectStore` and `VolumeStore`.
- `benchmarks/` has a data generator and a stress test.

### Changed

- **The desktop app is a small launcher** (about 30 MB) that installs civex
  with its own uv onto Python 3.13 the first time it starts, then keeps it up
  to date.
  - Windows gets an installer (`civex-<version>-windows-setup.exe`) with a
    Start menu entry, an uninstaller, and an optional `civex` command on PATH.
  - macOS gets one disk image for Intel and Apple silicon. Neither is signed
    yet; the install guide says how to open them.
  - The window fits the screen and opens as you left it.
  - Downloads open the system's Save dialog. F5, Ctrl/Cmd+R and back/forward
    keys work.
  - No terminal or console windows open, including for plugin processes.
- **Install with `uv tool install civex`**, which needs no Python on the
  computer.
- **The app says "drive", never "volume"** (Settings → Storage → **Drives**).
  The CLI and the code keep "volume".
- **HTTPS trusts what the operating system trusts** (`truststore`), for sync
  and the update check. This includes a company's own certificates.
- The window never scrolls as a whole, and menus stay inside it.
- Explanations moved into tooltips across the app.
- New dependencies: `cryptography` (48 on Intel Macs, the last version with
  builds for them), `truststore`, `openpyxl` and `boto3`. Notable upgrades:
  SQLAlchemy 2.1, FastAPI 0.162, pandas 3.1, pydantic 2.14, React 19.3. Other
  dependencies were updated for security advisories (certifi, virtualenv,
  mako, msgpack, filelock, minimatch, vite, vitest).

### Fixes

- **Reordering a schema's fields, and the name templates a field rename or
  delete rewrites, now appear in history.** A new test checks that the latest
  history entry about each schema, field, collection, view and record matches
  the database.
- "Their files" and the move preview are up to 5× faster on large projects
  (17k records: 9.9 s to 1.9 s for a move preview).
- Dialogs are readable in dark mode, and native controls draw dark.
- What the desktop app's pages remember (pins, recent items, dismissed
  notices) lasts from one opening to the next.
- The Windows desktop app has its project menu and native folder picker.
- The page no longer freezes after using the navigation drawer in a narrow
  window.
- `civex update` in a terminal updates the desktop app's copy, and repairs no
  longer pin the version.
- Including pre-releases no longer installs pre-releases of civex's own
  dependencies.
- A plugin that writes a lot to stderr no longer hangs.
- A record page with a lone file in a `file_list` field no longer fails with
  "c.filter is not a function".

## v1.2.0 — uniqueness policies, recoverable fields, old sync removed (2026-10-05)

### Added

- **Uniqueness policies on schemas.** A schema can declare keys (combinations
  of its own fields) that no two live records may share, within the same
  parent record or, for a top-level record, the same collection. Records with
  a blank in a key's fields aren't held to it. Enforced wherever a record is
  written (form, CLI, import, workflows); a refusal names the existing record.
  A policy can't be added while records already break it. Restoring a record
  whose values were taken meanwhile is refused with the same explanation
  (the restore window offers to open the other record), and Restore all /
  Restore selected leave such records deleted and count them as held back.
  Workflow steps that skip a refused row add a `duplicates` output naming what
  each collided with. Schema page **Uniqueness** tab; CLI `civex schema
  add-unique | remove-unique | unique`; `PUT /schemas/{name}/unique-keys`;
  carried in dump/restore.

- History now records who made each change. Every new entry stores the
  operating-system user running civex (`civex.identity.local_actor`), shown as
  "by <name>" in an entry's detail and as the first column of Activity. It is what the machine reports, not a verified
  identity, and entries made before this release have none. `actor` is also
  returned by the audit HTTP API.

- **Deleting a field can be undone.** A removed field used to disappear, and
  the values records held for it were lost the next time each record was
  saved. It is now marked deleted instead: every record keeps its value, so
  **restoring the field brings the values back**. A record shows them under
  **Deleted fields** with when the field was deleted and a **Restore…**
  button; Activity (press **Deleted**) lists deleted fields beside deleted
  schemas, collections and records, and **Restore all** includes them. A
  field can't come back while its schema is deleted, or while another field
  has taken its name. CLI: `civex schema restore-field <schema> <field-id>`,
  and `civex trash list --kind field`. A deleted field is not purged by
  retention yet.
- **A bulk delete can be undone from its one line in Activity.** Deleting a
  record with children (a recording with 70 selections) is one line; it now
  has a **Restore** button, and the line's window has **Restore everything…**,
  which says how many records come back and restores them parent-first. Before,
  only the individual records could be restored, one at a time, and finding
  the parent among them was hard. `GET|POST /audit/restore-all` takes a
  `batch` to scope it to one bulk delete.
- **A delete no longer has to be undone as a whole.** Restoring a selection
  whose recording is deleted used to mean restoring the recording and all 70
  selections deleted with it; restoring a record always brought back every
  child deleted alongside it. Now: the restore window offers **Restore only
  this** (the selection and the recording it sits under, leaving the others
  deleted), **this and what was deleted with it**, or all of it; and a bulk
  delete's window lets you **tick the records** to bring back (**Restore N
  selected**), with **Choose which…** from its Restore button. CLI:
  `civex record restore <id> --only-this --with-parents`. API:
  `POST /records/{id}/restore?only_this=&with_parents=` and
  `POST /records/restore-selected`; the restore plan reports `parents_needed`.
- **Describing and undoing a bulk delete is fast.** Working out what "restore
  everything" would do took about 18 database queries per record (a recording
  with 70 selections: over 1,200 queries, with the window on a spinner) and
  restoring 13 per record. Both are now a handful of queries however many
  records there are.
- **Activity leads with who.** Each line now starts with **Who** (always shown,
  including for bulk changes), then what happened, then when.
- A record or schema page for something that was deleted now says when, and
  offers **Restore…** (for a record that went with its schema, the window
  offers the schema first). A deleted thing no longer links to a page that
  isn't there.
- History entries for records store values by **field id** instead of name,
  so an entry stays correct when a field is renamed (before, old entries kept
  the old name and showed it unlabelled). The API still shows names in
  `changes`; `old_data`/`new_data` are the stored snapshot, so a record's
  values in them are now keyed by id. A change to a field that has since been
  deleted says so (`deleted` on the change). Collection entries record
  `schema_ids` beside `schemas`.
- The HTTP API gains `deleted_fields` on records, `deleted` on audit changes,
  `schema_name`/`deleted_at` on restore plans, `fields` on the restore-all
  plan, and `GET|POST /schemas/{schema}/fields/{field_id}/restore[-plan]`.

### Fixes

- A custom plugin could keep failing with `did not find executable at ...
  \Temp\civex-plugin-...\python.exe` after the v1.1.4 fix, because `uv`
  reuses the environment it built for the plugin and that environment still
  pointed at a Python from the earlier failed run. `civex doctor` now finds
  cached plugin environments whose Python no longer exists, and
  `civex doctor --fix` removes them (`uv` rebuilds each on the plugin's next
  run, so it only costs a slower first run). The plugin error itself now says
  to run it.

### Breaking

- **The old push/pull sync is removed.** It had no server to talk to and no
  authentication, and a clone silently lost data (labels, name templates,
  defaults, views), so it is being replaced by a new design (CIVEX-305)
  rather than patched. Gone: `civex push`, `civex pull`, `civex clone`,
  `civex remote ...`, `civex auth ...`, `civex status`, `civex init --bare`,
  the five hidden plumbing commands (`transfer-pack`, `receive-pack`,
  `head-seq`, `get-object`, `put-object`), the Sync menu in the web UI and
  the `/api/remote/*` routes. Nothing local is affected. To move a project
  between machines now, use `civex dump` / `civex restore` and copy
  `_civex/objects/`.
- A `[remote]` table in `config.toml` is ignored and dropped the next time the
  config is saved.
- `commit_id` is gone from audit entries in the HTTP API (it was null until a
  push), and the `commits` table is removed.
- Files that exist only on a remote are no longer fetched on demand; there is
  no remote.

### Migration

- `a3d8f0b6c125` adds a nullable `schemas.unique_keys` JSON column (uniqueness
  policies). It runs automatically and changes nothing until a policy is
  added. Downgrading drops the policies.
- `b7f2c9a14d36` adds `fields.deleted_at` and replaces the one-name-per-schema
  rule with one among live fields. Existing fields are untouched. Downgrading
  deletes any deleted fields (a deleted field can share a name with a live
  one).
- `a9d3e5f1c708` drops `commits` and `audit_log.commit_id`, and adds the
  columns the new sync will use to `audit_log` (`actor`, `device_id`, `hlc`,
  `hub_seq`, `sync_state`; only `actor` is written so far). Every history entry is
  kept. `audit_log` is rebuilt once, which can take a moment on a project with
  a very long history. Downgrading recreates an empty `commits` table.

## v1.1.4 — Windows plugin fix, install checks (2026-10-04)

### Fixes

- Custom plugins failed on Windows with `did not find executable at
  ...\Temp\civex-plugin-...\Python\...\python.exe` when Python came from the
  Python install manager. Plugins run with a restricted environment that left
  out `LOCALAPPDATA`, so `uv` looked for interpreters under the plugin's
  scratch folder. That variable (and `APPDATA`, `PROGRAMDATA`, `PROGRAMFILES`,
  `WINDIR`, `COMSPEC`, `PATHEXT`, `HOMEDRIVE`/`HOMEPATH`) is now passed
  through, as are `UV_PYTHON`, `UV_PYTHON_PREFERENCE`, `UV_NATIVE_TLS`, the
  proxy variables and `SSL_CERT_FILE`. Secrets such as the database URL and
  API keys are still withheld.

- `civex dump` and `civex restore` lost field restrictions: a restored
  reference field no longer pointed at its schema, so the record form had no
  records to search. Dumps now include each field's restrictions (including
  min/max, units, choices and file rules) and default value, each schema's
  record name template, and each collection's timezone, and restore applies
  them. Dumps made by earlier versions don't contain this information, so
  restrictions on a project restored from one must be set again by hand.

- Importing a dump through the web UI (`POST /restore`) ignored field
  restrictions, defaults, name templates and collection timezones, even from a
  dump that contained them. It had its own copy of the restore code; the
  command line and the web import now share one, so they restore the same
  things.
- A project whose database was last used by a newer civex now says so
  ("was last used by a newer version of civex ... run `civex update`") instead
  of failing with `Can't locate revision`. The database is left unchanged, and
  `civex db current` reports it rather than "Pending migrations".

### Features

- `civex doctor` now checks the installation, and works outside a project:
  - another `civex` earlier on PATH that shadows this one (it names the file
    and how to remove it),
  - required packages that are missing or at the wrong version,
  - whether `uv` is found, and whether a custom plugin's Python can start.

  Inside a project it still checks data integrity. It exits 1 only when a
  check fails outright; a shadowed copy or missing `uv` is a warning.
- `civex update` now verifies that every package civex needs is installed
  (also when already up to date) and reinstalls any that are missing, and
  warns after an upgrade if typing `civex` still runs an older copy.

## v1.1.3 — storage moves, run triage, record naming (2026-10-04)

### Breaking

- Five schema migrations run automatically on first connect, all additive:
  - `b8d2f4a61c93` adds `storage_transfers` (file moves between volumes) and
    `c5e1a8d37b42` adds its `control` column (pause/cancel).
  - `c4a9e17d5b20` adds `schemas.display_template`. Each schema's old
    `display_fields` list becomes the template joining the same fields with a
    space, so every record keeps its name.
  - `e1d5a39c7b84` adds `workflow_jobs.trigger_detail`. Runs that predate it
    simply have no recorded cause.
  - `f2a6c8d1e093` adds `audit_batches` and `audit_log.batch_id`, so a bulk
    operation is one history event. Earlier entries are unbatched.
- The `civex.load_csv` plugin is replaced by `civex.parse_table`, which reads
  any delimiter (CSV, TSV, ...) and can read several kinds in one step.
  Workflows that name `civex.load_csv` must be updated.
- Records are now named from a schema's name template instead of its starred
  `display_fields`. Old dumps still import.

### Features

- **Moving files between volumes.** Drain a volume or gather a collection's
  files onto one drive, with pause, resume, cancel and progress. Transfers
  queue and run one at a time, from the CLI (`civex store move`,
  `civex transfers ...`) or the server. Every file is verified against its
  hash before the original is removed. Settings → Storage has a Tasks tab.
- **Per-collection storage homes.** A collection can name a home volume and
  say whether to spill elsewhere or fail when it is unavailable. Content
  already stored is never duplicated.
- **Volumes are managed in Settings → Storage**: guided Add volume with a
  folder browser, a checks-before-adding step, network-drive detection, a
  page per volume, "where are my files" for every collection, and a
  per-volume clean-up. A missing drive is reported as offline with the
  reason and what to do, rather than as empty. Records show where each file
  is stored (`civex store where`).
- **Record name templates.** Name records with literal text and formatted
  values, e.g. `{site}-{taken_on:YYYY-MM}`, including one hop through a
  reference (`{ref.field}`). New schemas start with a visible template, and
  renaming or deleting a field rewrites the templates that use it.
- **Activity and retention.**
  - History is one filterable list (`/activity`, `civex history`) with
    field-level changes and where the item is now (live, deleted or gone). It
    replaces the Recently Deleted page (`civex trash list` for the CLI).
  - Bulk deletes, restores, workflow runs and browser imports each show as
    one event. A group restores only what was deleted with it, and a record
    can't be restored under a deleted collection, schema or parent.
  - Revert a record edit or create from its history entry, with a preview.
  - `[retention]` settings (Settings → Retention, `civex retention`,
    `POST /retention/run`) for deleted items, change history and runs. All
    keep forever by default, previews first, and never run by themselves.
  - Permanently deleting a record removes its audit entries and leaves one
    tombstone; `civex retention forget-purged` cleans up earlier purges.
  - Runs and reference values pointing at a deleted or purged record link to
    its history instead of a dead page.
- **Text box field type** (`longtext`): multi-line text with an optional
  `max_length`, available in the field picker, CLI and import wizard.
- **Workflow runs.**
  - An automation kill switch (stop and resume all) and per-run cancel.
  - Each run records which field change started it and the run that caused
    it.
  - Filter, sort and search runs with the records' filter; failure groups;
    re-run by filter; "completed with problems" status for runs that left
    things undone.
  - Bulk-run a workflow on selected records (`POST /workflows/{name}/run-many`).
  - A run page with Summary, Steps and Records touched tabs.
- **New menu and Add another.** Inside a record, New offers every allowed
  child schema; the new-record form gains "Add and add another".
- **Desktop shortcut.** `civex shortcut` (also in Settings → Advanced)
  creates a launcher that runs `civex serve --open`; works from WSL.
  `serve --open` opens the browser once the server answers.
- **UI.** A bottom status bar shows file moves and workflow runs; shift-click
  selects a range in every checkbox list; browser tabs are titled by
  context; explanations moved into tooltips and big pages into tabs held in
  the address; filter, sort and search for runs and history.

### Fixes

- Failure groups and bulk re-runs on a record's Runs tab are scoped to that
  record; they used to show, and could re-run, the whole project's failures.
- A workflow watching a file field no longer re-triggers itself on every save
  (derived `resolved_filename` was counted as a change).
- `civex.upsert_records`, `save_field` and `save_fields` no longer erase a
  record's other fields; they merge only what they were given.
- `civex.match_files_to_records` skips and reports files whose keys clash
  rather than silently overwriting records.
- A dead network mount no longer freezes requests; its volume shows as
  offline. `config.toml` is written atomically.
- The page-size menu now changes the size and returns to page one.
- Windows: `civex view export` leaves no open temp file, moving a SQLite
  database keeps `C:` paths intact, timed-out plugins are killed, and the
  folder browser's Up from a drive root is correct.

### Internal

- The OS-sensitive tests (storage, paths, processes, mounts, config) now run
  on Windows and macOS in a cross-platform workflow; LF line-ending rules
  added. Fixed type errors only `tsc -b` sees, and several flaky tests.

## v1.1.2 - startup and scaling reliability, geographical data types (2026-10-02)

### Features

- Web server when started would send a number of HTTP requests to the API,
  each of which would attempt to apply migrations to the datbaase schema.
  This fix does two things:
  - Run database migrations when the server is first started, not just
    when the HTTP endpoints are hit.
  - Put a lock on database migrations preventing a race condition.
- Add quick access and recent collections in the nav bar in order to facilitate
  quick access for users. Data for recent and favourits are stored in browser
  memory, not in a database.
- Add a database wide search for a Ctrl+K quick access bar. This was inspired
  by Ctrl+Shift+P functionality in VSCode.
- Add the following data types:
  - geo (for geographic types)
  - partial dates
  - float units


## v1.1.1 — collection timezones, scalable file store & queries (2026-09-30)

### Breaking
- Two schema migrations run automatically on first connect; both are
  additive, but the first backfills from existing data, so expect a pause on
  large installs:
  - `e5b81c3d7a04` adds `stored_objects` (file inventory),
    `file_references` (record/job → blob links, kept in sync by ORM events),
    `job_affected_schemas`, and indexes for the job queue, audit log, step
    analytics and record trees. Existing records and jobs are backfilled.
  - `7c2e9d4a1b58` adds a nullable `datasets.timezone`. No backfill: `NULL`
    means "unset", which is how every existing collection already behaves.
- Datetime values written through the API are now normalised to UTC. Before,
  only the CLI did this and the API stored the raw string. Offset-less values
  are read in field zone > collection zone > UTC; malformed values and times
  that a DST change skips or repeats are rejected with an error.
  `extract_from_filename` now returns offset-less datetimes (a filename
  timestamp is local wall time, not UTC), so they are localised by that same
  rule.

### Features
- **Collection and field timezones.** Collections take an optional IANA
  timezone (API, `--timezone` on the CLI, a picker in the UI; an empty value
  clears it). A datetime field can override it with a `timezone` restriction.
  The UI shows datetimes as wall time with a zone abbreviation (UTC on
  hover), edits them in the effective zone, sends UTC, and applies min/max
  bounds and view filters in that zone. The CSV import wizard says which zone
  offset-less times will be read in. Sync bundles carry the zone, and an older
  peer's bundle cannot clear a local one.
- **Editable child-record table.** The read-only child table on record pages
  is now editable in place (click, Enter or F2 to edit; Enter or blur saves,
  Esc cancels), with a draft row for creating child records. File and
  reference fields edit in a popover.
- `civex store gc --rebuild-refs` recomputes `file_references` from scratch
  if it is ever in doubt (raw SQL edits, an import that bypassed the ORM).
- Jobs can be filtered by `affected_schema`.

### Performance
- **File store.** Usage is read from the `stored_objects` inventory instead of
  walking the store on every request, and GC reconciles the inventory against
  disk so drift self-heals. Uploads (multipart is now chunked) and downloads
  (with Range support) stream instead of buffering whole files. GC checks
  bounded batches against `file_references` rather than loading every record
  and job. Dedupe hits now refresh an object's mtime, so the GC grace period
  applies to them.
- **Queries and exports.** View preview/export, collection CSV, dump and zip
  exports now sort, filter and page in SQL and write to temp files. Trash and
  job lists are paginated, and the AI count tool uses a SQL count.
- **Web UI.** Routes are lazy-loaded and heavy vendors split out (entry
  bundle 1.85 MB → 290 kB; CodeMirror, xterm and recharts load on demand).
  Idle job-count polling backs off, and stale record-picker responses are
  dropped.

### Fixes
- Purging a job that had step executions no longer fails (the bulk delete
  skipped the `step_executions` cascade).
- Accessibility: `aria-sort` now sits on column headers, and clickable table
  rows are keyboard-activatable.

### Security
- Bumped the transitive dependencies `urllib3` 2.7.0 → 2.8.0
  (CVE-2026-97687/97688/97689) and `virtualenv` 21.6.1 → 21.14.1
  (PYSEC-2026-4011..4014), plus `python-discovery`. Only `uv.lock` changes.

### Internal
- Route error boundary; colour-token migration finished with a wider
  hardcoded-colour lint; React Testing Library component tests for
  `DynamicField`, `RecordForm` and `MapStep`; `SchemaFieldsSection`
  extracted from `SchemaDetailPage`; `jsdom` pinned to `^27` so frontend tests
  run on Node 20; `tzdata` added for platforms without a system tz database.

## v1.1.0 — batteries included, `civex update` (2026-09-30)

### Breaking
- The `server`, `workflows`, `postgres`, `ai` and `telemetry` extras are now
  installed by default: a plain `pipx install civex` gives you the HTTP API
  and web UI, workflow execution and built-in plugins (pandas), the
  PostgreSQL driver, AI-assisted commands and the telemetry SDK.
  - The old extras remain as empty aliases, so `pip install "civex[server]"`
    and existing pipx installs keep resolving — no action needed.
  - Installs are larger (pandas/numpy alone add tens of MB), and
    `psycopg2-binary` is now required everywhere; on platforms without a
    prebuilt wheel it needs libpq to build.
  - `desktop` (pywebview) deliberately stays optional:
    `pipx install "civex[desktop]"`.
- New base dependencies: `packaging` and `civex-plugin-sdk` (`>=0.2.0,<0.3`).
  The SDK is now published to PyPI as its own MIT-licensed project instead of
  being vendored into the `civex` wheel; the bundled `_vendor/sdk` wheel and
  `civex_plugin_sdk` source copy are gone from the wheel. Publish the SDK
  (tag `sdk-v0.2.0`) before tagging this release — `release.yml` checks.
  - Upgrading from civex 1.0.6 or earlier: those releases shipped the SDK
    inside the civex wheel, and pip deletes the new SDK's files when it
    uninstalls the old civex. civex detects this on its first run after the
    upgrade and restores the SDK automatically (one stderr line, needs
    network access to PyPI or pip's cache). If that fails it prints the exact
    manual command: `pip install --force-reinstall --no-deps civex-plugin-sdk`.

### Features
- `civex update` upgrades an installed civex to the latest PyPI release. It
  detects pipx, `uv tool` or pip and runs the matching upgrade, refuses on
  editable dev installs, and verifies the installed version actually changed
  afterwards — pip can exit 0 while leaving the old version in place when a
  newer release's dependencies won't resolve (the v1.0.5 failure mode).
  `civex update --check` only reports.
- Records now include `reference_labels`: each reference/reference_list
  value's target `natural_name`, resolved in one batched query. The UI
  renders references as links with readable labels.
- Workflow, plugin and container-plugin editors are now routed pages
  (`/workflows/new`, `/plugins/:stem/edit`, …) instead of modals, and the
  import wizard is split into per-step components with a
  `/schemas/:id/import` entry point.

- The host now checks a plugin's wire `protocol_version` at describe time
  and refuses a mismatch with a message naming the side to upgrade, rather
  than failing opaquely mid-run. Plugins from SDKs that predate the field are
  read as version 1, so existing plugins keep working.
- CI now runs the SDK's own tests and guards that keep civex and the SDK in
  step (`scripts/check_sdk_sync.py`); the SDK has its own release workflow
  and its version comes from `sdk-v*` git tags, not from `pyproject.toml`.
  CI jobs that install the project now fetch full git history (tags).
  See `docs/contributing/sdk-release.md`.

### Fixes
- 4xx API errors are no longer retried by the UI, and a record that 404s
  stops polling, so "not found" pages render immediately instead of after
  ~7s of backoff.

## v1.0.6 — packaging fix (2026-08-16)

### Fixes
- `civex-plugin-sdk` was declared as a hard runtime dependency of `civex`
  in `pyproject.toml`, but was never published to PyPI in its own right.
  Since pip cannot resolve a nonexistent dependency, every
  `pip install civex` / `pipx install civex` since v1.0.5 shipped silently
  fell back to the last version that *did* resolve (v1.0.4) instead of
  installing the version actually requested, with no error shown. Fixed by
  bundling `civex-plugin-sdk` with `civex` itself instead of depending on it
  externally: its source is vendored directly into the `civex` wheel
  (`[tool.setuptools.packages.find]` / `[tool.setuptools.package-dir]` in
  `pyproject.toml`) for `civex`'s own imports, and a prebuilt SDK wheel now
  ships as package data at `civex/_vendor/sdk/` so subprocess-tier (Tier 1)
  plugins — which run in their own separate `uv run --no-project`
  environment per plugin — can resolve `civex-plugin-sdk` from this install
  instead of needing it on PyPI or a sibling dev checkout
  (`subprocess_runtime.py`'s `_bundled_sdk_wheel_dir()`).

### Known limitation
- This is a stopgap, not the real fix: every `civex` release now carries
  its own frozen copy of whatever SDK version was current at build time,
  rather than plugin authors being able to depend on `civex-plugin-sdk`
  independently or find it on PyPI. Publishing `civex-plugin-sdk` to PyPI
  as its own project is still separate, not-yet-done work. See
  [`docs/contributing/release.md`](contributing/release.md).

## v1.0.5 (2026-08-16)

### Breaking
- Schema and field `name`s are now slug-validated on create/rename
  (`^[a-z_][a-z0-9_]*$`); a new, optional `label` carries the free-text
  display name instead. Existing names created before this change keep
  working — `civex schema lint` reports any that don't conform.

### Features
- **Views** — save a column/filter/sort selection against a schema as a
  named view (web UI: column picker, AND/OR filter builder, live
  preview); export as CSV/JSON via the web UI or `civex view export`,
  with any file/file_list columns bundled into a zip. Columns can join
  one hop through a `reference` field (e.g. `customer.email`). A
  top-level **Views** page lists every saved view across all schemas,
  and a **Views** button on a collection's record list jumps to the
  views for whichever schema is currently filtered.
- **Analytics dashboard** — filterable, time-bucketed charts for data &
  schema growth, workflow reliability, AI usage, and the activity/audit
  trail, behind a shared URL-synced filter bar.
- **Advanced record filtering** — multi-operator, AND/OR grouped filters
  for record queries (web UI and API), plus a reusable search picker for
  reference-field and parent-record selection.
- **Soft-delete everywhere** — schemas, collections, and records now move
  to Recently Deleted instead of being removed outright, with restore and
  a typed-confirmation + blast-radius warning before cascading deletes.
- **Filename templates** — a `filename_template` restriction on
  `file`/`file_list` fields resolves a per-record download name from
  other field values; reflected in the record API's `resolved_filename`,
  single-file downloads, and bulk zip export.
- **Guided import wizard** — import a folder of files or a spreadsheet
  into a collection through a step-by-step wizard.
- **Change history everywhere** — schema and record detail pages show a
  collapsible change history; the audit log is also exposed via HTTP API.
- **Tier 2 container plugins** — `docker run` execution with memory/CPU
  limits and a timeout/kill wrapper, plus starter Dockerfiles + language
  shims for Go, Python, Rust, R, Java, and C/C++.
- Workflow YAML editor now autocompletes plugin ids, config keys, and
  step output references.
- Navigation restructured around researcher tasks (Collections, Views,
  Schemas, Workflows, Runs, Analytics) instead of raw database tables;
  Runs rebuilt as a readable audit trail.

### Other
- Internal data-model hardening, applied automatically via Alembic on
  upgrade: composite FK enforcing record parent/dataset consistency,
  normalized `workflow_jobs.step_executions`, referential integrity for
  `display_field`, and a `search_vector` trigger fix.
- Dark mode via token overrides; hardcoded color literals swept from the
  frontend and lint-blocked going forward.
- Broad frontend UI-primitive consolidation (Page template, Field/Input/
  Select/Checkbox, ConfirmDialog, Modal, Toast, IconButton, DataTable)
  applied across every route, plus aria-live regions and dialog semantics
  for sync/job/empty states and panels.

### Installation
See [README.md](README.md) for `pipx` install instructions.

## v1.0.4 (2026-07-16)

Consolidated summary of everything shipped since the original v0.0.3
alpha release (see `git log v0.0.3..v1.0.4` for the raw commit history).
Despite the version number, this is still an alpha release — see
PRODUCTION_READINESS.md for what's blocking a real 1.0.

### Breaking
- `civex dataset` CLI command renamed to `civex collection` (underlying
  service/module names are unchanged; update any scripts that call
  `civex dataset ...` directly).
- License changed from the original "Civex Freeware License" to a new
  "Civex Software License Agreement" — review terms before upgrading.

### Features
- **AI assistant** — `civex ai` configures a provider (Anthropic, Groq,
  Gemini, Ollama, or any OpenAI-compatible endpoint); a chat panel in the
  web UI can inspect and act on schemas/datasets/records via tool calls.
- **Desktop app** — `civex-desktop` packages civex as a native tray
  application (PyInstaller, cross-platform builds attached to GitHub
  releases), with open/recent-project UI and local file logging.
- **Database migrations** — Alembic-managed schema migrations
  (`src/civex/db/migrations/`), applied automatically on connect;
  `civex db current` / `civex db migrate` for manual control.
- **Structured logging & telemetry** — structlog-based JSON logging with
  secret redaction, and opt-in Sentry error telemetry.
- **Local server hardening** — `LocalGuardMiddleware` adds DNS-rebinding
  and CSRF defenses to the loopback-only dev server.
- **CivexHub remote sync** — SSH transport, multi-volume support, and UI
  parity for pushing/pulling to a bare civex repository. (CivexHub was
  later split out of this repo entirely — see CIVEX-13 — so this is the
  last entry here that touches it.)

### Fixes
- Creating a schema with a duplicate name no longer fails incorrectly.
- Plugin/workflow restore silently returning 0 on Windows.
- Various remote sync fixes.
- Terminal router now guarded behind a Unix platform check (it didn't
  work on Windows).
- Frontend build reliability in CI (esbuild `ETXTBSY` on Linux, a
  cross-platform shell for the build step).

### Other
- Expanded automated test suite (~32% coverage, CI-gated at 30% — see
  `docs/contributing/testing.md`).

### Installation
See [README.md](README.md) for `pipx` install instructions.
