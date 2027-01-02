# Workflows

A workflow is a YAML file in `_civex/workflows/` with a list of steps. It runs when a
record changes, on a schedule, or when you start it. To make one in the app, go to
[Making and changing one](#making-and-changing-one). Runs are covered in
[Automation](automation.md).

## A complete example

```yaml
format: 2
name: load-readings
description: Add the rows of a sample's spreadsheet as readings.

triggers:
  record_updated:
    schema: sample
    fields: [sheet]              # only when the spreadsheet is added or replaced

steps:
  - id: read
    uses: civex/records          # the sample the run is about
    config: {fields: [sheet]}

  - id: open
    uses: civex/table
    gets: [files]                # the file of that sample

  - id: save
    uses: civex/save
    gets: {rows: table}
    config:
      schema: reading
      match_on: [number]         # a row with the same number updates that reading
```

Steps run from top to bottom. Each gives named things, and a step below gets them by
name. Records gives `records` (a table) and `files`, Table takes `files` and gives
`table`, and Save saves its rows.

**Only a Save step changes records.** Everything a run saves is saved together when
the last step has finished. If a step fails, nothing is saved.

## The file

| Key | Required | Means |
|---|---|---|
| `format` | yes | `2` |
| `name` | yes | What the workflow is called |
| `description` | | Shown in lists |
| `enabled` | | `false`: it runs only when someone starts it. Left out, it is on |
| `triggers` | | [When it runs by itself](#triggers), and the kind of record it is for |
| `inputs` | | [What a person gives](#asking-for-something-at-the-start) when starting it |
| `environment` | | [What its programs run in](#environment): `image` and `layers` |
| `permissions` | | [What a run is allowed](#permissions): `review`, `network`, `secrets`, `computer` |
| `needs` | | `resources`: `cpu`, `memory`, `timeout` and `scratch` ([limits](#limits)) |
| `steps` | yes | The steps, in order |

A step has:

| Key | Means |
|---|---|
| `id` | Its name in the file. Each is different |
| `name` | What it is called on screen |
| `uses` | One of Civex's steps (`civex/records`, `civex/table`, `civex/value_from_filename`, `civex/save`) or [one you share between workflows](steps.md#a-step-several-workflows-use) |
| `run` | Or a program: one command line. See [Steps](steps.md) |
| `config` | The settings of a `uses` step |
| `gets` | What it takes from above: `[table]`, or `{rows: table}` to take it under the step's own name for it |
| `gives` | What it gives. A program lists each with its kind: `{votes: table}` (`table`, `files` or `value`). A `uses` step needs it only to rename: `{selections: {slot: records}}` |
| `if` | Run it only when this is true, about values given above: `if: score > 0.5 and method == "auto"` |
| `split`, `lookups` | See [Steps](steps.md#large-tables) |
| `timeout` | The most seconds it may take |

Every name in `gives` is used once in a workflow. A step that gets something from a
step that was skipped is skipped too.

## Keeping a file with the run

What steps give is gone when the run ends. To keep something for people to download
from the run's page, say so:

```yaml
gives:
  report: {kind: table, keep: true}
  plots: {kind: files, keep: true}
```

It is kept as soon as its step succeeds, even if a later one fails, and goes when the
run is deleted. A test keeps nothing.

## Triggers

```yaml
triggers:
  record_created:
    schema: sample             # every new sample
  record_updated:
    schema: sample
    fields: [reading, photo]   # only when one of these changed
```

Creating a record also counts as changing each field it has a value for, so a
`record_updated` trigger on `reading` covers a sample created with its reading. You
don't need both.

If a workflow saves to the same kind of record that starts it, always list `fields`,
and leave out the fields it saves. Otherwise its own save starts it again. Civex ends
such a chain after 10 runs.

To start one workflow when another finishes, name it:

```yaml
triggers:
  workflow_finished: {workflow: load-readings, when: succeeded}   # or `finished`, either way
  record_updated: {schema: sample, fields: [status]}
  where: {field: status, op: eq, value: ready}   # only these samples
```

It runs on the records the other ran on and those it saved, keeping those of its own
kind. `where` holds every start that happens by itself to a filter. Starting it by hand
runs on what you chose.

A schedule runs on a host only. A computer never starts one:

```yaml
triggers:
  schedule: {cron: "0 2 * * *", schema: sample}   # 02:00 UTC, on up to 1,000 samples
```

Changes that arrive by [sync](sync.md) never start a workflow. To stop them all, see
[Stopping automation](automation.md#stopping-automation).

## Asking for something at the start

`inputs` are given when a person starts the workflow, and steps get them by name:

```yaml
format: 2
name: load-scans
inputs:
  scans: {type: files, label: Scans}
  method: {type: value, label: Method, default: flatbed}
steps:
  - id: save
    uses: civex/save
    gets: {files: scans, value: method}
    config:
      schema: scan
      if_exists: add_new         # a new record for every file
      file_field: image
      value_field: method
```

```bash
civex workflow run load-scans --record 2d69dc46 --input "scans=scans/*.tif"
```

A value left blank is its `default`, and so is one in a run that starts by itself. A
value is a number, yes/no or text of up to 10,000 characters. On your own computer,
files can be a whole folder: they are read where they are, and nothing is uploaded.

## Environment

```yaml
environment:
  image: python:3.12-slim
  layers:
    - pip install -r requirements.txt
```

`layers` are commands run on top of the image, in order, one line each. Each is kept,
so a change builds again only from the first line that changed.

- **A host** builds this and runs the programs in it. A workflow with programs and no
  `environment` can't run there.
- **A computer** uses it too when Docker is installed (and running: with Docker
  stopped, the step fails). Without Docker, or with no `environment`, programs run
  with the computer's own tools, and the run says so. They are then
  [not held to anything](#on-your-own-computer).

A workflow made only of Civex's steps needs no environment, and runs anywhere.

The workflow's own files are in `_civex/steps/<workflow>/` and in the working folder
of its steps: scripts, requirements, data, a model. Text files may be 256 KB each, and
30 files and 1 MB together. Other files may be 100 MB each and 500 MB together.

## Permissions

| Key | Means |
|---|---|
| `review` | `true`: hold what a run would save until someone approves it |
| `network` | `steps`: `none` (left out), `any`, or a list of sites (`[api.example.org]`). `setup`: sites the layers may reach besides the usual package sites |
| `secrets` | Names of values a host gives the steps, as variables of those names |
| `computer` | What the workflow says its programs need on a computer: only their own folder (`own_folder`, the default) or `everything`. Civex doesn't hold them to it |

### On your own computer

A host keeps a workflow's programs to these permissions. A computer does only when
they run in an [image](#environment) with Docker: there they see only the working
folder of their step, and have no internet unless `steps` is `any` (a computer can't
limit a step to some sites, so a list means none).

Without Docker, or with no `environment`, a workflow's programs run as you. They can
read, change and send anything you can, whatever `network` and `computer` say. Read a
workflow someone else made, and its files, before you run it or switch it on.

With `review: true`, a run ends **Waiting for review** and its page lists what it
would save. Someone who can edit those records approves or rejects it. It is checked
again when it is approved, and expires after 14 days.

What a run may change is what its Save steps name, held to what the workflow's
account may do.

## Limits

`needs: resources:` sets `timeout` (seconds) everywhere. On a host it also sets `cpu`,
`memory` (`2g`) and `scratch`, the most disk a run may use. Without a `timeout`, a step
may take 60 seconds, or what `[workflows] step_timeout` in `config.toml` says.

## Trying and running

In the app, use the workflow's [Test run](#testing) pane. From the command line:

```bash
civex workflow try load-readings --record 3f2b8c1e         # says what it would change
civex workflow run load-readings --record 3f2b8c1e
civex workflow run load-readings --sample 20 --dry-run     # tries the 20 changed last
civex workflow disable load-readings                       # and enable
```

A try saves nothing. A program that reaches outside Civex (a web request) still does.

To run it on many records, tick them in a list and choose **Run workflow**. That is
one run about all of them.

## Versions on a host

Publishing a workflow from a computer adds a version that waits. The workflow shows
**Version N available** with **Update**, and the running version stays as it is until
someone uses the new one. A workflow new to the host arrives off. **History** compares
versions and has **Use this version**. To share workflows, see
[the library](sync.md#sharing-workflows).

## Workflows from before format 2

A workflow without `format: 2` doesn't run, and there is no automatic upgrade: rewrite
it. The main changes:

| Before | Now |
|---|---|
| `plugin: civex.table@1` | `uses: civex/table` |
| `inputs: {rows: sheet.table}` | `gets: {rows: table}` |
| `civex.save_records@1`, `civex.set_fields@1` | `uses: civex/save` |
| a Files step | `inputs`, with `type: files` |
| a step's `files: [scan]` | a Records step, then `gets: [records, files]` |
| `record_schema` | the `schema` of a trigger. With `enabled: false` it still starts only by hand |
| `setup: hub:` and `setup: computer:` | `environment`, for both |
| `permissions: data:` | nothing: only Save changes records |
| `batch: true` | nothing: a run about many records is always one run |
| `$CIVEX_RECORDS`, `$CIVEX_IN`, `$CIVEX_OUT` | the folders `in/` and `out/` |
| `civex records set`, `civex file put`, `set.json`, `changes.json` | give a table and files, and save them |
| `civex warn` | a line in `out/warnings.txt` |
| `civex artifact upload` | [`keep: true`](#keeping-a-file-with-the-run) |

## Making and changing one

**Workflows → New workflow** offers a few starting points and opens the builder. A
workflow made there starts **off**: nothing starts it by itself until you turn it on.

- **Starts**: the kind of record it works on, what starts it by itself, and what it
  asks for when a person starts it.
- **Set up**: the environment, permissions and secrets.
- **The steps**: **+** adds one, and **Edit** opens it beside the others. **Gets** is
  chosen from what the steps above give. For a program, **Gives** lists what it leaves,
  each with **Keep to download**.

**Save** and **Discard** appear once something has changed. **See as text** in the
page's menu shows the file itself. What is wrong shows beside its field before you
save.

A setting that is a file-name pattern has **Build from an example…**: pick a name and
click the part you want.

Any text editor works too: changes to the file count from the next run.

### Testing

**Test**, on the right, tries the workflow on one record, as it is on screen, saved or
not. Your project is not changed.

- **Test on** names the record: the one you used last, or **Choose…**. **Make one up…**
  fills in the usual form for a record that exists only for the test.
- The ▷ on a card tests up to that step.
- Between two cards, a strip marked "test" says what the upper step gave. Click it to
  see the first rows, the file names or the value.
- After an edit, the results are marked out of date until the next test.
- **Open a terminal** on a program's step opens a shell with what the last test gave
  it. It is only on your own computer, and closes after 15 minutes without a key.
