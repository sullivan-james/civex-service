# Import data

## A spreadsheet

**Goal:** bring a CSV or Excel file into a collection as records.

### 1. Choose the file

Open the collection, then **New → Import spreadsheet**. (From **Collections**,
**Import spreadsheet** asks which collection too.) Drop the file on the page,
or click to choose it. A large file is fine: it is read a part at a time.

![Import spreadsheet: drop a file here](../assets/screens/import/01-choose-file.png)

### 2. Say where the columns go

Under **Put the rows in**, choose the kind of record the rows are, or **A new
kind of record**, which makes a field of every heading. Then, for each column,
**Goes in** a field, **A new field** (its type is guessed from the first rows;
change it under **As**), or **Leave out**.

![Each column of the file goes into a field of Book](../assets/screens/import/02-columns.png)

Importing a file again, with changes? Under **A row is a record already saved
when this matches**, choose the column that identifies a record, and under
**If a matching record is saved**, whether it is changed or left alone.

### 3. Check

Click **Check**. Nothing is saved yet: you see how many records would be
added, changed, are already there or would not be saved, and why each row that
won't work won't (a value that isn't a number in a number field, a date that
isn't a date, a key repeated).

![Check: three rows to add, one not saved because its date isn't a date](../assets/screens/import/03-check.png)

Fix the file and choose it again, or go on without those rows.

### 4. Import

Click **Import N rows**. It shows its progress, then what it did.

![Done: three added](../assets/screens/import/04-done.png)

The whole import is one change in **Activity** (**See what changed**), so it
can be undone in one go: see [Undo a mistake](undo-mistakes.md).

Values are read as written: `007` stays `007`, and a column is only taken for
numbers or dates when every value in the first rows is one. Records that belong
inside another record are not imported this way.

??? note "If an import stops part way"
    If an import stops part way and is run again, rows that were saved already
    are added a second time unless a column matches them. Choose a matching
    column when the file may be imported more than once.

The wizard runs the [Table](../reference/plugins/table.md) and
[Save as records](../reference/plugins/save_records.md) steps, so the same
import can be scripted as a workflow, as below.

## A folder of files

**Goal:** turn a folder of scans, images or documents into records without
adding them one by one. Here, an author's scanned letters become *letter*
records inside that author.

A folder import is a short workflow, so it can be scripted and run again on the
next folder: a workflow saved once is run from a record's page or the Workflows
page.

Save this as `_civex/workflows/load-letters.yaml` (or paste it into **Workflows → New workflow**):

```yaml
name: load-letters
record_schema: author           # run it on an author
steps:
  - id: scans
    plugin: civex.files@1
    config:
      source: run              # chosen when it is run
      label: Scanned letters

  - id: insert
    plugin: civex.save_records@1
    config:
      schema: letter
      if_exists: add_new       # a record for every file
      file_field: scan
    inputs:
      files: scans.files
```

Then open the author and run **load-letters** from the record's page: it asks
for the files. Or:

```bash
civex workflow run load-letters --record 2d69dc46 --input "scans=letters/*.pdf"
```

Each new letter is created inside that author. To read values out of the
file names as well, see [Fill fields from file names](fill-fields-from-filenames.md).
For tables, the [Table](../reference/plugins/table.md) and
[Save as records](../reference/plugins/save_records.md) steps do the same for
CSV, TSV and Excel files; with **Match records by** (or a unique key on the kind of record) a
row updates the record already there, so importing the same table again changes
nothing.

On your own computer, a **Files** step can read a whole folder instead
(`source: folder`, or choose a folder in the run dialog): the files are read from
disk where they are, nothing is uploaded, and files already stored are skipped, so
it is much faster for many files.

## See also

- [Collections & records](../guides/collections-and-records.md): adding records
  one at a time.
- [Schemas & fields](../guides/schemas-and-fields.md): units, timezones and partial
  dates, which decide how imported values are read.
