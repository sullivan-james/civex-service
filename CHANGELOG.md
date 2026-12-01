# Changelog

One section per tagged release: `## vX.Y.Z — <label> (YYYY-MM-DD)`. Every
`v*` tag must have a matching entry here *before* the tag is pushed —
`.github/workflows/release.yml` fails the release job if it's missing (see
PRODUCTION_READINESS.md §4a). A pre-release tag (`v1.3.0rc1`) may use the
final version's entry or `## Unreleased` instead of one of its own. The version itself has one source of truth,

## Unreleased

- **Unsaved workflow changes are not lost by a click.** Leaving the
  workflow editor with unsaved changes asks first ("Leave without saving?"),
  as does closing or reloading the tab; its own tabs and parts never ask.
- **What a workflow changes, in plain words.** A code step shows "Changes"
  among what it gives, and Apply says which steps it saves changes from. The
  Test pane and a run's page say what is changed ("Creates 14 Selection
  records · Updates Status on 1 Recording · Attaches 2 files · Deletes 1
  Recording"), and View opens a table per kind of record with old → new.
- **Fields are chosen, not typed.** A step setting that names a field of
  the record (the Files step's "File field", Set fields' "Fields to set")
  lists the fields of the kind the workflow runs on, by label; until that
  kind is chosen it says so instead of offering a text box. "Fields to set"
  takes a value or a copy of another field for each. The Files step no
  longer shows an input to fill in: it says it gets the files chosen when
  the workflow is run.
- **Choose a step's kind as you add it, anywhere.** "Add a step", and a "+"
  before each step, open a searchable list in place: Code file, Apply
  changes, your step folders and the built-ins, each with a line on what it
  does. Picking makes the step already of that kind and opens it; Cancel
  makes nothing. A new step is wired on its own; the steps around it are
  left as they were. A step with no kind (only from a hand-written file) is
  shown as broken until it is given one.

- **One progress bar per action.** Deleting, restoring, moving and changing
  many records shows one bar that fills once, start to end, through all the
  action's stages, with a mark where each stage ends; the label says which
  stage it is in, a stage that can't count yet shimmers only its own stretch,
  and the bar never goes back. It moves every few hundred records, not every
  5,000. In a host's page the bar stays at the bottom of the window. The
  progress answer (`GET /file-access/progress/{id}`) adds `overall` and
  `stages` (additive; `null` and `[]` for work that declares no stages).

- **Code steps propose, Apply changes writes.** A code step (`run:`, `file:`,
  `uses: ./folder`) no longer writes to the project: what it leaves in
  `changes.json` is checked when it ends and held. A new built-in, **Apply
  changes** (`plugin: civex.apply@1`), writes everything held so far, in step
  order, through the run's account (validation, history, triggers). Apply is per
  record; a later code step sees what an earlier one asked for before Apply, and
  `civex records find`, child records and built-in steps see it only after. A
  test shows what each step would change, and a test up to one code step says
  "Not written until Apply". The builder shows Apply as a card and says "Doesn't
  see the changes above until Apply." on a step that comes after code with no
  Apply between. A host's run token for a step is read only;
  `HostTrialRecord.unapplied` (default false) is new and additive.

- **One run page.** A run, made here or by a host, has one page: who started
  it, how long it took (and, on a host, its runner minutes), each step with
  how many records it went through and how many failed, what a step was given
  and gave (on many records, a failed one first), what the run changed (counts
  per kind, the fields it set, the first records with before and after), and
  Undo, which says what it would put back first and undoes the whole run as
  one event in history, on a host too. An undo does not start the undone
  workflow again (other workflows watching those fields still start, and say
  what they followed). A workflow that asks for files or
  values before it starts on a record asks on a page of its own; one that asks
  nothing starts at once. On a host a step's time is its own: the wait for a
  runner and the getting ready are said apart ("waited 40s for a runner ·
  prepared in 12s").

- **A test as it goes.** While a workflow is tested, each step's card says
  where it is: Waiting, Waiting for a runner…, Preparing… (first run only)
  while a Prepare box is built, Testing… with its time, then ✓ or ✗. The Test
  pane shows the last lines the open step has printed so far (or the running
  step's). A step whose Prepare box has been built is tagged "prepared" until
  that text changes. A local test is followed by a word the page names
  (`watch` on try-many, `GET /workflows/try-many/{watch}/steps`); a host is
  told each step's change through `try_for_host(on_step=...)` and answers it
  on the trial as `live`.
- **Values asked for at start.** A workflow's `inputs:` can declare plain
  values with a default (`cutoff: {type: value, default: 40}`); steps read them
  as `__input__.cutoff`. The builder has **Asks for** in Start; Run on a record
  and Run workflow on N ask for them, filled in with the defaults; the Test pane
  has a field for each, and a test with other values is out of date. The API
  takes them as `values` on run, run-many, try-many and trials, checked against
  what the workflow declares. On a host, `POST /workflows/{name}/run` no longer
  passes a raw `inputs` object on: send `values`.
- **A step's code in a file.** `file: clean.py` runs a file of the
  workflow's folder by its extension (`.py`, `.R`, `.js`, `.jl`, `.sh`), in that
  language's pinned image unless the step or the workflow names one. A host
  writes that image into the saved workflow. The builder asks a new code step
  for its language or a file name, starts the file with working code, and names
  the step's card after the file; a new code step no longer sets an image for
  the whole workflow.
- **Build and Test, side by side.** A workflow's Steps tab is split: Build
  on the left, where a step's settings open inside its card, and a Test pane
  on the right, headed "Test run · nothing is saved", with the record to test
  on, **Test**, what the test would do and the open step's output and log.
  Test results always say what would happen ("Would create 3 Calls"); the
  strips between cards are marked "test". Below 1280 px wide the two stack.
- **Test on a made-up record.** "Make one up…" under "Test on:" opens the
  record form for the workflow's kind in the Test pane. The test makes the
  record inside itself and keeps nothing, and nothing its making would start
  is counted.
- **A made-up record is the tester's.** Making one up asks for your own right
  to add that kind of record in the collection (and to add files, when it
  carries any), not the workflow's, so a workflow that only reads can still be
  tested on one: "You can't add Selections here, so you can't make one up to
  test on." The workflow then runs as itself, as before.
- **Prepare.** A step that runs in an image has one Prepare box, above its
  code: a shell script run once on top of the image and reused for every
  record (`setup: |`; a list is still read as its lines). It runs as one
  script that stops at the first failing command, here as on a host. If the
  workflow's folder holds `requirements.txt`, it is installed after it, and a
  change to it prepares the image again.
- **A test where a host runs it takes files.** The files a workflow is started
  with and a made-up record's files are stored first (`PUT /files/batch`,
  streamed), each once while the page is open, and the test names them:
  `POST /workflows/trials` takes `inputs` (`{input: [file refs]}`) and file
  values in `made_up.data`. A file that isn't here, or isn't the caller's to
  read, is a 422. Start files sent to `POST /workflows/try` and `try-many` as a
  form are now streamed to storage instead of read into memory.
- **A step's inputs are slots.** Each input reads "contour: [ table from Read CSV · 139 rows ▾ ]";
  the slot opens a menu of what is available, grouped by where it comes from ("From the record",
  "From Read CSV", "Given at start"), each with its kind and a short preview. "+ Add input" picks
  from the same menu and names the input after what was picked; a slot whose step has not run on
  the sample says "waits for Read CSV". Values a workflow asks for at start can now be chosen as
  inputs. Paths such as `$CIVEX_IN/…` no longer show in the menu.
- **What passes between two steps is a strip of its own.** Between two cards a slim strip has
  a chip for each thing the upper step gave on the sample ("table · 139 rows × 5 cols"); a chip
  opens a preview inside the strip (a table to scroll, the file names, the value). It also says
  what a code step did to records ("changes 56 fields on 2 Selections") and what it left that
  is not a result ("also left: x.csv"). Nothing extra shows before a Run.
- **"Use a sample instead" is gone.** A step's inputs come from the real step before it, run on
  the sample; the made-up input, its badge, `POST /workflows/stand-in` and `stand_in` on
  `POST /workflows/sources` are removed. So is the "Move to a file" button: inline code shows
  "Put this code in a file in the step's folder."
- **A step is edited on the workflow's page, beside the pipeline, and a Run is shown live.** A
  card's Edit opens its settings, code and result in a panel next to the steps (under them on a
  narrow screen); there is no separate step page. While a Run goes, the cards it covers read
  Running with a timer; when it ends each shows its time or the first line of why it failed and
  the strips between them fill in. Run all is one trial of every step, as a real run is, so a
  later step sees what an earlier one wrote. The open step shows what it gave (first rows, file
  names) and what it printed.
- **Code a step can start from.** "Start from working code" (or "Insert reading/writing code"
  once there is some) writes code for the step's own Gets and Gives in its language (Python, R,
  Node, shell; the language's own library only): a table read with `csv.DictReader`, files
  listed, a value read, each result written under its name, with a comment naming each. It
  follows the inputs as they change and never replaces what is written. The folder names
  (`CIVEX_IN`, `CIVEX_OUT`) are said only in "How your code reads them" under the code.
- **A workflow started with files can be tested.** When the first step takes files given at
  the start, the sample line asks for them ("Add files · Selection tables", by picking or
  dropping), keeps them while the page is open and gives them to every Run; without them Run
  says "Add the files this workflow is started with." `POST /workflows/try-many` as a form now
  honours `only_step`.
- **Run from the records list starts at once, and a bar shows how it goes.** Picking a workflow
  for the selected records starts it (no Run on… page; `/workflows/{name}/run` is gone; from 500
  records the menu says "Runs on 1,200 records"). A slim bar above the records has one line per
  run you started: the workflow, its state in words (Queued, Waiting for a runner, Preparing,
  Running, Done, Failed, Stopped), "37 of 120 records" or "chunk 2 of 5", how many failed, Stop,
  and a link to the run. More than three fold into "2 running · 1 waiting". A finished run
  fades, a failed one stays until dismissed, the records are read again when a run ends, and a
  reload picks up your runs that are still going. A host says where a live run stands and whose
  it is through new optional `HostRun` fields (`stage`, `mine`, `failed`, `chunks_done`,
  `chunks_total`; the same on `GET /runs`).
- **An error answer is always said in words.** Whatever shape `detail` has (text, a workflow's
  problems per step, a request that did not fit), the app shows its message and never a bare
  "HTTP 422". A problem a Run finds in one step is shown in red on that step's card with a link
  to fix it, and the sample line says "Can't run: 1 step needs fixing".
- **One page for a workflow.** `/workflows/{name}` is the pipeline you look at and the one you
  change: tabs Steps · Runs · Settings, with Start, each step and the sample as subpages
  (`/start`, `/steps/N`, `/sample`). Save and Discard appear once something has changed, and
  saving stays on the page. The YAML is "See as text" in the page's menu instead of a mode
  switch; the on/off switch is beside the title; sharing and "Starts by itself" are under
  Settings. `/workflows/{name}/edit…` redirects.
- **A workflow is tested on one named record, with one Run.** The editor says "Testing on
  *2021-02-18_0810*" (the record you last used for this workflow, else the newest one that holds
  what the workflow starts on; "Choose…" is a page) and never "the latest Recording". Run all
  runs every step on it and each card has its own Run (up to that step); nothing is changed by
  a Run and nothing runs by itself. Each card shows whether it ran, how long it took, or the
  first line of why it failed, and between two cards one line says what the upper step gave
  ("table · 4 rows × 11 columns", "3 files", "Annotation: Y", "1 Selection added, 3 changed"),
  opening to the first rows, the file names or the value. After an edit the results are greyed
  and marked out of date until the next Run. The header's Try button, the "Try it" tab and the
  "N match now" figure are gone, the first line reads "Runs on Selections · when you start it,
  or when Contour File changes", and the workflow page no longer offers Run on…: many records
  are run on from the records list.
- **Run and Try logs are short.** The engine's lines are plain words with no level column or
  module name, and it no longer announces the order, each step's start or the end. A table step
  says "Read 4 rows and 11 columns from selections.txt"; Save as records says "Saved Selection:
  1 added, 3 changed, 0 unchanged" and names skipped rows once ("Skipped 4 rows: Field
  'annotation': 'no' must be one of: Y, M, N (rows 1-4)") instead of a line per row and the
  list again. A failed commands step ends with the file and line it stopped at. The same line
  in a row is written once with "×N", and lines that differ only by a record id count as the
  same. What a host's runner did on the way (a reused sandbox, a restored cache) is shown only
  for a step that failed, and a run's whole log leaves out what its steps already show.
- **The workflows list says what starts each one, in words.** "When a Selection's Contour File
  changes" in place of `record_updated on Selection (contour_file)`; a long description is cut
  to one line so the other columns stay on screen, and a row opens the workflow. The examples
  are offered once, under New workflow.
- **A workflow a host has stopped says so.** A host that stops starting a workflow by itself
  (after repeated failures) reports it through `Project.hosted_runs` (`StopsWorkflows`:
  `stopped()`, `start_again(name)`); the list and the workflow's page show "Stopped after 5
  failures · Start again" (`stopped` on `GET /workflows`, `POST /workflows/{stem}/start-again`).
- **Run on… counts only the kind the workflow works on**, not every record of the collection.
- **Where a host tries workflows on its own runner, the in-process routes refuse.** `POST
  /workflows/try` and `/try-many` answer 501 there and point to `POST /workflows/trials`: the
  two paths did not run a commands step the same way.
- **Saved test cases are gone.** `civex workflow test`, `_civex/workflow-tests/<name>.yaml`,
  `GET`/`PUT /workflows/{stem}/tests` and `POST /workflows/{stem}/tests/run` are removed, and so
  is the editor's Test cases box. A workflow is checked by running it on a sample record
  (`civex workflow try`, Run in the editor), which keeps nothing.
- **Settings a workflow asks for have defaults.** A `value` input in `inputs:` can carry a
  `default:`; a run that is not given it uses the default, and a step reads it as
  `inputs: {threshold: __input__.threshold}` (`$CIVEX_IN_THRESHOLD`). A threshold is changed
  per run without editing the workflow.
- **A failed run says where it stopped.** The run's detail (`GET /runs/{id}`) carries
  `failed_at: {step_id, file, line}`: the first step that failed and the last file and line its
  error or log names (a Python traceback, a compiler's `main.c:12`, a stack frame).
- **Undo a workflow run.** `GET /runs/{id}/undo` shows what undoing a run would do (changes
  put back, fields, records, those that met a later edit) and `POST /runs/{id}/undo` does it, as
  one new event in history that can itself be undone. It is the bulk-edit undo applied to the
  batch the run's writes were logged as; the plan's `batch_id` lists each record's changed
  fields at `GET /audit/batches/{batch_id}`. A run that wrote nothing answers 404.
- **Workflows saved with a Table step's `field:` keep loading.** On read, `config.field: X`
  becomes the step's input `files: __record__.X` (unless it already has one) and is written
  that way on the next save, the old text kept as `.bak`. A setting a step does not take now
  says to remove it or rename it to one it accepts.
- **A CSV a commands step gives keeps its types, and a skipped row is never silent.** A table
  written to `$CIVEX_OUT/<name>.csv` is read with the column types a table read from a file
  has, so later steps see numbers. Save as records converts a text cell to its field's type
  (`"1"` to 1, `"1.5"`, yes/no, dates; blank cells are left out), and a cell that cannot
  convert skips its row. A step that skipped rows warns "11 rows not saved: ..." with the first
  reasons, in the step, the Try and the run.
- **Files that are not text in a workflow's folder.** A JAR, a model or any other file can
  sit next to the scripts, uploaded in the Files panel (`PUT /workflows/files/{path}`,
  streamed) and seen by every step at its path. Text or not is decided by what a file holds,
  never its name: text stays editable, the rest can be downloaded, replaced or deleted. On a
  machine it is a plain file in the folder; on a host the bytes are in the object store by
  hash, the library version holds only path, hash and size, and the bytes are freed once no
  version names them. They travel with the workflow (publish and install). A file may be up
  to 100 MB and a workflow's together 500 MB (`[workflows] max_file_mb`, `max_files_mb`);
  over a limit the answer is 413 and says the limit in MB.

- **A terminal in a commands step, and a few one-liners.** A step can open a
  shell in its own environment with its `$CIVEX_IN` as the last Try left it
  (local only, `/terminal/step`). The file-name pattern shows which record each
  example file would attach to (`POST /workflows/preview-files`, the save step's
  own matching). The Start card says how many records match now, that schedule
  times are UTC and, when a host sets the `host_rights` feature, that it runs
  within the repository owner's rights. A step run in a container now sees its
  `$CIVEX_IN` folder.

- **A commands step gets and gives files, one folder each.** What a step gets
  (`inputs:`, now also `__record__.<field>` for a field or file of the record)
  is in `$CIVEX_IN`, and what it gives (`outputs:`) is in `$CIVEX_OUT`, in the
  same shapes: a value is the text file `<name>`, a table the CSV `<name>.csv`,
  files the folder `<name>/`. A small value is also in `$CIVEX_IN_<NAME>`, else
  the path is. A declared output that is missing fails, naming it; anything else
  left in `$CIVEX_OUT` is scratch, and the run lists its names. **Removed:**
  `civex output` and `civex output get`, `$CIVEX_OUT/tables/` and
  `$CIVEX_OUT/sets/`, and `{"output": ...}` in a step's answer. A step's request
  carries `inputs` as a manifest of what was staged.

- **Tables and files in steps.** A table can be split on several separators
  (`delimiters`, `merge_delimiters` on `civex.table`; the import preview takes
  them too), and a save step takes `optional_columns`: a missing column that is
  not optional fails by name. A commands step can give a set of files
  (`$CIVEX_OUT/sets/<name>/`), looped over with `for_each` (`$CIVEX_ITEM_PATH`).
  Save as records is described more shortly and its settings renamed (Match
  records by, Attach files to field, Rows already saved).

- **Steps can loop and declare outputs.** A commands step may say
  `for_each: <step>.<output>` to run once per row of a table, element of a
  list or line of text an earlier step gave (`$CIVEX_ITEM`,
  `$CIVEX_ITEM_<COLUMN>`, `$CIVEX_ITEM_INDEX`), and `outputs: [name, ...]` to
  promise the names it gives (a missing one fails the step naming it). A Try
  and a host's trial accept `only_step` to run one step on the outputs the
  last Try kept for the steps before it (`try_for_host(only_step=...)`,
  `TrialRequest.only_step`). In the editor each commands step has **Run this
  step**.

- **Try shows what a workflow would change.** In the editor, **Try** (not
  automatic any more) runs the workflow on the chosen records, or the latest
  five, and shows per record each value as now and after, records it would
  add or delete, the files it would add, replace or remove (name, kind, size,
  and a look at small text and images), `civex warn` and `civex fail` notes, each
  step's output and environment, and a record left out because a file is not on
  the host yet. Nothing is saved. Answers are capped (50 records, 100 values
  each) and say how much more there was. A host's trial may now also send
  `previews`, `more_fields`, `more_changes` and steps' `log`, `warnings` and
  `environment`, all optional.

- **The workflow editor: When, On what, Do.** The builder is three sections.
  *When*: a record added or changed (and which fields), or a schedule (every
  hour, day or week in UTC, or a cron text). *On what*: the kind of record, the
  filter a schedule starts on, and the child records each step is given with
  their files. *Do*: steps that run commands in an Environment (Python, Java, R,
  Node, or an image of your own) with setup lines and the files they are given,
  next to the built-in and folder steps. Problems show beside their field before
  saving. Editing the form or the YAML keeps the other in step, and keys the
  form doesn't know are kept. The on/off switch is gone from the editor (it is
  in Settings).

- **Workflow pages, and a Run on… page.** The workflow list shows each
  workflow's last run, a quiet "Off" for disabled ones (the switch is in the workflow's Settings tab), and
  examples to start from. A workflow's page lists its recent runs. "Run on…" is
  a page, not a popup: records ticked in the explorer (or everything its query
  shows) arrive with their count, or are chosen there by collection or by
  pasting IDs; afterwards it lists the records it skipped and why, with "Run
  again on skipped".

- **One run page, with a log for each step.** A run has one page, whether it ran
  here or on a host: the "View run" hop to a second page is gone. The page
  lists each step with what it printed and, for a host's runs, what the host
  did for it (cache restored, warm sandbox reused, what an install printed).
  A step that failed opens by itself. A host passes `HostStep.log` and
  `HostStep.notes` (at most `MAX_STEP_LOG_LINES` each); both default to empty,
  and `steps[].log` and `steps[].notes` are on `GET /runs/{id}`. A local run's
  failed step now keeps its output with the step. Run status and action words
  are the same on every run screen: Waiting, Working, Done, Failed, Stopped;
  Stop, Run again, Run again on failed, Run fresh.
- **Undo a workflow run, and undo everything after a point.** A workflow run
  in Activity can now be undone as the one batch it is (it was refused
  before: only bulk edits, deletes and restores could). New "Undo after" on
  every Activity line rolls the project back to that moment: every record
  change after it, by anyone, narrowed by the page's filters, is undone as one
  new entry (`kind` `undo`, itself undoable). Later edits are overwritten; a
  preview says how many changes, records and fields first, and lists what is
  not undone (structure and other non-record changes). New routes:
  `GET /audit/revert-after?anchor=` (preview) and `POST /audit/revert-after`.
  The undo is saved a chunk at a time (`revert_after_chunks`), so one stopped
  half way keeps what was done and running it again finishes it. Each record
  also nets out by its oldest change in the undo (made then edited: deleted),
  where a batch undo used to report the edit as left.
- **Run a workflow on more than 50 records.** In the records explorer, "Run
  workflow" now stays available with "select all N matching" on: it confirms
  the count, then runs on every record the list shows (up to 100,000; more is
  refused, narrow the filter). `POST /workflows/{name}/run-many` takes either
  `record_ids` (now up to 2000) or the list's query (`schema_name`,
  `collection`, `filter`, `search`, ...). The matching records are read a page
  at a time and runs are queued 500 at a time. A `batch` workflow gets runs of
  up to 10,000 records instead of one run per record. The answer adds `runs`
  and `records` (`started` lists the first 500). A host that makes the runs
  itself is handed runs of up to 10,000 record ids; `civex.workflows.host`
  also exports `matching_record_ids`, `count_matching` and `regroup` for a host
  that resolves a filter on its own routes.
- **Warnings on a host's runs.** A host that makes runs itself can pass
  `HostRun.warning_count` and `HostRunDetail.warnings` (`HostWarning`: message,
  record id, step; at most 100). The runs list shows "completed with N
  warnings" and the run page lists the warnings by record, as the local runs
  list does. Both default to none.
- **Upload to host, per file field.** A `file` or `file_list` field can be set
  not to upload (`restrictions: {upload_to_host: false}`, a switch in the field
  settings; on by default). Devices then never send that field's file bytes to
  the host during sync, while the record and the file's details (name, size,
  hash, who holds it) sync in full. The setting is schema structure: it syncs
  with the schema and needs the right to change structure. Such files show as
  **Kept on devices** (a `kept` file location and place, `files_kept` in sync
  status) instead of missing or arriving, and are left out of `civex files
  missing`. A workflow step that declares such a file in `files:` (or any file
  whose bytes the host lacks) skips that record with a warning ("<file> isn't
  on the host") and the run completes with warnings. Runs on a device that has
  the file are unchanged. A host that serves civex's own routes needs no
  change.
- **`civex warn` and `civex fail` in `run:` steps.** `civex warn "message"
  [--record ID]` flags something and lets the step go on: the run, when it
  ends, is **completed with warnings** (a run outcome of its own,
  `outcome: completed_with_warnings` and `warning_count` on a run, a `warnings`
  field to filter the run list by, shown differently in the run list and on the
  run page, which groups notes by record). `civex fail "message" [--record ID]`
  stops the step and fails the run with that message instead of "exited with 1".
  Notes that name a record are listed by `GET /jobs/warnings?record_id=ID` for
  showing beside it. A lookup with `missing: skip` that leaves a record out now
  leaves a warning for it. The steps write to `changes.json` and civex reads it
  after the step, so a host that runs steps elsewhere needs no change. A warning
  or failure never blocks, holds back or rolls back the save that started the
  run. New table `job_warnings` and column `workflow_jobs.warning_count`.
- **Reusable steps: `step.yaml` and `uses: ./folder`.** A folder of the
  workflow's files with a `step.yaml` (`name`, `description`, optional `image` and
  `files`, `options` of type string, number, integer, boolean or choice, and
  `run`) is a step other steps can use: `uses: ./folder` with `with: {...}` runs
  its commands in that folder, the options (defaults filled in) arriving as
  `$CIVEX_PARAMS`. `with:` is checked when the workflow is saved (unknown key,
  wrong type, missing required option, no `step.yaml`), and a step can't combine
  `uses:` with `run:`. It becomes an ordinary `run:` step before anything runs,
  so local runs, `civex workflow try`, jobs and a host's runner need no change.
  The builder shows the options as a form (`GET /workflows/{stem}/step-folders`).
  `uses: owner/repo/folder@v1` is understood but refused ("not supported yet")
  unless the project has a `StepSource` (`Project.step_source`), which a host can
  supply to hand over a referenced folder's files.
- **`run:` steps can see the project's shape, find records and delete.** `civex
  schemas`, `civex schemas get NAME` and `civex collections` read what civex
  stages beside the records (`$CIVEX_SCHEMAS`, `$CIVEX_COLLECTIONS`: the schemas
  with their fields, and the collections the run may write to).
  `civex records delete ID...` deletes records the step was given, applied at
  the Apply step through the normal path (validation, history, triggers, the account's
  permission); the workflow lists `delete` in `needs.capabilities`.
  `civex records find SCHEMA [--where f=v] [--limit N] [--fields a,b]` reads the
  project's records live, as the workflow's account may read them, over a unix
  socket (`$CIVEX_SOCKET`, set only when `needs.capabilities` lists
  `find_records` or `read`): one request per connection, line-delimited JSON,
  pages of at most 500 records and 8 MiB. The local runner serves it; a host with
  its own runner calls `workflows.host.serve_find(request, path, run)` around the
  step's process and relays the socket (`find_wanted(request)` says whether to).
- **Custom plugins are gone: custom code is `run:` command steps only.** A
  plugin that is not one of civex's own, a `script:` step, a `cmd:` step and an
  image step with no commands are refused when a workflow is saved, run or
  installed ("custom plugins were removed; write this as a `run:` step",
  `docs/guides/steps.md#from-a-plugin`). Removed with them: `_civex/plugins/`,
  `civex plugin ...`, `GET /plugins` and the plugin editor, container plugins,
  the `civex-plugin-sdk` package, the `plugin_editor` and `plugin_install`
  features, plugins in bundles and in the library (a migration deletes the
  library's plugin items), `civex doctor --fix`, the step templates, and the
  AI's `save_plugin`. `GET /steps` lists the built-in steps; the step timeout
  is `[workflows].step_timeout` (was `[plugins].default_timeout_seconds`);
  `PluginExecutionError`/`PluginTimeoutError`/`PluginContractError` are now
  `StepExecutionError`/`StepTimeoutError`/`StepContractError` and the error
  kinds `step_error`/`step_contract_error`; the Analytics widget and route
  "failures by plugin" are "failures by step". Built-in steps are plain
  in-process calls with the run's `WorkflowContext`. A host that lists
  definitions no longer gets `script`/`script_file` per step.
- **Try works where a host runs the workflows.** A host that makes the runs
  (`Project.hosted_runs`) and also has `start_trial`, `get_trial` and
  `cancel_trial` (`TriesWorkflows`) is asked for a trial instead of civex trying
  the workflow in the server's own process, where a step that runs a program has
  no runner. `POST /workflows/trials` takes what `/try-many` takes (the YAML and
  scripts on screen, saved or not; the records, or the latest of the kind) and
  answers at once (202) with the trial's id; `GET /workflows/trials/{id}` gives
  its status and, per record, the steps, the changes it would make, `would_start`
  and the log, and `DELETE` stops one nobody waits for. The Try panel starts a
  trial and polls it, showing the result as it does on a machine. A host's
  trial applies nothing, keeps no artifacts and is limited in time (the host's
  rule). `host.try_for_host` is what a host's worker calls to run one. Try on a
  machine is as before.

- **One run page where a host makes the runs, and a record's runs read there
  too.** A host's runs (`Project.hosted_runs`) may now say what a run came to
  (`counts`), which steps ran (`steps`), which records it did not get done
  (`failed_records`) and what the page may do (`can_cancel`, `can_rerun`,
  `rerun_options` of `only_failed` and `fresh`); a host that also has `cancel` and
  `rerun` gets `POST /runs/{id}/cancel` and `/rerun`, and the run page shows Stop,
  Run again, Run again on failed and Run fresh, the counts ("1 record, 0
  changed"), the steps and the failed records. "View run" is not shown when the
  address is the page you are on. `GET /runs/{id}` may be given the id of a run
  (job) the host made, so a record's "Runs that changed this record" reach the
  host's page. The read-only `/jobs` routes (list, one, count, filter fields,
  failure groups) are now also mounted where a host makes runs, without each run's
  log, step inputs/outputs or trigger detail (those stay with the host); stopping,
  repeating and deleting stay local. A run's log no longer begins with the whole
  workflow definition or the schema-check lines.

- **A workflow can ask for the child records of the records it runs on:
  `children:`.** `children: [selection]` (on the workflow or a step; with
  `record_schema`) stages the selections beneath each run record in
  `$CIVEX_CHILDREN` (`id`, `schema`, `parent`, `fields`), streamed, never held
  in memory. `children: {selection: {where: {...}, files: [table], limit: N}}`
  narrows them and names the file fields whose files are staged (none by default;
  they are at `$CIVEX_INPUT_DIR/<id>/<field>/<name>` and count toward
  `needs.resources.scratch`). More than `limit` (at most 10,000) is an error.
  `civex records list --children`, `records get|set|create --parent` and `file
  get|put` work on child ids, and changes are applied as the workflow's account
  with history. Saving refuses a schema that isn't directly beneath
  `record_schema`. Works the same in a local run, Try and on a host.

- **A job can keep files with its run: artifacts.** `civex artifact upload NAME
  PATH...` (or a plain `$CIVEX_ARTIFACTS/NAME/...` folder) keeps files, with a
  manifest (name, size, each file's path, size and sha256); `civex artifact get
  NAME [DEST]` reads one back in the same job or in a later job of the same run
  (checked against the manifest), and a failed job keeps what it uploaded. A
  run on this device keeps them beside its record, listed on the run's page and
  downloadable as a zip (`GET /jobs/{id}/artifacts[/{name}]`); deleting the run
  deletes them. For a host that makes the runs itself, `HostRunDetail` gains an
  optional `artifacts` (`HostArtifact`: name, size, url), listed with download
  links on its run page; the host chooses where they are kept and for how long.

- **Command steps read records and say what they change with a `civex` command.**
  A command or script step gets `CIVEX_RECORDS` (a `records.jsonl`),
  `CIVEX_RECORD_ID`, `CIVEX_RECORD_COUNT`, `CIVEX_INPUT_DIR`, `CIVEX_PARAMS` and
  `CIVEX_OUT`, and a command steps can use: `civex records list|get|set|create`,
  `civex file get|put`, `civex output name=value`, `civex log`. It reads the
  staged files and appends to `$CIVEX_OUT/changes.json` (one change per line:
  `{"op": "update", "record", "set", "unset"}`, `create` with `kind`,
  `collection`, `parent` and a `ref` later lines name as `@ref`, `attach`,
  `delete`, `warn`, `fail`, `log`; or one JSON list of them); plain files work with no tool (`set.json`,
  `<record id>/<field>.<ext>`). A step's changes are written by the workflow's
  Apply changes step through the run's context (validation, history, triggers), in step order; a step after
  another in a job sees what it set. Named outputs are readable by later steps
  as `<step>.<name>`. The format is `civex.workflows.step_cli`; a host stages the
  command with the SDK (`sdk_files()`, `bin/civex`, which it makes executable
  and puts on `PATH`) and gives each job step its own out folder
  (`JobStep.out`, `out/step-<n>`).

- **Commands share one sandbox, and a workflow can name an image and a cache.**
  Consecutive `run:` command steps are one job: on a host that runs steps in
  sandboxes they run in order in one sandbox and one workspace (files a step
  writes are there for the next), and the first failing step stops the run unless
  it says `continue-on-error: true`. `image:` at the top of the workflow is the
  image of every command or script step that names none (the step's own wins,
  and either satisfies a host that requires one). `cache: {paths: [...], key:
  [...]}` names workspace folders a host keeps between runs, found again by the
  contents of the `key` files. A host opts in to jobs with `StepRunner.run_job`
  (`civex.workflows.jobs` says which steps share one); `civex.workflows.host`
  summaries carry the resolved `image`, `continue_on_error` and the workflow's
  `image` and `cache`. The local runner runs a job in one workspace and keeps no
  cache.

- **Steps can be shell commands, run in the workflow's own files.** `run: |`
  with the commands (and `shell:`, `env:`, `working-directory:`, `image:`,
  `setup:` beside it, as in a CI file; `run:` as a block takes `command:`) runs
  with `bash -e`; stdout and stderr are the log and exit 0 passes. A workflow
  and each step may set `env:` (`CIVEX_*` names are reserved; a script step
  takes it too). Before a shell or script step runs, the workflow's files, the
  text files under `_civex/steps/<workflow>/`, are checked out into its working
  directory, `$CIVEX_WORKSPACE`, with that prefix taken off (the request's
  `workspace` carries them; they are published with the workflow, up to 30 files
  and 1 MB, and `GET /workflows/{name}/files` lists them). A script a step
  names keeps its path; a script finds its helpers in the workspace. A host
  that requires an image requires it on shell steps too. The step SDK
  (`civex_plugin_sdk.step`, standard library only) now imports without pydantic,
  and `civex.workflows.step_sdk.sdk_files()` gives its files for a host to stage
  into a sandbox, so a script step runs in a bare Python image. The workflow
  editor lists the workflow's files, opens them and adds new ones.

- **A script step can name the image it runs in.** `run: {script: steps/x.py,
  image: python:3.12-slim@sha256:...}` is allowed (a step still needs a script,
  an image, or both; `cmd` stays with an image alone). The image is in the step
  a host receives. On this machine a script with an image runs in that image
  when docker is found, with the image's own `python` (it must provide what the
  script imports; add it with `setup:`), and runs under uv as before when not.
  A host that runs steps in containers sets `Project.require_step_image`: saving
  or trying a workflow whose script step has no `image` is then refused, naming
  the step. The workflow templates carry a pinned image on their script steps.

- **A host can make workflow runs itself.** A host that supplies
  `Project.hosted_runs` (`civex.workflows.host.HostedRuns`: `submit`,
  `list_runs`, `get_run`) and offers `hosted_runs` gets "Run workflow" on chosen
  records handed to it: `/workflows/{name}/run` and `/run-many` answer 202 with
  the host's run (`id`, `status`, `url`) instead of running on this machine, and
  the host can refuse with a `ValidationError`. `GET /runs` lists the host's runs
  (`url` is new on a run), and the Runs page shows them with a "View run" link.
  Without the hook nothing changes.

- **Workflows on a host: review fixes.** A script's path is one rule (a script
  file in `_civex/steps`) for publishing, installing and saving; a device
  publishing or withdrawing a workflow or script on a host needs
  `edit_workflows` and its workflow is stored off; an editor save is always the
  newest version, a stale save answers 409 and old editor versions are pruned;
  a workflow runs the script versions it was saved with, and the text a request
  carries wins over a file. A step's request carries the workflow's declared
  `needs.resources` as `context.resources`, and `context.project_folder`; the
  project's cache scope wins over the runner's, and a host with no scope keeps no
  cache. Trials run off the event loop; deleting a workflow deletes its scripts;
  reading workflows needs the whole project.

- **A host with no project folder can edit workflows in the app.** A host that
  offers `workflow_library` (and not `local_workflows`) keeps workflows and their
  step scripts in the project's library: each save, switch on or off and delete
  is a library operation, nothing is written under `_civex`, and trying one
  runs built-in steps in process and program steps on the host's step runner (or
  says there is none). Saving and trying need the `edit_workflows`
  permission. The workflow routes that run or test on a machine stay off, and
  the editor hides Publish and Sharing there.

- **A script step can run on a host with no project folder.** Publishing a
  workflow to the library now publishes the files its `run.script` steps run
  (stored as text, versioned and hashed like the workflow; code, so a server
  must take plugins); `list_definitions` gives each step a `script_file`
  (`path`, `sha256`, `text`, `version`); and a step's request carries the script
  as `script: {path, sha256, text}` for a runner to write out and run. A project
  that has the file runs it from the file. Installing a workflow writes its
  scripts where none is. A host can set `Project.cache_scope` (or give a
  `LocalStepRunner` a `cache_scope`) to name step caches per project; it is also
  in the request as `context.cache_scope`. The workflow editor shows each
  script beside the YAML, and the preview runs what is typed before it is saved.

- **The workflow editor completes names and shows what a step is given.** In
  the YAML, `record_schema`, trigger `schema`, `lookup` `from`/`schema`/`file`
  and `where` keys, `context` values (`kind.field`), `group_by` and `{context.}`,
  `{param.}`, `{out.}` and `{in.}` placeholders complete from the project's
  collections, kinds and fields. Trying a workflow shows, for a program step,
  the `context` values and `lookup` files each record is given, and why a record
  is left out.

- **Getting changes shows how much has arrived.** A pull or a copy of a project
  says how many changes and how many bytes have come, in the app and on the
  command line (`civex sync now` and `civex sync fetch` draw a bar, a moving
  one with a running count where the total isn't known). Working out what a
  bulk delete would take, or what a restore of everything would bring back,
  shows a bar while it counts, and restoring everything shows its progress too.

- **Program steps are safer and fairer to share.** An image must be a plain
  reference; output files that are links or lead outside `out/` are refused; a
  cmd template never re-reads values put into it; a host with no step runner
  refuses program steps rather than running them on its own machine; a server
  drain and a device drain take only their own workflows' runs; groups write to
  their own folders and share one time budget; a lookup matches exactly one
  record; an installed workflow starts off, and its lookups are checked.

- **A host has one module for running workflows.** `civex.workflows.host` lists
  a project's workflow definitions with a stable hash, says which workflows a
  range of the project's changes starts and on which records, gives the next
  time a schedule comes due, and runs waiting runs. A scheduled run can now be
  about the records a schedule's `schema`/`where` selects, or about none (a run
  no longer has to be about a record).

- **A program step can read fields from records above its input and files from
  another collection.** `context: {location: encounter.location}` gives every
  record the field of its ancestor (one query per level for the whole batch);
  `lookup:` fetches a file from another collection keyed on such a value, once
  per distinct value, failing or skipping a record with no match; `group_by:`
  runs the step once per value. Saving refuses a lookup in a collection the
  saver can't read, and the dry run shows what each record was given.

- **Writing workflows is easier.** `civex workflow run --sample N --dry-run`
  tries a workflow on recent records and keeps nothing; saved test cases
  (`civex workflow test`, and a Test cases panel on the workflow page) check
  what it does to a record; `civex workflow templates` offers starting points
  including running sox on attached audio; the API gives record types for step
  code, the templates and the test cases.

- **Program steps can name the files they read, set up their image, keep a
  cache and cap their disk.** `files:` lists the file fields a step is given,
  `setup:` lines are built once on the image and found again by a hash of the
  lines and the image, `cache:` directories are kept per lockfile hash, and
  `needs.resources.scratch` fails a run that uses more disk than it said.

- **A host can run workflows for a project, and read their runs.**
  `workflows.run.run_pending(project, workflows=..., place=...)` drains a
  project's waiting runs with the project's actor and permissions, needing
  neither a folder of workflows nor the local workflows feature;
  `WorkflowJobService.enqueue_run` queues a run over chosen records. Runs now
  report their duration and records touched, and `GET /runs` and
  `GET /runs/{id}` (feature `workflow_runs`) give a small, stable read of them
  with steps and log.

- **A workflow step can be a program.** `run:` takes a Python `script` (with
  `civex_plugin_sdk.step`'s `@step`) or a container `image`, optionally with a
  `cmd` template that runs an existing program (sox, ffmpeg) on each record's
  files and saves the files it writes. It speaks a language-neutral JSON
  contract: records in, `set`/`create`/`files`/`log` changes out. A host can
  supply its own `Project.step_runner`; a step can be previewed without
  committing (`preview_step`).

- **A workflow says where it runs and what it needs.** `runs_on: device`
  (default) or `server`, a `schedule` trigger (cron, UTC) for a host that runs
  workflows, `batch: true` (one run holding every record a push, import or bulk
  edit matched), and `needs` (capabilities, network, secrets, cpu/memory/
  timeout). A device ignores and refuses `server` workflows; capabilities and
  the time budget are enforced locally.

- **A host with files in a bucket no longer builds a new S3 client for every
  request.** Making the client took about 0.3 seconds of processor time, so a
  host serving files from a bucket managed about 3 files a second and held over
  400 MB. One client is now kept for each bucket setting and set of credentials
  (a changed credential makes a new one).
- **Sending files keeps the line full, inside a fixed amount of memory.** Small
  files no longer stop between slices of 4,000 (the next slice is checked with a
  host while the packs of the last are still going), and big files go two at a
  time, their parts sharing one pool of six, so the calls that open and finish a
  file overlap the other file's parts. Files from 8 MiB up go in parts too, where
  the host takes them, instead of as one stream that a slow line holds back. All
  transfers draw on one memory budget per process: 128 MiB, or 64 MiB (smaller
  parts, fewer at once) on a machine with under 8 GB of RAM; set
  `CIVEX_SYNC_MEMORY_MB` to change it. A host should cap each device at two
  pushes and six part uploads at a time.
- **Files come down in packs and in ranges.** Small files were still one request
  each on the way down. A copy now asks the host for up to 100 at a time and
  gets them in one answer, sent file by file in small blocks (the host holds one
  block per request, whatever the size of the pack), and a file of 32 MB or more
  comes in 16 MB ranges, six at a time, written where each belongs and checked
  against its hash once at the end. Files the person may not read are never in
  an answer, and a host without packs, or a host that keeps files in a bucket,
  is asked one file at a time as before. An answer cut short keeps the files
  that arrived whole and fetches the rest alone. A download holds at most about
  48 MB in memory, however many files or how big.
- **A sync with many unsent changes starts sending at once, and says what it is
  doing.** Before the first push it loaded and named every record with an
  unsent change (twice or more per page of changes from the host): 26 seconds
  for 150,000 edits on a local database, minutes on a slow one, with nothing
  shown. It now finds the records above them by id alone (1.2 seconds), and
  skips the check for held changes when there are none. A long pull shows
  "Getting changes from the host", then "Preparing 150,000 changes to send" and
  "Sending changes to the host" with how far it has got, in the app and in
  `civex sync`.
- **Health page, and `civex doctor --repair`.** What `civex doctor` checks (the
  install, the database's tables and columns, dangling references, records under
  a deleted record, files left on drives) is now a Health page in the app, with
  Check and Repair. Repair saves a backup of the database in `_civex/backups`,
  then adds any table or column it lacks (a database stamped up to date that
  never got a change), and is refused while syncing runs. The command and the
  page share one check. A host without a machine of its own gets neither the
  install nor the drive checks, and no Repair. The message shown when syncing
  stops on a database of the wrong shape now points to the page too.
- **Long deletes, restores and moves show how far they have got, and can be
  stopped.** Deleting many records (selected, or a whole collection), restoring
  selected records, permanently deleting and moving records now run a chunk at a
  time like a bulk edit: the status bar shows "12,400 of 50,000", and Stop keeps
  what is done ("Stopped. 12,400 records deleted."). A chunk is whole trees (a
  record and everything beneath it), so another device never sees a tree half
  done, and the history and sync entries are the ones a single request writes.
  A permanent delete now removes a tree deepest first, so a stop leaves the top
  of it whole in Recently Deleted. Deleting or restoring one record with a large
  subtree, and deleting, restoring or permanently deleting a collection or schema,
  show their progress but cannot be stopped: each is one action that is never
  committed in part. The requests are tagged with `X-Civex-Progress` as before;
  without it they answer as they did.
- **Files download several at a time.** The background download of a copy's
  files fetched one file per request, one after another, and committed after
  each. It now takes up to six at once (each still checked against its hash,
  written to the drive by the one thread that owns the store), and confirms
  and commits in groups. On a local host with 2,000 small files and three
  large ones, 31 to 149 files a second. A failure part way keeps every file
  already stored.
- **The file download's total follows the records as they arrive.** It was
  counted once, when downloading began, so a copy whose first records cited 1,000
  files kept showing "of 1,000" after the rest arrived citing 60,000. It is now
  counted again on each pass, and shrinks when files turn out to be here already.

- **Earlier history is read from the server when you look, not downloaded.** A
  copy of a project no longer fetches the history from before it was made: on a
  large project that took a long time, a lot of database space, and held back
  the files. Activity (and a record's History) now shows a button to read
  further back; each page comes from the server as it is asked for and is not
  stored, so the cost follows what is looked at. Only what the device may read
  comes back, and offline it says "Earlier activity is on the server." The
  host API is `GET /audit/earlier` (`before`, `limit`, `under`), and the sync
  status says `earlier_history`. File downloads and the look at the server's
  files no longer wait for history: they start as soon as the copy is done.
  The "Fetching earlier history" step is gone from the app and the command line.

- **Switching project in the desktop app no longer shows the previous project's
  sync.** The app keeps one process and swaps projects in it; the sync status
  (copy, history and file progress, the server's version, connect errors) was
  kept from the project open before, so a new, empty project could read
  "Fetching earlier history" and "ready to use". Each project now starts with its
  own status and its own background sync; a copy still running for the previous
  project finishes into its own database and is not shown. Nothing was ever
  written to the wrong project.

### Upgrading from 2.3

- A code step's changes are written by an Apply changes step, not after the
  step. A workflow saved without one gets one, at load, where its changes used
  to be written: before a built-in that follows code steps, before a code step
  given child records (its own `children:` or the workflow's) after code, and at
  the end when code is last. They are named `apply`, `apply_2`, … (skipping ids
  in use) and written into the file at the next save.
- Apply is per record: a record whose run fails before its Apply now saves
  nothing its code steps asked for (before, each step's changes were written as
  it ended). A `batch` step's failure not tied to one record holds back the
  whole batch.
- A step that uses `civex records find` to see records an earlier step made
  needs an Apply between them.
- `civex records set|create|delete` and `civex file put` in a step still work:
  they write `changes.json` lines, as before. `set.json` and
  `<record id>/<field>.<ext>` are unchanged.
- On a host, a step's run token is read only.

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

## Unreleased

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
