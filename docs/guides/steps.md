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

## Handing a table to a later step

A `run:` step can hand a table to a later built-in: write
`$CIVEX_OUT/tables/<name>.csv` (every cell is read as text), and a later step's
input `<step id>.<name>` receives it, for example `inputs: {rows: make.rows}` on
a `civex.save_records@1` step. A table name is letters, digits, `_` and `-`.

## Context and lookups

Each line of `$CIVEX_RECORDS` carries the record's `context` (the values `context:`
asked for) and `lookup`: a name for the path of the file a `lookup:` fetched,
relative to the folder that holds `$CIVEX_INPUT_DIR`.
