# Automation

Every time a [workflow](workflows.md) runs, by a trigger or by hand, it is a
**run** (a *job* on the command line). Runs wait their turn and go one at a time.

## Runs happen by themselves

Changes made in the app, over the API or from the command line start their
runs straight away. While runs are going, a bar at the bottom of the window
shows their progress.

**Run automation** on the **Runs** page runs whatever is still waiting (for
example after automation was stopped and resumed).

## The Runs page

**Runs** in the menu lists every run with its workflow, record, why it ran,
result and time. **+ Filter** narrows the list by workflow, status, trigger,
schema, time, error and so on, like a record filter. The filter is in the
address, so a filtered list can be linked.

When runs have failed, a box above the list says how many, **in N groups: why
they failed**: runs with the same workflow and error are grouped, so a thousand
failures read as the few causes they are. **Show** lists one group's runs, and
**Re-run N** repeats them once the cause is fixed.

To repeat chosen runs, tick them and click **Re-run N**, or **Re-run all N**
for everything the filter matches (up to 1,000). Runs that can't be repeated,
for example because their record was deleted, are listed with the reason.

## A run's page

Click a run to open its page. The top says **Why it ran**, the record it ran
on, and, while it runs, its progress.

- **Steps**: each step, in order, with how it went and its log.
- **Problems**: shown when something went wrong: the error, warnings, and the
  **Failed records** with the reason for each. A run that finished but skipped
  rows, or left files that matched no record, is never shown as a plain
  success.

While a run is going, **Stop** ends it before its next step. Afterwards, **Run
again** repeats it. On a server, **Run again on failed** repeats it for the
failed records only, and **Run fresh** starts without anything kept from
earlier runs.

??? note "From the command line"

    ```bash
    civex automation run              # run whatever is waiting, then exit
    civex automation run --watch      # keep running new ones (every 5 s; --interval)
    civex automation enqueue --workflow my-workflow --record 2d69dc46   # queue without running
    civex automation jobs --status failed     # pending|running|completed|failed|cancelled
    civex automation logs <job id>            # one run's log, and what started it
    civex automation stats                    # failures per step
    ```

    The command line calls a run a *job*.

    Over HTTP: `GET /api/jobs?filter=…`, `GET /api/jobs/failure-groups`,
    `POST /api/jobs/rerun` (`ids` or `filter`), `POST /api/workflows/{name}/run-many`.

## Stopping automation

Workflows can start each other, or themselves. civex ends a chain after 10
steps, but you can stop everything sooner: **Stop automation…** on the
**Runs** page. Until you click **Resume automation**:

- changes start no runs, waiting runs aren't picked up, and manual runs are
  refused; the pause holds when you close and reopen the project;
- a running run stops **before its next step** (a step already running
  finishes first);
- whatever a run already changed stays, and is in the records' history.

To stop one run, open it and click **Stop**.

??? note "From the command line"

    ```bash
    civex automation stop            # pause, and cancel waiting and running runs
    civex automation status          # paused or running, and how many wait
    civex automation resume
    civex automation cancel <job>    # one run
    civex automation delete <job>…   # remove runs (a waiting one never starts)
    civex automation delete --pending
    ```

    The pause is saved in `config.toml` (`[automation] paused = true`), so it
    holds for every terminal too.
