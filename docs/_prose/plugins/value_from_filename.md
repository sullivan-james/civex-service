# `civex/value_from_filename`  (Value from the file name)

Takes a piece of a file's name (a time, a sample number) as a value. To fill a field
from its file's name on every record, a **From the file name** rule on the field
needs no workflow.

<!-- civex:tables -->

**`date_format` tokens**

| Token | Matches | Example |
|---|---|---|
| `YYYY` | 4-digit year | `2024` |
| `MM` | 2-digit month | `03` |
| `DD` | 2-digit day | `15` |
| `HH` | 2-digit hour (24h) | `09` |
| `mm` | 2-digit minute | `30` |
| `SS` | 2-digit second | `00` |

All other characters in the format string are treated as **raw regex fragments** — not strftime codes. This lets you use `[-_]` to match either a dash or underscore as a separator:

```
YYYYMMDD[-_]HHmmSS   →  matches  20240315-093000  and  20240315_093000
```

Extracted datetimes carry no UTC offset: a timestamp in a filename is wall time where the file was made. When the value is saved it is read in the datetime field's `timezone` restriction, else the collection's timezone, else UTC, and stored as a UTC ISO 8601 string. Set the collection's timezone (`civex collection update NAME --timezone Europe/London`) so extracted times land on the right instant.

**Example**

The time in `20240315_093000.csv`:

```yaml
- id: when
  uses: civex/value_from_filename
  gets: {files: readings}
  config:
    pattern: '(\d{8}[-_]\d{6})'
    read_as: datetime
    date_format: 'YYYYMMDD[-_]HHmmSS'

- id: keep
  uses: civex/save
  gets: [value]
  config: {value_field: recorded_at}
```
