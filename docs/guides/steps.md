# Steps

A workflow's steps are Civex's own ([Records](../reference/plugins/records.md),
[Table](../reference/plugins/table.md), [Value from the file
name](../reference/plugins/value_from_filename.md) and
[Save](../reference/plugins/save.md)), or programs of yours: one command line,
`run: Rscript analysis.R`. This page is about writing a program for a step. For the
workflow around it, see [Workflows](workflows.md).

## A step in full

This workflow marks each sample whose reading is high. The first step reads the
records, the program works on them, and Save saves what it gave.

```yaml
format: 2
name: grade-samples
environment: {image: python:3.12-slim}
triggers:
  record_updated: {schema: sample, fields: [score]}
steps:
  - id: read
    uses: civex/records
    config: {fields: [score]}
  - id: grade
    name: Grade the samples
    run: python3 grade.py
    gets: [records]
    gives: {grades: table}
  - id: save
    uses: civex/save
    gets: {rows: grades}
```

`grade.py`, a file of the workflow:

```python
import csv
from pathlib import Path

with open("in/records.csv") as samples, open("out/grades.csv", "w") as out:
    grades = csv.writer(out)
    grades.writerow(["id", "grade"])
    for sample in csv.DictReader(samples):
        if sample["score"]:
            grades.writerow([sample["id"], "high" if float(sample["score"]) > 5 else "low"])
Path("out/grades.types.csv").write_text("name,dtype\nid,string\ngrade,string\n")
```

The `id` column is Civex's own id for the record, which is how Save knows which
record each row changes.

## What a step gets and gives

What a step gets is in the folder `in/`, and what it gives it leaves in `out/`.
Both are named by the workflow's `gets` and `gives`, and are one of three kinds:

| Kind | Where | What it is |
|---|---|---|
| `table` | `in/NAME.csv` and `in/NAME.types.csv` | A CSV with a heading row, and its columns' types: a CSV with the headings `name` and `dtype` |
| `files` | `in/NAME/` | A folder of files |
| `value` | `in/NAME.txt` | One line of text, a number or a date |

- A column's type is `integer`, `float`, `boolean`, `date`, `datetime`, `string`
  or `file`. A table given without its `.types.csv` has its types guessed from the
  first 1,000 rows, with a warning.
- An empty cell is no value. Save leaves that field as it is.
- A `file` cell is the file's path in a `files` port. A Records step gives both:
  `in/records.csv` says `scan.tif`, and the file is `in/files/scan.tif`.
- A step that doesn't leave something it says it gives fails. A file it leaves that
  isn't in `gives` is dropped, with a warning.

`gets: [records]` takes what a step above gave under the same name.
`gets: {samples: records}` takes it under another: `in/samples.csv`.

## Where it runs

The working folder holds the workflow's own files, so `python3 grade.py` finds its
script. The command is one line run with `bash -e`: put anything longer in a script.
What it prints is its log. Exiting with 0 is a success; anything else fails the
step, and a run with a failed step saves nothing.

To warn without failing, write a line to `out/warnings.txt`. The run then shows as
**Finished with problems**.

Civex sets these variables:

| Variable | What it is |
|---|---|
| `CIVEX_RUN_ID` | The run's id |
| `CIVEX_CHUNK` | The part's number, from 1, in a step that is [split](#large-tables) |
| each name in `permissions: secrets:` | That secret's value, on a host |

## Many records

A run may be about one record or thousands: ticking many and choosing **Run
workflow** makes one run. The table then has a row for each, so loop over its rows
and never expect just one.

## Large tables

`split` runs a step on parts of its table, one after another, and puts what they
gave back together:

```yaml
steps:
  - id: classify
    run: python3 classify.py
    gets: [records]
    gives: {votes: table}
    split: {rows: 500}      # or `split: row`, one row each
```

A table is cut into at most 1,000 parts. A split step can't give a value.

## Looking things up

A step normally sees only what it gets. With `lookups: true` it can also ask the
project questions while it runs:

```yaml
steps:
  - id: compare
    run: bash compare.sh
    gets: [records]
    lookups: true
```

```text
civex records find SCHEMA [--where F=V ...] [--limit N] [--fields A,B]
civex records get ID [--parent] [--field F]
civex file get ID FIELD [--to PATH]
```

- `records find` and `records get` print a record a line, as JSON: `id`, `schema`,
  `parent` (the record it is inside), `fields` and `collection`. `--limit` is 1,000
  unless you say.
- `file get` fetches the file and prints its path. The most is 2 GiB.
- It sees what the workflow's account may read, as saved: nothing this run will
  save. It changes nothing.
- Each question is kept with the run. When you can, use a Records step instead: what
  it read shows on the run's page, and it is one read, not one for each record.

The command needs `python3` in the environment.

## A step several workflows use

Put the step in a folder of its own, `_civex/steps/classify/`, with its files and a
`step.yaml`:

```yaml
name: Classify
description: Votes on each selection.
run: python3 classify.py
config:
  type: object
  properties:
    threshold: {type: number, default: 0.5}
gets:
  - {name: selections, kind: table}
  - {name: models, kind: files, required: false}
gives:
  - {name: votes, kind: table}
```

A workflow names it with the hash of its `step.yaml`, so what it takes and gives
can't change unnoticed. Leave the hash out, and saving the workflow says what to write:

```yaml
steps:
  - id: classify
    uses: ./steps/classify@sha256:<hash>
    config: {threshold: 0.8}
    gets: {selections: records}
```

The settings are in `in/config.json`.
