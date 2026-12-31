# Examples

Workflows for a small library: **books** with a cover, an ISBN, a
publisher and a year, and **loans** that say which book, who borrowed it, when
it is due and when it came back. Each one is a whole workflow file; to use one,
go to **Workflows → New workflow**, choose **See as text** in the page's menu and paste it, or put the
file in the project's `_civex/workflows/` folder.

![Workflows: the examples, with what starts each one and its last run](../assets/screens/automate/04-workflows.png)

Each reads its records with a **Records** step, works on them in a short script, and
saves with a **Save** step. The scripts are files of the workflow. A host builds the
`environment`. A computer uses it when Docker is installed, else its own tools, so
`python3` has to be installed there. See [Steps](steps.md).

## Check a loan when it is saved

A loan that is past its due date, or marked returned with no due date, gets a
warning. The warning doesn't stop the save: it shows on the run, and on the
Runs page beside the loan.

```yaml
--8<-- "_screenshots/loans/check-loan.yaml"
```

The script, `check_loan.py`, in the workflow's folder:

```python
--8<-- "_screenshots/loans/scripts/check_loan.py"
```

`in/records.csv` holds the loans the run is about, one per row. Each line written to
`out/warnings.txt` is a warning on the run. There is no Save step, so this workflow
can't change anything.

![The check-loan workflow in the builder: runs on Loans when Due or Returned changes; Read the loan, then Check the loan](../assets/screens/automate/05-editor.png)

![A run of check-loan: one warning, Ana Ruiz is overdue](../assets/screens/automate/03-check-run.png)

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

`layers` installs Pillow on top of the image. Records gives the cover twice over: its
path in the `records` table, and the file itself in `files`. The script gives the same
two things back, and Save puts each picture in its book's `thumbnail` field. The script,
`thumbnail.py`:

```python
--8<-- "_screenshots/loans/scripts/thumbnail.py"
```

## Fill in a book from its ISBN, and retry the ones that failed

When a book's ISBN changes, a step looks it up on Open Library and fills in the
publisher and year. A step in an image has no internet unless `permissions: network:` says
so. On a host, name the one site it needs, `steps: [openlibrary.org]`. A computer can't
limit a step to one site, so there it is `any` or nothing, and
[without Docker](workflows.md#on-your-own-computer) nothing limits it.

```yaml
--8<-- "_screenshots/loans/fill-from-isbn.yaml"
```

The script, `look_up.py`:

```python
--8<-- "_screenshots/loans/scripts/look_up.py"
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

This workflow gives `overdue`, a table, and `keep: true` keeps it with the run as a
download. `enabled: false` means it never starts by itself.

```yaml
--8<-- "_screenshots/loans/overdue-report.yaml"
```

The script, `overdue.py`:

```python
--8<-- "_screenshots/loans/scripts/overdue.py"
```

To run it: open the loans, select them all, and choose **Run workflow → overdue-report**.
All of them are one run. The file is under **Kept files** on the run's page.

![The overdue-report run: steps done, and the kept file with a Download button](../assets/screens/automate/02-report-run.png)

<!-- host -->
!!! note "Every Monday, on a server"

    Schedules run on a host only. Use a `schedule` trigger (times are UTC) that
    says which records to read, and leave out `enabled: false`:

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
- **Save changes**: the last stage. It says what the run saved, or that nothing
  changed. In a test it reads **Would save**.
- **What it changed**: how many records of each kind, the fields it set, and
  the first records before and after, with **Undo** to take the run back.
- **Problems**: the warnings and failures, each with the record it is about.
- **Kept files**: what the run kept, to download.
- **Log**: everything the steps printed.

**Run again** starts the same workflow on the same records.
