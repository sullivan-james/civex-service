# Examples

Six workflows for a small library: **books** with a cover, an ISBN, a
publisher and a year, and **loans** that say which book, who borrowed it, when
it is due and when it came back. Each one is a whole workflow file; to use one,
go to **Workflows → New workflow**, switch to **YAML** and paste it, or put the
file in the project's `_civex/workflows/` folder.

![Workflows: the six examples, with what starts each one and its last run](../assets/screens/automate/04-workflows.png)

The steps that run a program use `image: python:3.12-slim`, so the computer that
runs them needs Docker (see [Steps](steps.md)). A step can't reach the internet
unless the workflow lists the hosts under `needs: network:`.

## Check a loan when it is saved

A loan that is past its due date, or marked returned with no due date, gets a
warning. The warning doesn't stop the save: it shows on the run, and on the
Runs page beside the loan.

```yaml
--8<-- "_screenshots/loans/check-loan.yaml"
```

In the builder, the same workflow is two steps: the program, then **Apply
changes**, which civex adds after a program step.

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
saved. Each step's ▷ button tests the workflow up to that step.

![The check-loan workflow with the Test run pane: tested on Mei Lin, one warning, would change nothing](../assets/screens/automate/06-test.png)

## Make a thumbnail from a book's cover

When a book's cover changes, a step shrinks it to a 200-pixel thumbnail and
puts it in the book's `thumbnail` field. Its last step, **Apply changes**,
saves what the earlier steps asked for; without it a run changes nothing.

```yaml
--8<-- "_screenshots/loans/cover-thumbnail.yaml"
```

`setup:` runs before the step (here, installing Pillow), which is why the
workflow may reach `pypi.org`. `files: [cover]` brings the cover file to the
step; `civex file get` and `civex file put` read and write a record's files.

## Fill in a book from its ISBN, and retry the ones that failed

When a book's ISBN changes, a step looks it up on Open Library and fills in the
publisher and year.

```yaml
--8<-- "_screenshots/loans/fill-from-isbn.yaml"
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
per loan; `enabled: false` means it never starts by itself.

```yaml
--8<-- "_screenshots/loans/overdue-report.yaml"
```

To run it: open the loans, select them all, and choose **Run workflow on N →
overdue-report**. The file is under **Artifacts** on the run's page.

![The overdue-report run: steps done, and the overdue artifact with a Download button](../assets/screens/automate/02-report-run.png)

<!-- host -->
!!! note "Every Monday, on a server"

    A server can start it on a schedule. Add `runs_on: server` and a
    `schedule` trigger (times are UTC), and leave out `enabled: false`:

    ```yaml
    runs_on: server
    batch: true
    triggers:
      record_updated: {schema: loan}
      schedule: {cron: "0 7 * * 1"}   # Mondays at 07:00
    ```
<!-- /host -->

## Add loans from a spreadsheet

Three built-in steps and no code: the person who starts it picks a file, the
table step reads its rows, and the last step saves each row as a loan. Column
headings are matched to the loan's fields by name or label.

```yaml
--8<-- "_screenshots/loans/import-loans.yaml"
```

For a one-off spreadsheet, **Import** does the same with a preview (see
[Import a spreadsheet](../how-to/import-data.md)). A workflow is for the same
kind of file again and again.

## Read a run's page

Click a run on **Runs** (or a workflow's **Runs** tab) to open it. From the top:

- **Status**, how long it took, **Why it ran** (by hand, a record changed, a
  schedule) and the record it ran on.
- **Steps**: each one's time and result; click one to see its output.
- **What it changed**: the records the run saved, field by field.
- **Problems**: the warnings and failures, each with the record it is about.
- **Artifacts**: files the run kept, to download.
- **Log**: everything the steps printed.

**Run again** starts the same workflow on the same records.
