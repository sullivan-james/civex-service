# `civex/table`  (Table)

Reads a table from a spreadsheet or text file: **CSV, TSV or Excel** (`.xlsx`).
Several files are read in order of name and their rows put one after another.

<!-- civex:tables -->

```yaml
- id: sheet
  uses: civex/table
  gets: {files: sheets}

- id: keep
  uses: civex/save
  gets: {rows: table}
  config: {schema: Sample}
```

## Text files

By default (`delimiter: auto`) the step works out whether a text file separates
its columns with commas, tabs or semicolons from the file's own lines (fields
inside double quotes are ignored). To fix it, set `delimiter` to one character or
a name (`comma`, `tab`, `semicolon`, `pipe`, `space`; `\t` also means tab), or give
`delimiters` a list the file may use (`[comma, tab]`): the one that splits every
line into the same number of fields wins, then the one that appears most, then the
one listed first. A multi-character `delimiter` is passed to pandas, which reads it
as a regular expression. A byte-order mark at the start of a UTF-8 file (common
from Excel) is dropped, so it doesn't end up in the first column's name.

## Excel files

The first sheet is read, or the one named in `sheet`. The file is recognised by
its name ending in `.xlsx`, `.xlsm` or `.xls`.
