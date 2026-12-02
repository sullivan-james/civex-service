# Examples

Workflows for a small library: **books** with a cover, an ISBN, a
publisher and a year, and **loans** that say which book, who borrowed it, when
it is due and when it came back. Each one is a whole workflow file; to use one,
go to **Workflows → New workflow**, switch to **YAML** and paste it, or put the
file in the project's `_civex/workflows/` folder.

![Workflows: the examples, with what starts each one and its last run](../assets/screens/automate/04-workflows.png)

A step is one line, `run: python3 check_loan.py`: the commands themselves go in
a script file in the workflow's folder, next to the workflow. A host builds the
environment from `setup:`; a computer uses its own tools, so `python3` has to be
installed there. A step can't reach the internet unless the workflow's
`permissions: network:` says so (see [Steps](steps.md)).

## Check a loan when it is saved

A loan that is past its due date, or marked returned with no due date, gets a
warning. The warning doesn't stop the save: it shows on the run, and on the
Runs page beside the loan.

```yaml
--8<-- "_screenshots/loans/check-loan.yaml"
```

The script, `check_loan.py`, in the workflow's folder:

```python
import datetime, json, os, subprocess
today = datetime.date.today().isoformat()
for line in open(os.environ["CIVEX_RECORDS"]):
    loan = json.loads(line)
    f = loan["fields"]
    if f.get("returned") and not f.get("due"):
        note = "Returned, but it has no due date"
    elif f.get("due") and not f.get("returned") and f["due"] < today:
        note = f"Overdue since {f['due']}"
    else:
        continue
    subprocess.run(["civex", "warn", note, "--record", loan["id"]], check=True)
```

In the builder, the workflow is one step. A run saves what its steps asked for
once they are done, shown as its own stage, **Save changes**. This workflow
only warns, so there is nothing to save.

![The check-loan workflow in the builder: runs on Loans when Due or Returned changes; Check, then Apply changes](../assets/screens/automate/05-editor.png)

`CIVEX_RECORDS` is a file holding the records the run is on, one per line.
`civex warn ... --record <id>` ties the warning to one of them (`civex fail`
does the same and fails the run).

![A run of check-loan: one warning, Overdue since 2026-11-19, on Ana Ruiz's loan](../assets/screens/automate/03-check-run.png)

To refuse a value outright instead, so it can't be saved at all, use the
schema's own rules (required fields, allowed values, ranges): see
[Schemas and fields](schemas-and-fields.md).

## Try a step before you rely on it

Open a workflow and use the **Test run** pane on the right. Pick a record under
**Test on** (**Choose…** searches them), then click **Test**. The workflow runs
on that record and shows what it would change and any warnings; nothing is
saved. A step's ▷ button tests the workflow up to that step.

![The check-loan workflow with the Test run pane: tested on Mei Lin, one warning, would change nothing](../assets/screens/automate/06-test.png)

## Make a thumbnail from a book's cover

When a book's cover changes, a step shrinks it to a 200-pixel thumbnail and
puts it in the book's `thumbnail` field.

```yaml
--8<-- "_screenshots/loans/cover-thumbnail.yaml"
```

`setup:` lists what is installed before the steps run, for each place (here,
Pillow), which is why `network: setup` lets the workflow reach the internet
while it sets up and not afterwards. `files: [cover]` brings the cover file to
the step. `permissions: data:` says what a run may save: only a book's
`thumbnail` file. The script, `thumbnail.py`:

```python
import os, subprocess
from PIL import Image
book = os.environ["CIVEX_RECORD_ID"]
subprocess.run(["civex", "file", "get", book, "cover", "--to", "cover"], check=True)
picture = Image.open("cover")
picture.thumbnail((200, 200))
picture.save("thumbnail.png")
subprocess.run(["civex", "file", "put", book, "thumbnail", "thumbnail.png"], check=True)
```

The run's **Save changes** stage says what happened to the change: **saved**,
**not allowed** (with the reason, such as a field the workflow isn't allowed to
change) or **unchanged**.

## Fill in a book from its ISBN, and retry the ones that failed

When a book's ISBN changes, a step looks it up on Open Library and fills in the
publisher and year. `network: full` lets the step reach the internet; without
it a step has none.

```yaml
--8<-- "_screenshots/loans/fill-from-isbn.yaml"
```

The script, `look_up.py`:

```python
import json, os, subprocess, urllib.request
for line in open(os.environ["CIVEX_RECORDS"]):
    book = json.loads(line)
    isbn = book["fields"].get("isbn")
    if not isbn:
        continue
    url = f"https://openlibrary.org/isbn/{isbn}.json"
    with urllib.request.urlopen(url, timeout=20) as answer:
        found = json.load(answer)
    subprocess.run(["civex", "records", "set", book["id"],
                    f"publisher={(found.get('publishers') or [''])[0]}",
                    f"year={found.get('publish_date', '')[-4:]}"], check=True)
```

![Runs: fill-from-isbn and cover-thumbnail each updated a book, check-loan warned on two loans](../assets/screens/automate/01-runs.png)

A lookup can fail when the site is slow or down. On **Runs**, filter to the
workflow, tick the failed runs and click **Re-run N**, or use the ↻ button on one
row. On a run's own page, **Run again** does the same for that run.

<!-- host -->
!!! note "On a server"

    A run's page also offers **Run again on failed**, which starts the workflow
    again on only the records that failed.
<!-- /host -->

## A list of overdue loans, as a spreadsheet

This workflow writes `overdue.csv` and keeps it with the run as a download.
`batch: true` gives one run all the loans it is started on, rather than one run
per loan; `enabled: false` means it never starts by itself. The script,
`overdue.py`:

```python
import csv, datetime, json, os, subprocess
today = datetime.date.today().isoformat()
with open("overdue.csv", "w", newline="") as out:
    sheet = csv.writer(out)
    sheet.writerow(["Borrower", "Due"])
    for line in open(os.environ["CIVEX_RECORDS"]):
        f = json.loads(line)["fields"]
        if f.get("due") and not f.get("returned") and f["due"] < today:
            sheet.writerow([f.get("borrower"), f["due"]])
subprocess.run(["civex", "artifact", "upload", "overdue", "overdue.csv"], check=True)
```

```yaml
--8<-- "_screenshots/loans/overdue-report.yaml"
```

To run it: open the loans, select them all, and choose **Run workflow on N →
overdue-report**. The file is under **Artifacts** on the run's page.

![The overdue-report run: steps done, and the overdue artifact with a Download button](../assets/screens/automate/02-report-run.png)

<!-- host -->
!!! note "Every Monday, on a server"

    Schedules run on a host only. Add a `schedule` trigger (times are UTC),
    keep the `setup: hub:` part, and leave out `enabled: false`:

    ```yaml
    --8<-- "_screenshots/loans/overdue-report-weekly.yaml"
    ```
<!-- /host -->

## Add records from a spreadsheet

Use **Import** (see [Import a spreadsheet](../how-to/import-data.md)): it shows
a preview and says which rows it can't save. For the same kind of file again
and again, that page also has a workflow that does the import.

## Read a run's page

Click a run on **Runs** (or a workflow's **Runs** tab) to open it. From the top:

- **Status**, how long it took, **Why it ran** (by hand, a record changed, a
  schedule) and the record it ran on.
- **Steps**: each one's time and result; click one to open it.
- **Save changes**: the last stage. It says what the run saved, what was
  **not allowed** and why, or that nothing changed. In a test it reads **Would
  save**.
- **What it changed**: how many records of each kind, the fields it set, and
  the first records before and after, with **Undo** to take the run back.
- **Problems**: the warnings and failures, each with the record it is about.
- **Artifacts**: files the run kept, to download.
- **Log**: everything the steps printed.

**Run again** starts the same workflow on the same records.
