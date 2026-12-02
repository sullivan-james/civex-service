# Workflows

A workflow is a YAML file in `_civex/workflows/` whose steps each run a
[step](../reference/plugins/value_from_filename.md). It runs when a record changes, or
when you start it. Runs are covered in [Automation](automation.md).

## A complete example

```yaml
name: read-sample-time
description: Read the sample's time from its file name.

triggers:
  record_updated:
    schema: sample
    fields: [reading]            # only when reading is set or changed

steps:
  - id: extract
    plugin: civex.value_from_filename@1
    config:
      field: reading
      pattern: '(\d{8}[-_]\d{6})'
      output_type: datetime
      date_format: 'YYYYMMDD[-_]HHmmSS'

  - id: save
    plugin: civex.set_fields@1
    config:
      field: taken_at
    inputs:
      value: extract.value       # <step id>.<output name>
```

Attaching `20240315_093000.csv` to a sample sets its `taken_at` to
`2024-03-15T09:30:00`. [Fill fields from file names](../how-to/fill-fields-from-filenames.md)
walks through it.

## The file

| Key | Required | Means |
|---|---|---|
| `name` | yes | How the workflow is referred to (`civex workflow run <name>`) |
| `description` | | Shown in lists |
| `enabled` | | `false` switches its triggers off: it runs only when someone starts or tries it. Missing means on |
| `triggers` | | When it runs by itself (below) |
| `record_schema` | | Manual runs only on records of this schema |
| `inputs` | | Plain values a manual run asks for (below). Files are asked for by a Files step |
| `steps` | yes | `id`, `plugin`, `config` (the step's settings), `inputs` (other steps' outputs) |

Steps run in dependency order: a step that takes `extract.value` runs after
`extract`. Each step's settings, inputs and outputs are in the
[step reference](../reference/plugins/value_from_filename.md), and `GET /steps`
lists them.

## Triggers

```yaml
triggers:
  record_created:
    schema: sample             # every new sample
  record_updated:
    schema: sample
    fields: [reading, photo]   # only when one of these changed
```

Creating a record also fires `record_updated` for each field given a value, so a
`record_updated` trigger on `reading` covers a sample created with its reading
already attached. You don't need both.

To start one workflow when another finishes, name it. It runs on the records
the other ran on and those it created or updated, keeping only those of its own
kind (`record_schema`): with `when: succeeded` (the default) only after a
success, with `when: finished` either way. If none are left, it doesn't start.

```yaml
record_schema: sample
triggers:
  workflow_finished: {workflow: read-sample-time, when: succeeded}
  where: {field: reading, op: is_null, value: false}   # only these records
```

`where` holds every start that happens by itself (a record added or changed, a
schedule, another workflow finishing) to a filter on the workflow's kind of
record; records that don't match are skipped. Running it by hand runs on what
you chose.

Changes that arrive by [sync](sync.md) never trigger workflows. A chain of
workflows triggering each other stops after 10 hops. See
[Stopping automation](automation.md#stopping-automation).

## Where it runs, schedules, batches and needs

A workflow runs in exactly one place. `runs_on: device` (the default) is what
workflows have always done; `runs_on: server` marks one for a host that runs
workflows for the project. A device leaves a `server` workflow alone and refuses
to run it by hand.

```yaml
runs_on: server
batch: true            # one run per push/import holding every matching record
triggers:
  record_created: {schema: recording}
  schedule: {cron: "0 2 * * *"}   # UTC; needs runs_on: server
needs:
  capabilities: [read, write_records]   # the most its steps may ask for
  network: none                          # or a list of hosts
  secrets: [REPORT_TOKEN]                # server only; the host supplies them
  resources: {cpu: 1, memory: 512m, timeout: 300}
```

`capabilities` and `resources.timeout` (the whole run's seconds) are enforced
wherever civex runs the steps; `network`, `secrets`, `cpu` and `memory` are
requests that only a host that confines runs can honour. civex never starts a
schedule itself: a host asks `workflows.schedule.parse_cron(...).next_after(t)`.

## Steps that are programs

A step may be a program instead of a built-in step. The simplest is a few
lines of shell, as in a CI file: `run:` with the commands.

```yaml
name: transcribe
env: {MODEL: small}                 # every command step starts with these
steps:
  - id: deps
    image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
    run: pip install -r requirements.txt
  - id: build
    image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
    run: |
      python tools/transcribe.py --model "$MODEL"
      echo "$CIVEX_WORKFLOW done"
    shell: bash                     # optional; `bash -e` is the default
    env: {MODEL: base}              # over the workflow's `env`
    working-directory: tools        # optional, inside the workspace
```

The commands are written to a file and run by `bash -e` (stop at the first
failing command), or by `shell:` (a program and a few options, the file's path
added last; `shell: python` runs the text as Python). stdout and stderr are the
step's log; exit 0 passes and any other code fails the step with the end of the
log. The whole text sits beside `run:` the way GitHub writes it: `image`,
`shell`, `env`, `working-directory`, `setup` and `cache` are the step's own
keys. (`run:` may also be a block, `run: {command: ..., image: ...}`.) A shell
step starts with `CIVEX_WORKSPACE`, `CIVEX_WORKFLOW`, `CIVEX_STEP` and
`CIVEX_RUN_ID` set; `env` names starting `CIVEX_` are reserved. The records the
run is on are in `CIVEX_RECORDS` (a file, one record per line, as JSON), and the
step asks for changes with the `civex` command ([Steps](steps.md)); see
[Examples](automation-examples.md).

### A step whose code is a file

Code longer than a line or two goes in a file of the workflow's folder
(`steps/<workflow>/`), named by `file:`. Its extension says how it runs and
where:

| Extension | Runs with | In (when neither the step nor the workflow names an image) |
|---|---|---|
| `.py` | `python` | `python:3.12-slim` |
| `.R`, `.r` | `Rscript` | `rocker/r-ver:4.4` |
| `.js` | `node` | `node:22-slim` |
| `.jl` | `julia` | `julia:1.11` |
| `.sh` | `sh` | none: the workflow's image, or this machine |

```yaml
steps:
  - id: clean
    file: clean.py            # runs `python clean.py` in python:3.12-slim
  - id: fit
    file: models/fit.R
    image: rocker/tidyverse:4.4@sha256:...   # its own image wins
```

A step's own `image` wins, then the workflow's, then the file's. The default
images are pinned by digest; a host writes the one a step runs in into the
saved workflow, so a later civex with newer defaults does not change what a
saved version runs. On this machine a newer civex's default applies at the next
run. `file:` takes no `run:`, `uses:` or `working-directory:`; `setup:` goes
with any step that has an image, the file's included. Java runs from a `.sh`
file (`java Main.java`) in a Java image; any other extension is refused. The
file is not checked to exist when the workflow is saved: a missing file fails
the step when it runs.

### The workspace

Each `run:` step starts in a workspace, `$CIVEX_WORKSPACE`, its working
directory: the workflow's own files, as a tree it may read and write. Those files
live in the library under the workflow's folder, `_civex/steps/<workflow>/`
(`steps/transcribe/tools/transcribe.py`, `steps/transcribe/requirements.txt`),
and the step sees them without that prefix (`tools/transcribe.py`,
`requirements.txt`). They are text files, never binaries: source and build files
in most languages (`.py .sh .r .jl .js .ts .java .kt .c .h .cpp .hpp .go .rs .rb
.pl .lua .f90 .sql`, `Makefile`, `Dockerfile`, `CMakeLists.txt`, requirements and
lock files) and data and settings files (`.txt .md .json .yaml .toml .csv`), at
most 30 and 1 MB together, published with
the workflow and checked out fresh for every step; what a step writes there is
not kept. A step imports its workflow's helpers from the workspace
(`PYTHONPATH` includes it).

### A terminal in a step

**Open a terminal** on a commands step opens a shell in that step's own
environment: its image under Docker, else bash on this machine. It is built by
the same code a run uses, so it has the step's `$CIVEX_IN` as the last Try left
it (a step that gets an earlier step's output needs a Try first), the record's
files, the workflow's files as the working directory and the same variables
(not `$CIVEX_ITEM*`). Nothing the step is told to run is run. It is on this
machine only (the `terminal` and `local_workflows` features), one session for each
person, and ends after 15 minutes without a keystroke or when it is closed.

### Jobs: one sandbox for the commands

On a host that runs steps in sandboxes, consecutive `run:` command steps are one
job: they run in order in one sandbox and one workspace, so a file a step writes
is there for the next (a program built in one step can be run by the next, in the
same environment), and `env` is what the workflow and each step declare. A step
that names a different `image` starts a new sandbox: hand the binary on as an
output (`$CIVEX_OUT/<name>/`, a folder) instead. The
first step that fails stops the job and the run, unless it says
`continue-on-error: true` (it is then reported as failed and the next step runs).

```yaml
name: transcribe
image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
needs: {network: [pypi.org, files.pythonhosted.org]}
cache:
  paths: [.cache/pip]               # folders in the workspace, kept between runs
  key: [requirements.txt]           # files of the workflow's own folder: change one, start empty
steps:
  - id: deps
    run: pip install -r requirements.txt   # XDG_CACHE_HOME is .cache, so pip caches in .cache/pip
  - id: lint
    run: ruff check .
    continue-on-error: true
  - id: build
    run: python tools/transcribe.py
```

`image:` at the top is the image for every `run:` step that names no
`image` of its own (a step's own wins); a host that requires a step image is
satisfied by either. `cache:` is restored before the first step and saved after
the job's steps passed; where it is kept, how much and for how long is the host's
(a device keeps none). Only regular files and folders are kept, not links.

What shares a sandbox: a run of consecutive command steps (in the order they run)
with the same image, with no `group_by`, that don't read each other through
`inputs:` or `if:` (civex needs a step's outcome before the step that reads it).
A built-in step, or a different image, ends the job; the
next commands start from the workflow's files in a new sandbox. A job's steps are
given the records as they were when it began (`$CIVEX_RECORDS`, below), and what
they ask to change is held until the run saves (below). A host's `StepRunner`
opts in with `run_job(job, request, work, timeout)`; one without it runs the
steps one by one.

### Records in, changes out: the `civex` command

A `run:` step is told where its records are by environment variables:

| Variable | What it is |
|---|---|
| `CIVEX_RECORDS` | `records.jsonl`: one `{"id", "schema", "fields"}` per line, as they were when the job began |
| `CIVEX_RECORD_ID` | the record's id, when the step has exactly one record |
| `CIVEX_RECORD_COUNT` | how many records |
| `CIVEX_CHILDREN` | with [`children:`](#children-records-beneath-the-runs-records) only: `_children.jsonl`, one `{"id", "schema", "parent", "fields"}` per line; `CIVEX_CHILD_COUNT` is how many |
| `CIVEX_INPUT_DIR` | the staged files, `<record id>/<field>/<filename>` |
| `CIVEX_PARAMS` | the step's `params` as JSON |
| `CIVEX_IN`, `CIVEX_IN_<NAME>` | what the step gets (`inputs:`): a file, CSV or folder for each name; a small value, or the path of the rest, in the variable |
| `CIVEX_OUT` | a folder of this step's own: what it gives (`outputs:`: a file, a CSV or a folder for each name) and what it changes (the `civex` command, `set.json`) |
| `CIVEX_ITEM`, `CIVEX_ITEM_<COLUMN>`, `CIVEX_ITEM_PATH` | with `for_each:` only: the item, its columns, the file's path |
| `CIVEX_ARTIFACTS` | the job's folder for [artifacts](#artifacts) |

and has a `civex` command on its `PATH` (standard library Python, so the image
needs `python3`; a step with no Python can use the plain files below):

```text
civex records list [--schema S] [--children] [--ids]
civex records get ID [--field F]
civex records set ID field=text field:=json field@=file
civex records create SCHEMA field=value ... [--collection C] [--parent ID]
civex file get ID FIELD [--to PATH]         civex file put ID FIELD PATH [--name N]
civex log MESSAGE...
civex warn MESSAGE... [--record ID]         civex fail MESSAGE... [--record ID]
civex artifact upload NAME PATH...          civex artifact get NAME [DEST]
```

The command never talks to a server: it reads the files above and appends to
`$CIVEX_OUT/changes.json` and `$CIVEX_OUT/files/`. After the step, civex reads
and checks them (a record the step wasn't given, a file that isn't there, an
`@ref` nothing made fails that step with the reason), and keeps them. Nothing is
written yet.

### Saving, and what a workflow may change

A code step never writes to the project. What it asks for is saved when the
run ends (per record, or per chunk for a `batch` workflow), through the run's
own account: validation, history and triggers all apply, and a change civex
refuses (a field that isn't there, text for a number) fails that record. Saving
is the run's last phase, not a step. Before a built-in step that follows code,
or a code step given child records, civex saves what came before so they see
it. A workflow that still lists `civex.apply@1` keeps working; the step is
ignored.

A run saves only what the workflow declares under `may_change`. Without
one, built-in steps (such as *Set fields*) save what they are set to and code
steps save nothing; an empty list saves nothing at all:

```yaml
may_change:
  - kind: book                  # or collection:, or both
    fields: [status, cover]     # left out: every field
    can: [update, add_files]    # add, update, delete, add_files, remove_files
  - collection: loans
    can: [add]
review: true                    # optional: hold the changes for approval
```

`fields` limits updates and file changes; a record it may `add` is added
whole. Each change is checked as it saves, on this computer and on a host
alike. One that isn't allowed is not saved and is listed on the run under
"What changed" as *Not allowed*, with the reason ("changes Total, which this
workflow may not change"); everything else, including the allowed changes of
the same record, still saves. A host's own limits on what a run may do stay
in force on top. In the editor, *This workflow may change…* sets the list,
and *Use what the test changed* fills it from the last test.

With `review: true` a run ends *Waiting for review*: nothing is saved, and the
run page lists what it holds. Someone who may edit records approves (each
change is checked again against `may_change` and their permissions as they
are now) or rejects. Held changes expire after 14 days.

- Saving is per record: a record whose run fails saves nothing of what its
  code steps asked for. A `batch` step's changes are grouped by the record
  they name; a failure not tied to one record holds back the whole batch.
- A code step after another sees what the earlier one asked for (`civex records
  get`, `civex file get`, its `$CIVEX_RECORDS`). `civex records find`, child
  records (`children:`) and built-in steps read the project, so they see a
  change only once it is saved.
- Testing a workflow shows what each step would change, and what `may_change`
  would leave out.

### Warnings and failures

`civex warn "message" [--record ID]` flags something and lets the step go on. The
warning is kept on the step and on the run, and a run that completed with
warnings is shown as **completed with warnings** (`outcome`
`completed_with_warnings` in the API, a `warnings` count to filter the run list
on), not as a clean run. `civex fail "message" [--record ID]` stops the step
(the script, under the default `bash -e`; a script that goes on anyway still
fails afterwards) and fails the run with that message instead of "exited with
1". Changes the failed step asked for are not applied, as for any failed step.

With `--record`, the note is about that record: the run page groups notes by
record, and `GET /jobs/warnings?record_id=ID` lists what runs flagged about one
record, for showing beside it. A lookup with `missing: skip` that leaves a record
out of the step now leaves a warning for it, instead of skipping silently.

Both commands only write a line to `changes.json` (`{"op": "warn", "message",
"record"}`, `{"op": "fail", ...}`), so they work the same wherever the step runs:
a host that runs steps elsewhere only has to ship the step's out folder back, as
it already does.

**A warning or failure never blocks a save.** Workflows run after a record
change has been saved; a note or a failed run is a record of what the workflow
found, and never refuses, holds back or rolls back the change that started it.
(A failed run drops its own writes, as any failed run does.) A check that must
stop an edit is a validation on the schema, not a workflow.

A tool with no `civex` needs only files. In `$CIVEX_OUT`:

- `set.json`: `{"<record id>": {"field": value}}`.
- `<record id>/<field>.<ext>`: attaches the file to that field of that record.
- `changes.json`: one change per line (or one JSON list of them), what `civex`
  writes:
  - `{"op": "update", "record": ID, "set": {"field": value}, "unset": ["field"]}`
  - `{"op": "create", "kind": K, "fields": {...}, "collection": C, "parent": ID,
    "ref": "name"}`: other lines name the new record `"@name"`; as a
    `parent`, it must be created first.
  - `{"op": "attach", "record": ID or "@name", "field": F, "path": P,
    "filename": N}`: the file at `P` in `$CIVEX_OUT`.
  - `{"op": "delete", "record": ID}`
  - `{"op": "warn" or "fail", "message": M, "record": ID}`, `{"op": "log",
    "message": M}`

  A step names only the records it was given and the ones it creates.

Anything else in `$CIVEX_OUT` (loose files, other folders) is the step's scratch
space and is ignored.

A step after another in a job sees what the earlier step asked for: `civex
records get` and `civex file get` lay the earlier steps' changes over the records
file (`$CIVEX_RECORDS` itself stays as the job began, and records an earlier step
created have no id yet, so they are not shown). What a step gives in
`$CIVEX_OUT` (`outputs:`) is read by later steps as `<step>.<name>` in `if:` and
`inputs:`, and arrives in their `$CIVEX_IN` (see Steps: what a commands step
gets and gives).

### Children: records beneath the run's records

A workflow on a recording often needs the selections made on it. `children:`
names the kinds of record directly beneath the record (or batch) the run is on
and stages them for the step:

```yaml
record_schema: recording            # required: children are those of this kind
children: [selection]               # or, to narrow and to ask for files:
# children:
#   selection:
#     where: {label: whistle}       # field = value, all must hold
#     files: [table]                # file fields whose bytes are staged (default: none)
#     limit: 2000                   # more than this is an error (at most 10,000)
```

A step may carry its own `children:` (it replaces the workflow's for that step;
steps that differ don't share a sandbox). The children go in `$CIVEX_CHILDREN`
(`id`, `schema`, `parent`, `fields`), written a page at a time so a run holds
only their ids. **Their files are staged only for the file fields `files:`
names**, at `$CIVEX_INPUT_DIR/<child id>/<field>/<filename>` like a record's
(`civex file get ID FIELD` finds it); with the list form nothing is downloaded.
Staged child files count toward `needs.resources.scratch` like any staged file.
A run with more children of a kind than its `limit`, or more than 10,000 in all,
fails with a message saying so, never a partial set.

`civex records list --children` (or `--schema selection`) lists them; plain
`list` stays the run's own records. `records get`, `records set`, `records
create --parent` and `file get|put` take a child's id, and what a step changes
on a child is saved exactly like a record's change
(validation, history, triggers, as the workflow's account). A step may name only the records
and children it was given. Saving refuses a `children` schema that isn't directly
beneath `record_schema`, or a `children` without a `record_schema`.

### Artifacts

Files a run should keep for people (a report, a build, a log bundle) are
*artifacts*, not changes to records. `civex artifact upload NAME PATH...` copies
files and folders (a folder keeps its own name) into `$CIVEX_ARTIFACTS/NAME/`;
writing there yourself does the same. Names are letters, digits, `.`, `_` and
`-`, at most 100. Each artifact gets a manifest: its name, size, and each file's
path, size and sha256 (`civex.workflows.step_cli.artifact_manifest`).

`civex artifact get NAME [DEST]` copies an artifact back (default `./NAME`), from
the same job or from an earlier job of the same run: a step after an `if:` or a
built-in step starts a new job, and is given what the jobs before it kept. A file
that no longer matches its manifest is refused. `civex artifact list` names what
can be had. A job that fails keeps what it uploaded.

On a device the run keeps its artifacts beside its record
(`_civex/run-artifacts/<run id>/`), listed on the run's page with a download (a
zip), `GET /jobs/{id}/artifacts` and `GET /jobs/{id}/artifacts/{name}`; deleting
the run deletes them. A host that makes the runs itself keeps them its own way
and shows them in the run it reports (`HostRunDetail.artifacts`: name, size and
a download address each), which civex lists on the same page.

```yaml
name: transcribe-recordings
image: ghcr.io/example/audio-tools@sha256:...
needs:
  network: [pypi.org, files.pythonhosted.org]
env:
  MODEL: small
steps:
  - id: deps
    run: pip install -r requirements.txt
  - id: transcribe
    run: |
      for id in $(civex records list --schema recording --ids); do
        audio=$(civex file get "$id" audio)
        python tools/transcribe.py "$audio" --model "$MODEL" > "$CIVEX_OUT/$id.txt"
        civex records set "$id" transcript@="$CIVEX_OUT/$id.txt" status=transcribed
        civex file put "$id" transcript_file "$CIVEX_OUT/$id.txt"
      done
  - id: check
    run: civex records list --ids | wc -l     # sees the transcripts step one set
  - id: bundle
    run: civex artifact upload transcripts "$CIVEX_OUT"/*.txt   # kept with the run
```

The same command and variables are there when a device runs the workflow
(`civex workflow run`, Try), so the steps behave the same on a laptop.

### Running steps

Without Docker, a step runs with the machine's own tools (its `bash`, Python,
and whatever is on `PATH`) and its `image:` is not used; the run is flagged
"Ran without its image" so a result that differs from a colleague's is no
mystery. Every step records what it ran in: the image and its digest, or this
machine's OS, architecture, shell, Python, `uv` and civex versions. See it under
"Environment" on each step of the run page.

A host may run steps itself by giving the project a `step_runner`; civex's own
runs them on this machine (a step with an `image` needs `docker`, and has no
network unless `needs.network` lists hosts). A host that runs steps only in
containers may require the image: a step without one is then refused when the
workflow is saved or tried. A step names only the file fields it reads
(`files: [audio]`). A step with an `image` may have a `setup:` script (`pip
install librosa`; a block, `setup: |`, or a list read as its lines) run once on
top of the image as one shell script that stops at the first failing command,
and kept, named by `setup_hash()` (the script and the base image). The editor
shows it as **Prepare**, above the step's code. If the workflow's folder
(`_civex/steps/<workflow>/`) holds `requirements.txt`, every step with an
image installs it after its setup (`pip install -r`), and a change to the file
prepares the image again; and `cache: {dirs: [/root/.cache/pip], key:
[requirements.txt]}` for directories kept between runs, named by the key files'
contents (never shared between projects). Installed workflows start off until
you turn them on. `needs.resources.timeout` and a step's `timeout` are one
budget for all of a step's records and groups. `needs.resources.scratch` (e.g.
`5g`) caps the disk a run's staged and written files may use.

A step often needs something from outside its own records. `context` pulls
fields from records above them (Selection, in a Recording, in an Encounter),
and `lookup` fetches a file from another collection by a value; `group_by`
runs the step once per value so the file is loaded once:

```yaml
steps:
  - id: classify
    run:
      command: python3 tools/classify.py
      context: {location: encounter.location}   # on every record: context.location
      lookup:
        model:
          from: classifiers                      # another collection
          where: {location: "{context.location}"}
          file: model_file
          missing: skip                          # or fail (the default)
      group_by: context.location
```

A lookup must match exactly one record (two matches is an error, not a pick). Staged input files are at `in/<record id>/<field>/<name>`, a lookup's at `in/lookup/<name>/<key hash>/<name>`, and with `group_by` each group writes to its own `out/g<n>/`. Context is looked up for the whole batch, one query per level of the tree, and
each distinct lookup is fetched once. A record with no match fails
with "no classifiers record where location = X", or is left out with `missing:
skip`. Saving refuses a lookup in a collection you can't read, and a run reads
with the permissions of whoever runs it. A dry run (`preview_step`, the workflow
page's preview) shows each record's resolved context and lookups.
`workflows.step_contract.preview_step` runs a step and returns what it
proposes without writing anything.

## What a run logs

A run's log is kept short. Each step says what it read and what it saved in a line
("Read 4 rows and 11 columns from selections.txt", "Saved Selection: 1 added, 3
changed, 0 unchanged"), rows a save left out are named once with their reason, and a
failed commands step ends with the file and line it stopped at. A line repeated in a
row is written once with `×N`; lines that differ only by a record id count as the
same, so a step that prints a line per record stays readable. What your own code
prints is kept as it is, apart from that.

## Trying

- `civex workflow run NAME --sample 20 --dry-run` tries the workflow on the 20
  most recently changed records it is for and prints what it would change; with
  no `--dry-run` it runs on them for real. `civex workflow try` does one record.
- `GET /workflows/types/{schema}` gives a TypedDict (or `?language=typescript`
  interface) for a schema, for completion while writing step code.

## Manual runs and inputs

```yaml
name: load-samples
record_schema: visit

steps:
  - id: readings
    plugin: civex.files@1
    config:
      source: run              # chosen each time it is run
      label: CSV files         # what the person is asked for

  - id: insert
    plugin: civex.save_records@1
    config:
      schema: sample
      if_exists: add_new
      file_field: reading
    inputs:
      files: readings.files
```

```bash
civex workflow list
civex workflow run load-samples --record 2d69dc46 --input "readings=readings/*.csv"
```

```text
  → workflow 'load-samples' (trigger: manual)
    ✓ done
  → workflow 'read-sample-time' (trigger: record_updated)
    ✓ done
```

Each new sample triggered `read-sample-time`, so the times were filled
in as well.

**In the app:** a record's header has **Run …** for the workflows that fit it. A
workflow with a Files step set to be chosen when it is run asks for them first
(drop files in, or, on your own computer, choose a folder: nothing is uploaded and
it is faster for many files), and others start at once. To
run on many records, tick them in a list and choose **Run workflow on N**.

### Values asked for at start

A workflow can ask for a few plain values each time someone starts it by hand:
a threshold, a label, a yes/no. Declare them under `inputs:` with a default,
and read one in a step as `__input__.<name>`:

```yaml
inputs:
  cutoff: {type: value, label: Cutoff, default: 40}
steps:
  - id: grade
    run: {command: python grade.py}
    inputs:
      cutoff: __input__.cutoff
```

In the builder they are under **Asks for** in Start. **Run** on a record, and
**Run workflow on N** in a list, ask for them filled in with their defaults; a
value left blank is its default. The Test pane has a field for each next to
the sample, and a test with other values is out of date. A value given is a
number, yes/no or text (up to 10,000 characters), and only the names the
workflow declares are taken. A run that starts by itself always uses the
defaults. Through the API, send them as `values` (`{"cutoff": 55}`) to `/run`,
`/run-many`, `/try-many` and `/trials`.

## The built-in steps

Three groups, as the app shows them:

- **Bring in**: [Files](../reference/plugins/files.md) (chosen when run, a folder on
  this computer, or a field of the record) and [Table](../reference/plugins/table.md)
  (CSV, TSV or Excel).
- **Work out**: [Value from the file name](../reference/plugins/value_from_filename.md).
- **Save**: [Save as records](../reference/plugins/save_records.md) (rows or files;
  update, skip or add another when a matching record exists) and
  [Set fields on this record](../reference/plugins/set_fields.md).

Any setting of any step may take its value from a field of the record the workflow
runs on, written `{from_field: name}`.

## Step versions and upgrades

A workflow names a built-in step with its version: `civex.save_records@1`. A step
written without one (`civex.rows_to_records`) is **version 0**: the steps civex had
before steps were versioned. A step's version changes only when what a workflow can
say to it changes (its settings, inputs or outputs), never for a better label or a
bug fix.

When civex loads a workflow file written for older steps, it **rewrites the file for
the newer ones** and logs what it did. The old file is kept next to it as
`<name>.yaml.bak` (never overwritten; a second upgrade makes `.bak2`); backups are
not workflows, and are not shared or synced. A workflow you paste, import or save is
upgraded the same way. An upgrade can turn a step into different steps: `civex.load_file`
and `civex.parse_table` become one **Table** step, `inputs: {x: {type: files}}`
becomes a **Files** step named `x`, and the later steps are rewired. Comments in
the file are not kept in the rewrite (the `.bak` has them). A workflow whose old
steps can't be mapped (for example a step of your own reading `civex.load_file`'s
`filename`) is left exactly as it was, with a message saying which step to edit.

A workflow naming a step version this civex doesn't know (it came from a computer
with a newer civex) is **refused**: "needs a newer civex". It is not run, and not
touched, until civex is updated.

## Editing

In the app, **Workflows → New workflow** offers a few starting points (fill a
field from a file's name, copy a field, put files on matching records, make a
record for each file, records from a table, or
nothing) and opens the **builder**. The builder is a form:

- **1 · When**: what starts it by itself: a record added, a record changed
  (and which fields to watch), or **On a schedule** (every hour, day or week,
  in UTC, or a cron text). Starting it by hand is always possible.
- **2 · On what**: the kind of record, for a schedule which of them it starts on
  (**Only the records that match** takes the explorer's filter), and which
  child records each step is given, with their files when ticked (`children:`).
- **3 · Do, in order**: **Run commands** adds a step that runs shell commands
  in an **Environment**: Python, Java, R or Node, or an image of your own,
  with setup lines run once on top and the files it is given. One environment
  can be set for every such step. **More options**: keep running when this
  computer is off (`runs_on: server`; a schedule needs it) and internet
  access (`needs.network`). The other kind of step is described below.
- Another kind of step: its action, chosen by name ("Read a file",
  "Take a value from a file name"), with a sentence saying what it will do
  with what you chose ("Sets this record's **Recorded on** to **the value it
  took from the name**"), and its settings as lists of your fields and
  schemas. Where a step's input comes from is said in words when only one
  earlier step can give it, and chosen from a list when several can; **Only
  run this step when…** makes it depend on an earlier step's result.
- A setting that is a file-name pattern has **Build from an example…**: pick
  one of the names already in that field and click the part you want (shift+
  click another for several parts; tick **Just the number in it** for `07`
  out of `sel07`). It is found either by its place in the name ("part 2") or
  by the text before it ("after `sel_`"); the one that gives more of the names
  a value like yours is chosen first, and every name is shown with what it
  gives. For files matched to records, names that would give the same key are
  marked. **Write the pattern yourself** takes a regular expression.

A workflow has one page, where it is looked at, changed and tested: tabs
**Steps**, **Runs** and **Settings**. The first line says what it runs on and
what starts it ("Runs on Selections · when you start it, or when Contour File
changes"). **Edit** on a card opens that step beside the pipeline (under it on
a narrow screen), so the other steps stay in sight. **Save** and **Discard**
appear once something has changed. **See as text** in the page's menu shows the
file itself, and back: the builder changes only what it shows, so comments and
anything else in the file are kept. What is wrong shows beside its field (a
schedule that isn't a schedule, an image name with a space, setup with no
environment), before saving. The on/off switch is beside the title and under
Settings. A schema's **Automations** tab has **New workflow for these**, which
starts with that schema chosen.

A step that runs code shows what it **Gets** and **Gives** by name. **Start
from working code** writes code that reads each thing it gets and writes each
thing it gives, in the step's language, using only the language's own library;
**How your code reads them** says where they are.

### Build and Test

The Steps tab has two sides. **Build**, on the left, is the pipeline: a card
for each step, and clicking **Edit** opens that step's settings inside its
card. **Test**, on the right (under Build on a narrow screen), is headed
"Test run · nothing is saved": a test tries the workflow on one record and
shows what it would do, and your project is not changed.

The test record is named on screen: "Test on: *2021-02-18_0810*". It is the
record you last used for this workflow, else the newest one that holds what
the workflow starts on; the menu has the recent ones and **Choose…**. A
workflow that is started with files asks for them in the Test pane and keeps
them while the page is open (not on a host yet).

**Make one up…** in the same menu opens the usual record form for the
workflow's kind inside the Test pane, every field included: files, and
references that pick a real record. **Test on it** makes it the test record,
"A made-up Selection · not saved". Each test makes it inside the test, runs on
it and throws it away with everything else, so it is never in your project,
and what making it would start is not counted; results read "would change …
on the made-up Selection". It is kept while the page is open, not saved with
the workflow. Where a host runs the test, its files (and the files the
workflow is started with) are sent to the project once, before the first test
that needs them. Making one up needs your own right to add that kind of
record there (and to add files, if it has any); the workflow's rights are not
asked, so a workflow that only reads can be tested on one.

**Test** tries every step on the record, as they are on screen, saved or not;
the button on a card tests up to that step, and **Test this step** in the Test
pane tests the step that is open, with what it gave, what it printed and a
terminal in its sandbox. Nothing runs by itself and nothing is saved. While a
test runs, the cards read Testing… (with a timer); then each says how long it
took or the first line of why it failed. Between two cards a strip marked
"test" says what the upper step gave ("table · 4 rows × 11 columns", "3 files",
"Annotation: Y", "would add 1 Selection, change 3"); a click opens the first
rows, the file names or the value. The Test pane says what the whole test
would do ("Would change 56 fields on Selection 2, create 3 Calls"). After an
edit these are greyed and marked out of date until the next test. Something a
step needs fixed before anything can be tested is shown in red on its card.

Real runs are started from the records list, the Runs tab or a run's page,
never from the Steps tab.

To run a workflow on many records, select them in the records list and pick
it under **Run workflow on N**: it starts at once, and a bar above the list
shows each run (Queued, Waiting for a runner, Preparing, Running, Done, Failed,
Stopped; "37 of 120 records"), with Stop and a link to the run.

From the command line, a try runs on one record:

```bash
civex workflow try read-sample-time --record 3f2b8c1e
civex workflow try ./draft.yaml --record 3f2b8c1e --input files='*.csv'
```

A `run:` step of yours that reaches outside civex (a web request, a file of its
own) still does that during a try.

### On and off

A workflow made in the app starts **off**: nothing starts it by itself until
you turn it on, after trying it (**Turn it on** once the preview fails on
none of its records, or on its page). An existing file without `enabled:` is on. Off, it still runs when
someone starts it.

```bash
civex workflow disable read-sample-time
civex workflow enable read-sample-time
```

Both change only the file's `enabled:` line. To stop every workflow at once,
see [Stopping automation](automation.md#stopping-automation).

Any text editor works too: the app and the builder write the same file, and
changes take effect on the next run with nothing to register. To share
workflows with other computers, see
[the library](sync.md#sharing-workflows). For your own steps, see
[Steps](steps.md).
