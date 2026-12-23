# `civex/save`  (Save)

The only step that changes records. It says what to save; every Save of a run is
saved together when the run ends, or not at all when a step fails.

<!-- civex:tables -->

```yaml
- id: keep
  uses: civex/save
  gets: {rows: graded}
  config:
    schema: Selection
    match_on: [number]
```

## Which record a row is

A row changes the record that agrees with it on `match_on`; with no such record it
makes one. Left out, the table's `id` column decides, else the kind's first unique
key. That column holds Civex's own record ids, as a Records step gives them: a row
whose id is no record of the collection saved in is left out. With no
`collection`, that is the collection of the record the run was started on. For a table with ids of
its own, give `match_on`. A row changes only the fields it brings: an empty cell clears nothing, and a
row that changes nothing leaves no history.

A row that can't be placed (no key, a key an earlier row had, several records with
the key) or that its fields can't hold is left out and named, with the reason, on
the run's page. The rest are saved.

## Files

A cell of a file field is a path in the `files` port. Files without a table each go
in the record their name says: `filename_pattern` takes the key from the name, and
`file_field` is where the file goes. Two files with one key are both left out.

```yaml
- id: keep
  uses: civex/save
  gets: {files: contours}
  config:
    schema: Selection
    match_on: [number]
    filename_pattern: 'sel_([0-9]+)'
    file_field: contour
```

## Fixed values

`fields` are put in every record saved. With nothing else, the records the workflow
runs on are the ones saved.
