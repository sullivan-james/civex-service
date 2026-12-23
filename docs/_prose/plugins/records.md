# `civex/records`  (Records)

Reads records from the project, as they are when the step runs, into a table: one
row per record, with its `id` and a column per field. The files those fields hold
come as a folder; a file's cell is its path in it.

With no `schema` it gives the records the workflow runs on. A step never sees what
the same run's Save steps will save: they save when the run ends.

<!-- civex:tables -->

```yaml
- id: read
  uses: civex/records
  config:
    schema: Selection
    inside_run: true          # only those inside the records of this run
    fields: [number, wav]
  gives:
    selections: {slot: records}
    wavs: {slot: files}
```
