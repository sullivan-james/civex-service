# Steps

A workflow's steps are either civex's own (`civex.table@1`, `civex.set_fields@1`,
...; see the [reference](../reference/plugins/table.md)) or a `run:` step: shell
commands that civex runs and whose changes it applies
([Workflows](workflows.md)). Custom code is `run:` steps only.

## From a plugin

Custom plugins (`plugin: project.something`, `script:` and `cmd:` steps) were
removed. A workflow that has one is refused when it is saved, run or installed
from the library, with a message pointing here.

Turn a plugin into a `run:` step: its `invoke` becomes a script that reads the
record and its files from the step's environment and writes what it computed.
The `Ctx` calls become `civex` commands or files in `$CIVEX_OUT`.

A plugin that read the table in a file field and returned values for
`civex.set_fields`:

```python
# _civex/plugins/calculate_contour_statistics.py (before)
class Plugin(PluginBase):
    id = "project.calculate_contour_statistics"
    inputs = [IOSpec(name="table", type="table")]

    def invoke(self, inputs, config, ctx):
        stats = calculate_statistics(read_rows(inputs["table"]))
        return {"updates": stats}
```

with `parse-csv` (`civex.table@1`) before it and `civex.set_fields@1` after,
becomes one step that keeps the algorithm in a file next to the workflow:

```yaml
name: Calculate Contour Statistics
record_schema: Selection
triggers:
  record_updated: {schema: Selection, fields: [contour_file]}
steps:
  - id: statistics
    run: |
      csv=$(civex file get "$CIVEX_RECORD_ID" contour_file)
      python3 tools/contour_statistics.py "$csv"
```

where `tools/contour_statistics.py` is the old file with the `Plugin` class
removed: its functions (`calculate_statistics` and what it uses) stay, and a
`main` reads the CSV with pandas, calls `calculate_statistics` and writes
`{"<record id>": {"field": value}}` to `$CIVEX_OUT/set.json`
(`os.environ["CIVEX_RECORD_ID"]`, `os.environ["CIVEX_OUT"]`). civex applies it
like `civex records set` would, with the same validation and history.

What changes from a plugin:

| Plugin | `run:` step |
|---|---|
| `inputs["table"]` from `civex.table@1` | read the file yourself: `civex file get ID FIELD` |
| `ctx.get_context_record()["id"]` | `$CIVEX_RECORD_ID` |
| `ctx.patch_record(id, fields)` | `civex records set ID field=value`, or `set.json` |
| `ctx.create_record(...)` | `civex records create SCHEMA field=value` |
| `{"updates": ...}` into `civex.set_fields@1` | the script sets the fields itself |
| dependencies in the PEP 723 header | install them in the step (`pip install`) or run it in an `image:` |

## Reusable steps

A folder of the workflow's files with a `step.yaml` is a step any step of the
workflow can use, with options a person fills in:

```yaml
# steps/<workflow>/contour/step.yaml
name: Contour statistics
description: Counts the contours in a file.
image: python:3.12-slim@sha256:...      # optional; else the workflow's
options:
  threshold: {type: number, label: Threshold, default: 0.5}
  mode: {type: choice, choices: [fast, full], default: fast}
  note: {type: string, label: Note, required: false}
files: [contour_file]                    # optional, as a step's `files:`
run: |
  python stats.py
```

```yaml
# the workflow
steps:
  - id: stats
    uses: ./contour
    with: {threshold: 0.7}
    timeout: 600                          # env, continue-on-error, ... still apply
```

The step runs the folder's `run:` with the folder as its working directory,
and the options (`with:` over the defaults) arrive as `$CIVEX_PARAMS`, exactly as
a step's `params` do. An option is a `string`, `number`, `integer`, `boolean` or
`choice` (with `choices`); it is required unless it has a `default` or says
`required: false`. A step's own `image` wins over the folder's, the folder's over
the workflow's. A step can't have both `uses:` and `run:`.

Saving the workflow refuses a `uses:` with no `step.yaml` in that folder, a key
in `with:` that is not an option, a value of the wrong type or a required option
left out. A `{from_field: ...}` value is not type-checked: it is read when the
step runs. The builder shows a folder's options as a form. Steps that use a
folder share a job's sandbox like any `run:` step.

Using a folder of another project (`uses: owner/repo/folder@v1`) is not
supported yet: it is refused with that message unless a host supplies a
`StepSource` (`Project.step_source`), which hands civex the files of the folder
a reference names.

## What a commands step gets and gives

A commands step reads what it **gets** from `$CIVEX_IN` and leaves what it
**gives** in `$CIVEX_OUT`, in the same shapes. Each is one name:

| Shape | In `$CIVEX_IN` and `$CIVEX_OUT` |
|---|---|
| a value | the text file `<name>` (a string or number as text; structured values as JSON) |
| a table | the CSV `<name>.csv` (every cell text) |
| files (one file, or a set) | the folder `<name>/` holding them (a record's file is `<name>/<its filename>`) |

What it gets is listed in `inputs:` (`name: <step>.<output>`, or
`name: __record__.<field>` for a field or file of the record the workflow runs
on). A small value (4 KB or less) is also in `$CIVEX_IN_<NAME>`; a file, table or
set is the path in `$CIVEX_IN_<NAME>` (a name that is not shell-safe has none).
What it gives is listed in `outputs:`: each name must be there when the step
ends, or it fails naming it. Anything else left in `$CIVEX_OUT` is scratch: the
run's step lists its names so the editor can offer to declare them. A later
built-in takes a table as `<step>.<name>`. The `civex` command is for what the
step does to records (`records set` and `create`, `file put` to attach a file to
a record), warnings and failures, lookups and artifacts.

## Declared outputs and loops

A later step can run once for each item of an output.

```yaml
steps:
  - id: list
    outputs: [rows, total]        # the step must give both, or it fails naming the missing one
    run: |
      ls *.csv | awk 'BEGIN{print "name"}{print}' > "$CIVEX_OUT/rows.csv"
      ls *.csv | wc -l > "$CIVEX_OUT/total"
  - id: each
    for_each: list.rows            # one run per row
    run: echo "$CIVEX_ITEM_NAME ($CIVEX_ITEM_INDEX of $CIVEX_ITEM_COUNT)"
```

`for_each: <step>.<output>` takes a table (`<name>.csv`: each row), a set of
files, a list, or a text output (a JSON array, else one item per line); at most 500
items. Items run one after another. The step sees `$CIVEX_ITEM` (the item as
JSON), `$CIVEX_ITEM_INDEX`, `$CIVEX_ITEM_COUNT`, and for a row each
shell-safe column as `$CIVEX_ITEM_<COLUMN>` (a plain value is
`$CIVEX_ITEM_VALUE`). An item that fails is a `fail` warning on the step and
the others go on; every item failing fails the step. What the items gave is
gathered for later steps: a text output becomes the list of each item's value
(null where one failed), tables are joined, counts add, and `items` and
`items_failed` say how many. A step with `for_each` runs in its own sandbox,
not in a shared job.

### Giving files

A step can give a set of files: write them under `$CIVEX_OUT/<name>/` and
list `<name>` in `outputs:`. A later step with `for_each: <step>.<name>` runs
once per file, with `$CIVEX_ITEM_NAME` (the file's name) and
`$CIVEX_ITEM_PATH` (the file, in the step's own folder). At most 500 files.
To attach a file to the record instead, use
`civex file put "$CIVEX_RECORD_ID" <field> <path>`.

## Context and lookups

Each line of `$CIVEX_RECORDS` carries the record's `context` (the values `context:`
asked for) and `lookup`: a name for the path of the file a `lookup:` fetched,
relative to the folder that holds `$CIVEX_INPUT_DIR`.

## Schemas and collections

A step can ask what the project looks like without a server: `civex schemas`
lists the schemas (one JSON line each, with their fields: `name`, `dtype`,
`required`, `restrictions`, `default_value`), `civex schemas get NAME` shows one
and `civex collections` lists the collections the run may write to (`--names`
prints only the names). They read files civex stages beside `$CIVEX_RECORDS`
(`$CIVEX_SCHEMAS`, `$CIVEX_COLLECTIONS`) when the step starts.

## Finding records

```yaml
needs:
  capabilities: [find_records]
steps:
  - id: duplicates
    run: |
      civex records find sample --where "name=$NAME" --fields name,date --limit 20
```

`civex records find SCHEMA [--where field=value ...] [--limit N] [--fields a,b]`
prints the project's records of that schema, live, one JSON line each
(`{"id", "schema", "fields"}`, like `$CIVEX_RECORDS`, plus `collection`). `--where`
is the same `field=value` as `civex record find`, repeatable; `--limit` defaults
to 1000. It reads what civex has stored: changes no Save to record step has written yet
(its own or an earlier step's) are not in it. A step that finds records an
earlier step made needs a Save to record step between them (code, Save to record, code). The records are the ones the workflow's
account may read, in any collection.

It needs the workflow to say so: `needs.capabilities` must list `find_records`
(or `read`, which grants it). Without that, `$CIVEX_SOCKET` is not set and the
command says so. The command talks to a unix socket the host serves for the step,
one request per connection and one line of JSON each way (version 1); a page holds
at most 500 records and 8 MiB, and the command asks for the next until it has
`--limit`. No network port is involved.

## Deleting records

`civex records delete ID...` deletes records of the step (`$CIVEX_RECORD_ID`, the
ids in `$CIVEX_RECORDS`, its children): a `{"op": "delete", "record": id}` line
in `changes.json`, applied at the workflow's Save to record step like `set` (validation,
history, triggers and the workflow account's permission to delete). Naming any other record is an
error. The workflow must list `delete` (or `delete_record`) in
`needs.capabilities`, or nothing the step changed is applied. A record deleted
disappears from `civex records` for the steps after it, and can be restored from
Activity.
