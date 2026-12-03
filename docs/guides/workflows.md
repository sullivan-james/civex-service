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
| `batch` | | `true`: a trigger that matches many records starts one run holding all of them |
| `setup` | | How each place gets ready for command steps: `hub` (`image`, `commands`) and `computer` (`commands`) (below) |
| `needs` | | `capabilities` and `resources` (`cpu`, `memory`, `timeout`, `scratch`) |
| `permissions` | | What a run is allowed: `data`, `review`, `network`, `secrets`, `computer` (below) |
| `steps` | yes | `id`, an optional `name`, then either `plugin`, `config` (the step's settings) and `inputs` (other steps' outputs), or a command: `run` (one line) and `files` |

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

## Where it runs, versions, schedules and needs

There is no setting for where a workflow runs: it runs wherever it can. A
computer can run any workflow, using its own tools for the command steps. A host
runs one made only of built-in steps, or one that has a `setup: hub:` to build
its commands in. A workflow with commands and no `setup: hub:` stays on
computers.

```yaml
batch: true            # one run per push/import holding every matching record
setup:
  hub: {image: python:3.12-slim, commands: [pip install -r requirements.txt]}
  computer: {commands: [pip install -r requirements.txt]}
triggers:
  record_created: {schema: delivery}
  schedule: {cron: "0 2 * * *"}   # UTC; on a host only
needs:
  capabilities: [read, write_records]   # the most its steps can ask for
  resources: {cpu: 1, memory: 512m, timeout: 300}
permissions:
  network:
    setup: [downloads.example.org]       # sites setup may reach, besides package sites
    steps: [api.example.org]             # none (default), any, or only these sites
  secrets: [REPORT_TOKEN]                # on a host only
  data:
    - kind: sample
      can: [update]
```

`capabilities` and `resources.timeout` (the whole run's seconds) are enforced
wherever civex runs the steps; `cpu`, `memory` and `scratch` are limits a host
that confines runs applies, and a computer ignores them. Schedules run on a host
only: a computer never starts one. civex never starts a schedule itself: a host
asks `workflows.schedule.parse_cron(...).next_after(t)`.

**Which version runs.** On a host, the version that runs is chosen. Publishing a
workflow from a computer adds a version that waits: the workflow shows **Version
N available** with an **Update** button, and the running version stays as it is
until someone uses the new one. A workflow that is new to the host arrives off. A
save in the host's own editor becomes the running version. The **History** tab
compares versions and has **Use this version** to go back or forward.

## Steps that are programs

A step can be a command instead of a built-in step. It is `id`, an optional
`name` (what it is called on screen), one `run:` line and optionally `files:`.
`run:` is run with `bash -e` (it stops at the first failing command), in the
workflow's own folder. It is **one line** (pipes and `&&` are fine): a
multi-line `run:` is refused. Put the commands in a script file in the
workflow's folder and run that.

```yaml
name: read-invoices
setup:
  hub: {image: python:3.12-slim, commands: [pip install -r requirements.txt]}
  computer: {commands: [pip install -r requirements.txt]}
needs: {resources: {timeout: 600}}
steps:
  - id: read
    name: Read the invoice
    files: [invoice]                     # only these file fields are given
    run: python3 tools/read_invoice.py --currency EUR
```

stdout and stderr are the step's log; exit 0 passes and any other code fails the
step with the end of the log. A step has none of the extras of a CI file: no
image of its own, no `env`, working folder, `cache`, `shell:`, `file:` or
`continue_on_error`. Set a variable in the command (`MODEL=small python3 ...`),
`cd` in the script, and loop in the script. A workflow that uses a removed key
is refused when it is saved, with a message saying where the setting went.

### Setup, per place

`setup:` sits beside the steps and says how each place gets ready:

- `hub: {image, commands}`: on a host, the environment the steps run in (an
  image, pinned when the workflow is saved there) and `commands` run on top of
  it, in order, one line each. Each line's result is kept, so a change builds
  again only from the first line that changed.
- `computer: {commands}`: on a computer, commands run in order, one line each,
  that install into the workflow's own folder of tools, never into the system.
  A computer has no `image`: it uses its own tools.

A place with no `setup:` entry uses what it has. The same steps run in both, so
write them for the tools both have.

### Permissions

One `permissions:` block holds everything a run is allowed, for every place:

| Key | Means |
|---|---|
| `data` | What a run can change: a list of entries with a `kind` or `collection`, `fields` (left out: every field) and `can` (`add`, `update`, `delete`, `add_files`, `remove_files`). See [Saving](#saving-and-what-a-workflow-can-change) |
| `review` | `true` holds what a run would save until someone approves it |
| `network` | `setup`: sites setup may reach besides the package sites a host always allows there. `steps`: `none` (the default), `any` site, or a list of sites (`example.org`, `*.example.org`, optionally with `:port`). A computer cannot limit a step to some sites: there a list means no internet. The single words `none`, `setup` and `full` still read (`full` is `steps: any`) |
| `secrets` | Names of values a host gives the steps, as variables of those names. A workflow that lists any needs a `setup: hub:` |
| `computer` | On a computer, whether steps see only the workflow's own folder (`own_folder`, the default) or `everything` (always so on Windows) |

`needs: resources:` stays where it was: `cpu`, `memory`, `timeout` and `scratch`.

### Script files

Code goes in files of the workflow's folder (`steps/<workflow>/`). The step runs
`python3 tools/convert.py`, `Rscript analysis.R`, `node run.js` or `bash
steps.sh`: whatever the environment can run. There is no list of extensions and
no default image: say what a host needs in `setup: hub:`.

### The workspace

Each command step starts in a workspace, `$CIVEX_WORKSPACE`, its working
directory: the workflow's own files, as a tree it can read and write. Those files
live in the library under the workflow's folder, `_civex/steps/<workflow>/`
(`steps/convert/tools/convert.py`, `steps/convert/requirements.txt`),
and the step sees them without that prefix (`tools/convert.py`,
`requirements.txt`). They are text files, never binaries: source and build files
in most languages (`.py .sh .r .jl .js .ts .java .kt .c .h .cpp .hpp .go .rs .rb
.pl .lua .f90 .sql`, `Makefile`, `CMakeLists.txt`, requirements and
lock files) and data and settings files (`.txt .md .json .yaml .toml .csv`), at
most 30 and 1 MB together, published with
the workflow and checked out fresh for every step; what a step writes there is
not kept. A step imports its workflow's helpers from the workspace
(`PYTHONPATH` includes it).

### A terminal in a step

**Open a terminal** on a commands step opens a shell in that step's own
environment: the host's setup, else bash on this machine. It is built by
the same code a run uses, so it has the step's `$CIVEX_IN` as the last Try left
it, the record's files, the workflow's files as the working directory and the
same variables. Nothing the step is told to run is run. It is on this
machine only (the `terminal` and `local_workflows` features), one session for each
person, and ends after 15 minutes without a keystroke or when it is closed.

### Steps of a run

On a host that runs steps in sandboxes, a run's command steps run in order in one
sandbox and one workspace, so a file a step writes is there for the next. The
first step that fails stops the run. A step is given the records as they were
when the run began (`$CIVEX_RECORDS`, below), and what it asks to change is held
until the run saves (below).

### Records in, changes out: the `civex` command

A command step is told where its records are by environment variables:

| Variable | What it is |
|---|---|
| `CIVEX_RECORDS` | `records.jsonl`: one `{"id", "schema", "parent", "fields"}` per line, as they were when the run began (`parent`: the id of the record it sits inside, or `null`) |
| `CIVEX_RECORD_ID` | the record's id, when the step has exactly one record |
| `CIVEX_RECORD_COUNT` | how many records |
| `CIVEX_INPUT_DIR` | the staged files, `<record id>/<field>/<filename>` (only the fields the step's `files:` names) |
| `CIVEX_IN` | a folder of what the step is given |
| `CIVEX_OUT` | a folder of this step's own: what it changes (the `civex` command, `set.json`) |
| `CIVEX_PRIOR_OUT` | the folders earlier steps of the run left, joined by the path separator, so a step sees what they asked for |
| `CIVEX_ARTIFACTS` | the run's folder for [artifacts](#artifacts) |
| each name in `permissions: secrets:` | on a host, the secret's value |

`CIVEX_WORKSPACE`, `CIVEX_WORKFLOW`, `CIVEX_STEP` and `CIVEX_RUN_ID` are set too.
The step has a `civex` command on its `PATH` (standard library Python, so the
environment needs `python3`; a step with no Python can use the plain files below):

```text
civex records list [--schema S] [--ids]
civex records get ID [--parent] [--field F]
civex records find SCHEMA [--where F=V ...] [--limit N] [--fields A,B]
civex records set ID field=text field:=json field@=file
civex records create SCHEMA field=value ... [--collection C] [--parent ID]
civex file get ID FIELD [--to PATH]         civex file put ID FIELD PATH [--name N]
civex log MESSAGE...
civex warn MESSAGE... [--record ID]         civex fail MESSAGE... [--record ID]
civex artifact upload NAME PATH...          civex artifact get NAME [DEST]
```

The command never talks to a server: it reads the files above and appends to
`$CIVEX_OUT/changes.json` and `$CIVEX_OUT/files/`. Only its live reads ask
anything, of a socket the host serves for the step when `needs.capabilities`
lists `find_records` (or `read`): `records find`, and `records get` and
`file get` of a record that isn't one of the step's own (any record the
workflow's account may read; see [Steps](steps.md#related-records)). After the step, civex reads
and checks them (a record the step wasn't given, a file that isn't there, an
`@ref` nothing made fails that step with the reason), and keeps them. Nothing is
written yet.

### Saving, and what a workflow can change

A command step never writes to the project. What it asks for is saved when the
run ends (per record, or per chunk for a `batch` workflow), through the run's
own account: validation, history and triggers all apply, and a change civex
refuses (a field that isn't there, text for a number) fails that record. There
is no Save step to add: the save is the run's last stage, **Save changes** (in
a test, **Would save**), and it shows what happened to the changes: **saved**,
**not allowed** (with why) or **unchanged**. A workflow that still lists
`civex.apply@1` keeps working; the step is dropped.

A run saves only what the workflow lists under `permissions: data:`. Without
it, built-in steps (such as *Set fields*) save what they are set to and
command steps save nothing; an empty list saves nothing at all:

```yaml
permissions:
  data:
    - kind: book                  # or collection:, or both
      fields: [status, cover]     # left out: every field
      can: [update, add_files]    # add, update, delete, add_files, remove_files
    - collection: loans
      can: [add]
  review: true                    # optional: hold the changes for approval
```

`fields` limits updates and file changes; a record it can `add` is added
whole. Each change is checked as it saves, on a computer and on a host
alike. One that isn't allowed is not saved and is listed on the run under
"What changed" as *Not allowed*, with the reason ("changes Total, which this
workflow can't change"); everything else, including the allowed changes of
the same record, still saves. A host's own limits on what a run can do stay
in force on top. In the editor, *This workflow can change…* sets the list,
and *Use what the test changed* fills it from the last test.

With `review: true` a run ends *Waiting for review*: nothing is saved, and the
run page lists what it holds. Someone who can edit records approves (each
change is checked again against `permissions: data:` and their permissions as they
are now) or rejects. Held changes expire after 14 days.

- Saving is per record: a record whose run fails saves nothing of what its
  command steps asked for. A `batch` step's changes are grouped by the record
  they name; a failure not tied to one record holds back the whole batch.
- A command step after another sees what the earlier one asked for (`civex records
  get`, `civex file get`, its `$CIVEX_RECORDS`). `civex records find` and
  built-in steps read the project, so they see a change only once it is saved.
- Testing a workflow shows what each step would change, and what
  `permissions: data:` would leave out.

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
record, for showing beside it.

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

A step after another sees what the earlier step asked for: `civex
records get` and `civex file get` lay the earlier steps' changes over the records
file (`$CIVEX_RECORDS` itself stays as the run began, and records an earlier step
created have no id yet, so they are not shown).

### Artifacts

Files a run should keep for people (a report, a build, a log bundle) are
*artifacts*, not changes to records. `civex artifact upload NAME PATH...` copies
files and folders (a folder keeps its own name) into `$CIVEX_ARTIFACTS/NAME/`;
writing there yourself does the same. Names are letters, digits, `.`, `_` and
`-`, at most 100. Each artifact gets a manifest: its name, size, and each file's
path, size and sha256 (`civex.workflows.step_cli.artifact_manifest`).

`civex artifact get NAME [DEST]` copies an artifact back (default `./NAME`), from
the same run: a step is given what the steps before it kept. A file
that no longer matches its manifest is refused. `civex artifact list` names what
can be had. A job that fails keeps what it uploaded.

On a device the run keeps its artifacts beside its record
(`_civex/run-artifacts/<run id>/`), listed on the run's page with a download (a
zip), `GET /jobs/{id}/artifacts` and `GET /jobs/{id}/artifacts/{name}`; deleting
the run deletes them. A host that makes the runs itself keeps them its own way
and shows them in the run it reports (`HostRunDetail.artifacts`: name, size and
a download address each), which civex lists on the same page.

```yaml
name: read-invoices
setup:
  hub: {image: python:3.12-slim, commands: [pip install -r requirements.txt]}
  computer: {commands: [pip install -r requirements.txt]}
permissions:
  data:
    - kind: delivery
      can: [update]
steps:
  - id: read
    name: Read the invoices
    run: bash read_invoices.sh
```

with `read_invoices.sh` in the workflow's folder:

```bash
for id in $(civex records list --schema delivery --ids); do
  invoice=$(civex file get "$id" invoice)
  python3 tools/read_invoice.py "$invoice" --currency EUR > "$CIVEX_OUT/$id.txt"
  civex records set "$id" lines@="$CIVEX_OUT/$id.txt" status=checked
done
civex artifact upload invoices "$CIVEX_OUT"/*.txt   # kept with the run
```

The same command and variables are there when a computer runs the workflow
(`civex workflow run`, Try), so the steps behave the same on a laptop.

### Running steps

A host builds the environment from `setup: hub:` and runs the steps in it; a
computer runs them with its own tools (its `bash`, Python, and whatever is on
`PATH`) after its `setup: computer:` lines. Every step records what it ran in:
the image and its digest on a host, or this machine's OS, architecture, shell,
Python, `uv` and civex versions. See it under "Environment" on each step of the
run page.

A host may run steps itself by giving the project a `step_runner`; civex's own
runs them on this machine. A step names only the file fields it reads
(`files: [invoice]`). If the workflow's folder (`_civex/steps/<workflow>/`) holds
`requirements.txt`, install it in `setup:` (`pip install -r requirements.txt`);
a changed setup line builds again from that line. Installed workflows start off
until you turn them on. `needs.resources.timeout` and a step's `timeout` are one
budget for all of a step's records. `needs.resources.scratch` (e.g. `5g`) caps the
disk a run's staged and written files can use.

## What a run logs

A run's log is kept short. Each step says what it read and what it saved in a line
("Read 4 rows and 11 columns from stock.csv", "Saved Item: 1 added, 3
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
    run: python3 grade.py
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
  (**Only the records that match** takes the explorer's filter).
- **3 · Do, in order**: **Run a command** adds a step with one command line
  and the files it is given; the script it runs is a file of the workflow.
  The workflow's **Setup** has one part for a host and one for a computer.
  **Permissions** holds what a run can save, whether it waits for review,
  internet access and secrets. The other kind of step is described below.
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
what starts it ("Runs on Deliveries · when you start it, or when Invoice
changes"). **Edit** on a card opens that step beside the pipeline (under it on
a narrow screen), so the other steps stay in sight. **Save** and **Discard**
appear once something has changed. **See as text** in the page's menu shows the
file itself, and back: the builder changes only what it shows, so comments and
anything else in the file are kept. What is wrong shows beside its field (a
schedule that isn't a schedule, an image name with a space, a command that
runs over more than one line), before saving. The on/off switch is beside the title and under
Settings. A schema's **Automations** tab has **New workflow for these**, which
starts with that schema chosen.

On a host, the page has a **History** tab: it lists the versions of the
workflow, compares one with another and has **Use this version**. A version a
computer published shows **Version N available** with **Update**, and the
running version stays until someone uses it.

### Build and Test

The Steps tab has two sides. **Build**, on the left, is the pipeline: a card
for each step, and clicking **Edit** opens that step's settings inside its
card. **Test**, on the right (under Build on a narrow screen), is headed
"Test run · nothing is saved": a test tries the workflow on one record and
shows what it would do, and your project is not changed.

The test record is named on screen: "Test on: *Delivery 1042*". It is the
record you last used for this workflow, else the newest one that holds what
the workflow starts on; the menu has the recent ones and **Choose…**. A
workflow that is started with files asks for them in the Test pane and keeps
them while the page is open (not on a host yet).

**Make one up…** in the same menu opens the usual record form for the
workflow's kind inside the Test pane, every field included: files, and
references that pick a real record. **Test on it** makes it the test record,
"A made-up Delivery · not saved". Each test makes it inside the test, runs on
it and throws it away with everything else, so it is never in your project,
and what making it would start is not counted; results read "would change …
on the made-up Delivery". It is kept while the page is open, not saved with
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
"Status: checked", "would add 1 Item, change 3"); a click opens the first
rows, the file names or the value. The Test pane says what the whole test
would do ("Would change 56 fields on Delivery 2, create 3 Items"). After an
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
