---
audience: desktop
---

# PostgreSQL

A project uses SQLite unless you choose otherwise. PostgreSQL suits bigger
projects and many people working at once: record data is stored as `JSONB` with
indexes. The driver is included with civex.

## New project

`civex init` starts a PostgreSQL container for the project when Docker is
available, and uses SQLite otherwise:

```bash
civex init            # Docker PostgreSQL if possible
civex init --sqlite   # always SQLite
```

The container is named `civex-<project>`, with its own port and volume, and its
URL is written to `_civex/config.toml`.

## Existing project: move it

`civex db move` copies everything (records, history, runs), checks the copy, and
only then switches over:

```bash
civex db move --to docker
civex db move --to postgres --host db.example.org --database civex --user ada
civex db move --to sqlite
civex db moves            # past moves
civex db revert <id>      # switch back
```

- The original database is never changed, so stopping halfway leaves the project
  as it was.
- Nothing can be saved to the project while it is moved; reading still works. In
  the app a save is refused at once and says why. Another civex on the same
  project (a command, a second server, a workflow run) waits, then is told
  its save was not made. Let running workflows finish first: a run that ends
  during a move can't save its results, and stays shown as running until you
  cancel it and run it again.
- If something is still saving when a move starts, the move waits up to 30
  seconds, then stops without changing anything.
- Row counts of every table and a sample of records are compared before
  switching, and the move stops if anything was saved to the original since the
  copy began.
- A move that fails or is cancelled leaves the project on its current database,
  and saving works again.
- History goes on in order: what you change after a move comes after what was
  there before.
- The destination must be empty.
- `revert` switches back. Anything added since stays in the new database.

**In the app:** **Settings → Database → Move to another database…**. Past moves
and **Switch back** are on its **Move history** tab.

Files aren't in the database, so a move doesn't touch them.

!!! note "Projects moved with an older civex"
    Changes made after such a move could be numbered before older ones, so
    History may list them too low. The next time the project opens, civex makes
    sure new changes are numbered after all the others. Changes already numbered
    keep their place: nothing in the database says for certain which of them came
    first.

!!! warning "One database per project"
    Schema and collection names are unique per database, and civex has no other
    separation between projects. Two projects pointed at one database will mix.
    `civex db setup-docker` gives each project its own container. If you run
    PostgreSQL yourself, give each project its own database.

## Your own server

```bash
civex db setup-postgres                               # finds a local server, asks the rest
civex db setup-postgres --url postgresql+psycopg2://civex:secret@db:5432/civex_myproject
```

This points the project at an **empty** database and builds it. It doesn't copy
data: for that, use `db move`. In the app: **Settings → Database → Advanced** →
connection URL → **Test and switch**.

`civex db setup-docker` likewise starts a new empty container, and refuses if the
current database has records.

## Status and upgrades

```bash
civex db status     # connection, migration state, Docker container
civex db migrate    # update the database structure now
```

New civex versions update the database structure the next time a project opens.
**Settings → Database** shows the connection and offers **Update it** when an
update is waiting.

## Time limits

On PostgreSQL, civex stops a request to its server whose query runs longer than
30 seconds (two minutes for sync) and answers "took too long, try again", so one
slow page can't hold the database. Imports, retention, releases, permanent
deletes, file clean-up and database upgrades are exempt. The server also checks
every 10 seconds that whoever asked is still there, and cancels the query if
not. Change them in `_civex/config.toml`, in seconds, `0` or `"off"` to turn
one off:

```toml
[db]
statement_timeout = 30          # CIVEX_DB_STATEMENT_TIMEOUT
idle_transaction_timeout = 0    # CIVEX_DB_IDLE_TRANSACTION_TIMEOUT (off by default)
client_check_interval = 10      # CIVEX_DB_CLIENT_CHECK_INTERVAL (PostgreSQL 14+)
```

The environment variables apply where the file doesn't say. SQLite projects
have none of these. A host that passes its own engine sets its own limits on
it; civex still lifts them for the long work above.

## Measuring a project from a host

A host that runs many projects against one PostgreSQL server (one schema each,
chosen by the engine's `search_path`) can meter them with
`civex.usage.project_usage(engine)` instead of reading civex's tables:

```python
from civex.usage import project_usage

u = project_usage(engine)
u.stored_bytes, u.stored_objects      # distinct files in the object store
u.records_estimate, u.records_exact   # planner estimate on PostgreSQL
```

It reads only, so a read replica's engine works. Records come from
`pg_class.reltuples` (no scan; as fresh as the last `ANALYZE`); a table never
analysed is counted up to 100,000 and then reported as "at least that many".
Each statement has a 5 second timeout, and a figure that could not be had in
time is `None`.
