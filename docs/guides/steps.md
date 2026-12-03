# Steps

A workflow's steps are either civex's own (`civex.table@1`, `civex.set_fields@1`,
...; see the [reference](../reference/plugins/table.md)) or a command step: one
line, `run: Rscript analysis.R`, run with `bash -e` in the workflow's own folder.
The line is one line: put the commands in a script file in that folder and run
it. A run saves what the steps asked for when it ends
([Workflows](workflows.md)). Custom code is command steps only.

```yaml
name: analyse
setup:
  hub: {image: rocker/r-ver:4.4, commands: [Rscript -e 'install.packages("jsonlite")']}
  computer: {commands: [Rscript -e 'install.packages("jsonlite")']}
steps:
  - id: analyse
    name: Analyse the inventory sheet
    files: [sheet]            # only these file fields are given to the step
    run: Rscript analysis.R
```

`setup:` says, for each place, what is installed before the steps run. A host
builds it once and reuses it until a line changes; a computer runs the lines in
the workflow's own folder of tools, never in the system. A place with no setup
uses its own tools. Use `needs: resources:` for the time, memory and disk a step
can use, and `permissions:` for what a run does: save changes (`data`), wait
for review (`review`), reach the internet (`network`: sites for setup, and
`none`, `any` or a list of sites for the steps), use secrets (`secrets: [NAMES]`, on a host only) and, on a computer,
whether steps see only the workflow's folder or everything (`computer`). A step
has no image, variables, working folder or cache of its own.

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
# _civex/plugins/calculate_loan_statistics.py (before)
class Plugin(PluginBase):
    id = "project.calculate_loan_statistics"
    inputs = [IOSpec(name="table", type="table")]

    def invoke(self, inputs, config, ctx):
        stats = calculate_statistics(read_rows(inputs["table"]))
        return {"updates": stats}
```

with `parse-csv` (`civex.table@1`) before it and `civex.set_fields@1` after,
becomes one step that keeps the algorithm in a file next to the workflow:

```yaml
name: Calculate Loan Statistics
record_schema: Book
triggers:
  record_updated: {schema: Book, fields: [loans_file]}
steps:
  - id: statistics
    files: [loans_file]
    run: python3 loan_statistics.py
```

where `loan_statistics.py`, in the workflow's folder, is the old file with the `Plugin` class
removed: its functions (`calculate_statistics` and what it uses) stay, and a
`main` finds the CSV with `civex file get "$CIVEX_RECORD_ID" loans_file`, reads it with pandas, calls `calculate_statistics` and writes
`{"<record id>": {"field": value}}` to `$CIVEX_OUT/set.json`
(`os.environ["CIVEX_RECORD_ID"]`, `os.environ["CIVEX_OUT"]`). civex saves it
like `civex records set` would, with the same validation and history, if the
workflow's `permissions: data:` allows it.

What changes from a plugin:

| Plugin | `run:` step |
|---|---|
| `inputs["table"]` from `civex.table@1` | read the file yourself: `civex file get ID FIELD` |
| `ctx.get_context_record()["id"]` | `$CIVEX_RECORD_ID` |
| `ctx.get_record(id)`, `ctx.find_records(...)` | `civex records get ID`, `civex records find SCHEMA` ([related records](#related-records)) |
| `ctx.patch_record(id, fields)` | `civex records set ID field=value`, or `set.json` |
| `ctx.create_record(...)` | `civex records create SCHEMA field=value` |
| `{"updates": ...}` into `civex.set_fields@1` | the script sets the fields itself |
| dependencies in the PEP 723 header | install them in the workflow's `setup:` (`pip install ...`) |

## What a commands step gets and gives

A step finds what it works on in environment variables and leaves what it
changes in a folder of its own:

| Variable | What it is |
|---|---|
| `CIVEX_RECORDS` | a file with the records the run is on, one JSON record (`id`, `schema`, `parent`, `fields`) per line; `parent` is the id of the record it sits inside, or `null` |
| `CIVEX_IN` | a folder of what the step is given |
| `CIVEX_OUT` | a folder for what the step leaves: `set.json`, files to attach, and the `civex` command's own notes |
| `CIVEX_PRIOR_OUT` | the folders earlier steps of the run left, so a step can read what they asked for |
| `CIVEX_ARTIFACTS` | a folder for files the run keeps for people ([artifacts](workflows.md#artifacts)) |
| a declared secret | on a host, each name in `permissions: secrets:` is a variable of that name |

Other variables help with a single record (`CIVEX_RECORD_ID`) or the staged
files (`CIVEX_INPUT_DIR`). The `civex` command is for what the step does to
records (`records set` and `create`, `file put` to attach a file to a record),
warnings and failures, and artifacts. There is no way to hand a value to a
later step except through records and files, so do a job's work in one script.

## Steps that run on many records

A run on many records (a `batch` workflow, or a trigger that matches many) gives one
step all of them in `$CIVEX_RECORDS`. Start the `civex` command **once per run, not once
per record**: each start is a whole program launch (about a second on a small runner), and
for a short calculation that is nearly all of the run's time. A step that took 0.8 s per
record for a calculation that needs a millisecond hit its time limit on 95 records.

- **Read the files you were given where they are.** The files named in `files:` are staged
  at `$CIVEX_INPUT_DIR/<record id>/<field>/<filename>`: open them directly instead of
  `civex file get ID FIELD` for each record. Use `civex file get` for a record the step was
  not given (a related record).
- **Write what you change yourself.** `$CIVEX_OUT/set.json` (`{"<id>": {"field": value}}`)
  and `$CIVEX_OUT/changes.json` (one change per line, for example
  `{"op": "attach", "record": ID, "field": "ctr_file", "path": "files/ID.ctr", "filename": "CTR-7.ctr"}`
  with the file at `path` inside `$CIVEX_OUT`) are what `civex records set` and
  `civex file put` write; a script can write them for all its records in one pass.
- **Keep `civex warn` for the exceptions.** One call per record that has a problem is fine; one
  per record is not.
- **Set the time the whole batch needs** in `needs: resources: timeout:`, as the default is
  for one record.

## Schemas and collections

A step can ask what the project looks like without a server: `civex schemas`
lists the schemas (one JSON line each, with their fields: `name`, `dtype`,
`required`, `restrictions`, `default_value`), `civex schemas get NAME` shows one
and `civex collections` lists the collections the run can write to (`--names`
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
(`{"id", "schema", "parent", "fields"}`, like `$CIVEX_RECORDS`, plus `collection`). `--where`
is the same `field=value` as `civex record find`, repeatable; `--limit` defaults
to 1000. It reads what civex has stored: changes not saved yet
(its own or an earlier step's) are not in it: they are saved when the run ends.
The records are the ones the workflow's account may read, in any collection.

It needs the workflow to say so: `needs.capabilities` must list `find_records`
(or `read`, which grants it). Without that, `$CIVEX_SOCKET` is not set and the
command says so. The command talks to a unix socket the host serves for the step,
one request per connection and one line of JSON each way (version 1); a page holds
at most 500 records and 8 MiB, and the command asks for the next until it has
`--limit`. No network port is involved.

## Related records

With the same capability a step reads any record the workflow's account may
read, not only its own, and that record's files. In a library where each `Copy`
sits inside its `Book`:

```yaml
name: Label the copy
record_schema: Copy
needs:
  capabilities: [find_records]
steps:
  - id: label
    run: bash label.sh
```

```bash
# label.sh: the book this copy belongs to, then the cover of another edition
title=$(civex records get "$CIVEX_RECORD_ID" --parent --field title)
isbn=$(civex records get "$CIVEX_RECORD_ID" --parent --field first_edition_isbn)
id=$(civex records find Book --where "isbn=$isbn" --limit 1 \
       | python3 -c 'import json, sys; print(json.loads(sys.stdin.readline())["id"])')
cover=$(civex file get "$id" cover)
```

- `civex records get ID` prints a record as one JSON line. One of the step's
  own comes from `$CIVEX_RECORDS` (with earlier steps' changes); any other is
  read live. `--parent` prints the record's parent instead (the record named by
  its `parent`); `--field NAME` prints one field's value.
- `civex file get ID FIELD` prints the path of the file in that field. One of
  the step's own records' files is already there; any other record's is fetched
  to the step's temporary folder, or to `--to PATH`, and kept there for the
  rest of the step. It comes in pieces, so memory stays small however large it
  is; a file over 2 GiB is refused. A field that holds several files is refused.
- A record the account may not read answers as if it did not exist, and so do
  its files. Reads are live: changes not saved yet are not in them.

## Deleting records

`civex records delete ID...` deletes records of the step (`$CIVEX_RECORD_ID`, the
ids in `$CIVEX_RECORDS`): a `{"op": "delete", "record": id}` line
in `changes.json`, saved when the run ends like `set` (validation,
history, triggers and the workflow account's permission to delete, and `delete` in the workflow's `permissions: data:`). Naming any other record is an
error. The workflow must list `delete` (or `delete_record`) in
`needs.capabilities`, or nothing the step changed is applied. A record deleted
disappears from `civex records` for the steps after it, and can be restored from
Activity.
