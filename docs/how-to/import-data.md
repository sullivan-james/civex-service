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
[Save](../reference/plugins/save.md) steps, so the same
import can be scripted as a workflow, as below.

## A folder or a drive

**Goal:** bring a folder of files (an external drive, often many terabytes)
into a collection, each file in the record it belongs to, with fields read
from the folder and file names. Saved, so the next drive laid out the same way
takes two clicks. Only in Civex Desktop: it reads folders on your computer.

### 1. Choose the folder

**Import files** in the sidebar (or a collection's **New** menu), then
**Choose…**. Civex reads
names and sizes only (nothing is opened) and shows how many files, folders and
bytes there are. Tick the types of file and the folders to take.

**Copy into Civex storage** copies each file into the project's drives, so the
original drive can be put away. **Track them where they are** leaves them on
their drive instead: see [Track files where they are](#track-files-where-they-are).

### 2. Say what the folders are

Each folder name has one menu. Folders are asked about by what they are in, so
some can be deeper than others, and what is inside appears as you choose:

- **Each folder is a** record: *Encounter, by Encounter Name* makes one
  encounter of each folder. The field named is the one the folder's name fills.
- **The name is a detail of what is inside**: a folder of all the encounters of
  one species is *Encounter: Species*.
- **The files go in** the record they are inside: *Recording: Recording File*.
- **Each file is a** record of its own: *Recording, in Recording File*. What
  the parts of its name hold is asked underneath.
- **Just a folder** looks inside it; **Skip** leaves it out.

Only what a name can be is offered: a start time for a name that is one, and a
file field for the types of file it takes.

To say many at once, tick the names and set them together, or set **Every other
folder**, which also holds for folders met later.

**Rule for files** takes files by how they are called, however deep they are:
`*.csv`, in folders called `*wav clips` or in any. Rules are tried first, in
order, and folders they leave nothing in are not asked about.

**Rule for folders** is for names written a little differently. `wav*` takes
every name that starts so, whatever its case. `{1}_{2}` reads two parts, each
with its own menu. Between slashes, `/s(\d+)/`, it is a regular expression
whose groups are the parts. A folder set by its own name keeps that; after it
the first pattern that matches is used. **Make a rule of them** turns the names
you ticked into one.

Names set one by one hold only for those names. Rules and **Every other
folder** are what lets a saved import take the next drive without asking.

Where each file is a record, Civex lists what it finds in the files' names: a
number with the word before it, a date, and what changes from name to name.
**Write my own pattern** (`sel_{1}_*`) reads them your way, and says how many
names it can't read. The file's ending may be left out.

**Where the files go** shows the folder itself, with where each file goes as
things stand. Show only the files still to place, or those of one rule.

**Names written in more than one way** lists names that differ only in capitals,
spaces, `-` or `_`, those of records you have included. Each makes a record of
its own until you say they are one. Any other two names can be said to be the
same there too. It is kept with the import.

Times in names carry no time zone. When the collection has none set, you are
asked for it; until it is set they are taken as UTC.

A detail that is another record (a species) is the one called exactly that. For
any other name you are asked once: which record, a new one, or none.

**What you'll get** counts the records as you go, and the files still to place.
Files you don't place stay out.

A record there already is found by the fields that must be unique in its kind,
inside the record above it, and used: what it has no value for is filled in,
and what differs is kept and said in the check. Otherwise it is made. If its
file field is empty, the file goes in it.

A saved import remembers all of this. On the next folder it asks only about
names it hasn't met.

### 3. Check, then start

**Check** goes through the whole folder (names only) and says how many files
fit, how much would be copied, the room on your drives (connected now, and with
the ones that aren't), how much would be sent to a server you sync with, and
about how long it takes. The records above the files are listed as new or
already there.

**What the collection will look like** is the collection as the import would
leave it, in a copy: nothing is saved yet. Go through it as usual, and change
it: edit a record, tick many and **Edit** them, or delete one to leave its file
out this time. The import does the same. What new records still need is said above it, and
has to be filled in before you start. Of a very large folder it shows the first
5,000 files.

A folder that is a record you already have under another name can be pointed at
it under **Match with records already there**.

Choose what happens to files already in the collection:

| The file is in the collection | Default | Or |
|---|---|---|
| with the same values | Skip | Add again |
| with other values | Leave out, I decide | Add |
| Another file has the same values (a changed file) | Leave out, I decide | Replace the file, Add as new |

Name the import and **Start** (or **Try 20 files first**). Above 1 GB, you
confirm the size first. **Stop** (on the run's page or the status bar) stops
at the next chunk; **Carry on** starts where it stopped. Files already copied
are never copied again.

When it finishes, files left for you are listed by case, with what can be done
with all of them. Nothing on the drive is changed, ever.

From the command line:

```bash
civex import-files new "Camera survey" /media/drive -c photos -k photo --ext tif
civex import-files new Clips /media/drive -c sea -k selection --file-field clip \
  --rename s=encounter.name --rename datetime=recording.start --set encounter.place=Hawaii
civex import-files check camera_survey /media/drive
civex import-files run camera_survey /media/drive    # Ctrl-C stops; resume carries on
civex import-files left <run> && civex import-files decide <run> same_values_other_file replace
```

## Track files where they are

**Goal:** use files that stay on their own drive (a big external disk, a
network share) without copying them into Civex. Copying is the usual way;
track a drive only when it is always to hand and too big to copy.

In step 1, choose **Track them where they are**. The check says how much Civex
will read; above 1 GB you confirm it. Each file is read once, to fingerprint
it, and becomes a record like any other. Civex **only reads** a tracked drive:
it never changes, moves, renames or deletes anything on it. It writes one
small hidden file at the drive's top, `.civex-volume`, to know the drive again
wherever it is connected. (On a share that can't take it, Civex knows the
drive by where it is instead.)

The drive shows under **Settings → Storage** as one row marked *Tracked*. Its
page lists the folders tracked on it and:

- **Check now** looks at every file's size and time. A file that changed is
  flagged as *Changed*, never replaced on its own: **Use as it is now** reads
  it again and its records follow. A file that is gone is shown as *Missing*;
  its records stay, and it is used again once it is back as it was.
- **Stop tracking** makes Civex forget a folder's files. The files stay on the
  drive. Records whose files were only there can go too (to Recently
  deleted).
- When the drive is unplugged, its files show as on that drive, not
  connected. If Civex can't find the drive by its hidden file (deleted, or a
  share mounted again), the page says so: pick the drive from those connected
  now. Civex reads a few of its files again first, and refuses a drive that
  isn't the same.

Files on a tracked drive are sent to a server you sync with straight from the
drive. Every time a file is used, its size and time are checked first; a file
that changed without either showing is caught when it is read, and not used.

Only in Civex Desktop. From the command line:

```bash
civex import-files run camera_survey /media/drive --track   # --read-limit 50 to read at most 50 MB/s
civex store tracked list
civex store tracked check tracked-drive
civex store tracked files tracked-drive --state changed
civex store tracked accept tracked-drive survey/site_A/2024-03-14/cam2_0412.tif
civex store tracked pick tracked-drive            # lists the connected drives; add one's path to pick it
civex store tracked untrack tracked-drive survey --remove-records
```

## A folder of files, inside a record

**Goal:** turn a folder of scans, images or documents into records without
adding them one by one. Here, an author's scanned letters become *letter*
records inside that author.

A folder import is a short workflow, so it can be scripted and run again on the
next folder: a workflow saved once is run from a record's page or the Workflows
page.

Save this as `_civex/workflows/load-letters.yaml` (or paste it into **Workflows → New workflow**):

```yaml
format: 2
name: load-letters
inputs:
  scans: {type: files, label: Scanned letters}   # chosen when it is run
steps:
  - id: save
    uses: civex/save
    gets: {files: scans}
    config:
      schema: letter
      if_exists: add_new       # a record for every file
      file_field: scan
```

Then open the author and run **load-letters** from the record's page: it asks
for the files. Or:

```bash
civex workflow run load-letters --record 2d69dc46 --input "scans=letters/*.pdf"
```

Each new letter is created inside that author. To read values out of the
file names as well, see [Fill fields from file names](fill-fields-from-filenames.md).
For tables, the [Table](../reference/plugins/table.md) and
[Save](../reference/plugins/save.md) steps do the same for
CSV, TSV and Excel files; with **Match records by** (or a unique key on the kind of record) a
row updates the record already there, so importing the same table again changes
nothing.

On your own computer you can choose a whole folder in the run dialog: the files are
read where they are and nothing is uploaded, so it is much faster for many files.

## See also

- [Collections & records](../guides/collections-and-records.md): adding records
  one at a time.
- [Schemas & fields](../guides/schemas-and-fields.md): units, timezones and partial
  dates, which decide how imported values are read.
