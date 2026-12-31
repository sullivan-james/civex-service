# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository. It holds the rules and traps that the code doesn't make obvious; for where a feature lives, search the code.

## Setup

Dependencies and the venv are managed by [uv](https://docs.astral.sh/uv/): it reads `pyproject.toml`, resolves against the committed `uv.lock`, and provisions Python 3.12 itself (`.python-version`).

```bash
uv sync --extra server --extra workflows --extra dev  # standard dev setup (== `make install`)
uv sync --all-extras                                   # every optional extra (== `make install-all`)
uv lock                                                 # re-resolve after editing pyproject.toml deps
uv run civex --help                                     # run inside the synced env without activating it
```

`make check`/`make secrets` also need the [gitleaks](https://github.com/gitleaks/gitleaks#installing) binary on `PATH` (not a uv/npm dependency).

## Commands

`Makefile` targets: `install`, `lint`, `format`, `format-check`, `typecheck`, `test`, `test-postgres`, `secrets`, `check` (everything CI runs), `pre-commit`, `serve`, `dev`, `docs`, `docs-build`, `clean`.

```bash
uv run civex init                 # create a _civex/ project in the current directory
uv run civex serve --reload       # dev server (== `make serve`)
uv run pytest tests/              # all tests (== `make test`)
uv run pytest tests/test_smoke.py::test_init_creates_civex_dir  # single test
make check                        # ruff format --check, ruff check, mypy, pytest: what CI runs

# Frontend (cd frontend/ first)
npm run dev                       # Vite dev server, proxies /api to localhost:8000 (== `make dev`)
npm run build                     # tsc + Vite build to frontend/dist/; also the way to type-check
```

The server serves the built frontend from `frontend/dist/`. In development run `civex serve --reload` and `npm run dev` side by side. PostgreSQL tests (`tests/db`, `tests/sync/test_postgres_authority.py`) run when `CIVEX_TEST_POSTGRES_URL` is set.

## Architecture

```
src/civex/
  cli/           # Typer commands: parse args → call service → format output
  domain/        # Plain dataclasses (DTOs), exceptions and pure rules; no framework dependency
  services/      # Business logic
  repositories/
    protocols.py # The storage names services import (types of the local classes; the object store is a Protocol)
    local/       # SQLAlchemy implementations; s3/ for the bucket store
  db/            # models.py (SQLAlchemy 2.0 ORM), engine/session, migrations
  workflows/builtins/  # civex's own steps: `<name>/step.yaml` (the contract) + `<name>.py` (`step(call)`)
  workflows/     # definition.py (YAML models), executor.py (Kahn's topological sort)
  server/        # FastAPI app factory, routers/ (one per resource)
  testing/       # shipped test harness (Projects, sync peers, scenarios, FakeS3); no pytest import
  config.py      # find_project_root(), load_config()
  context.py     # AppContext + build_context()/build_local_context()
```

### Layer rules (strict)

- `cli` → `services` via `AppContext`. Never touches repos or DB models directly.
- `services` → `repositories/protocols` only. Never imports from `cli` or `db`.
- `repositories/local` → `db/models`. The only layer that imports SQLAlchemy models.
- `workflows/builtins` → `WorkflowContext` only. Never imports SQLAlchemy or sessions.
- `domain` has no imports from the rest of civex.

### AppContext and the public API

**The service layer is the public Python API.** `civex.open(path)` returns the same `AppContext` the CLI and server build; it is a context manager (commit on success, rollback on error). There is no separate client or facade, so nothing outside a service reaches into its private attributes: a caller that needs something gets a public service method. Notebooks get typed tables from `AppContext.frame`/`rows`, which only build a `RecordQuery` for `FileAccessService.typed_rows`/`frame`: the export's own table (`table_rows`), not a second one. Guide: `docs/guides/python.md`.

`build_context(project)` wires all repos and services for one `Project` (`civex/project.py`). CLI commands call `get_ctx()` (`cli/utils.py`), `ctx.commit()` after mutating, then `ctx.close()`; errors print and raise `typer.Exit(1)`. The server resolves the project per request with `deps.current_project(request)`.

- **Settings are saved only through `ctx.config_store`** (`ConfigStore`), never by calling `save_config` from a service, so a hosted project can keep them elsewhere. Exceptions: the database-admin paths and the CLI.
- **Background hosts take a context factory** (`context.ContextFactory`). A route that queues background work passes `context_factory(ctx.project)` so it runs on the project the request was about.
- A new action gets a service method first, then both a CLI command and an endpoint calling it; neither holds rules of its own.

### Features and permissions

- `domain/features.py` names what a server offers (`LOCAL_FEATURES` for a local project). Only three places read it: `server/app.api_routers(features)` (whole routers), `deps.requires(feature)` on a route in a shared router (501), and `GET /api/status/features` for the frontend (`useFeatures`, `NavItemDef.feature`). Features that touch the server's own machine (`server_path_export`, `plugin_install`, `remote_dial`) are in `LOCAL_FEATURES` and left out by a host. **`RELEASES` is the opposite: off by default and not in `LOCAL_FEATURES`; only a host turns it on** (it gates the whole releases router, so off is a 404, and the app's Releases views). Adding one: a name in `FEATURES`, the router/route gated, `feature:` on its UI items.
- **Read-only routes may be served by a replica.** A route that only reads and tolerates lag takes `deps.get_read_ctx`, which uses `Project.read_engine` (read-only transaction, PostgreSQL only) unless `needs_primary` is set; anything that writes, or must see its own write, uses the primary context. Never write through a read context (`uses_read_engine`).
- `domain/permissions.py`: actions (`read`, `write_records`, `change_structure`, `add_files`, `delete_files` (`manage_files` aliases both), `delete`, `notes`, `views`, `manage_members`, `manage_devices`, `release`) over the project or collections, `read` included: **a collection without `read` is absent from every query** (`db/read_scope.install`, one session-level rule, so a new query needs nothing; the sync authority runs `unscoped` and asks `Permissions` itself; the unit lock and id-keeping on import use it only for yes/no questions, see `read_scope`) and a direct request for it is a 404. A new router about the whole project (storage, retention) takes `reads_whole_project()`; a new admin route takes `allows(ACTION)`. `Project.push_accepted` is the host's after-commit callback for a device push. `build_context` gives the same `Permissions` to every service and to the sync authority as its policy. **A new write path calls `self._permissions.require(...)` first, before anything changes** (bulk paths check every collection first). `RELEASE` (make, correct, withdraw, yank) follows `CHANGE_STRUCTURE` for a host that says nothing about it (`permissions.FOLLOWS`, as notes and views follow writing); stating or `lacking` it separates them. A new UI control consults `usePermissions`, and stays visible but disabled with the reason as its title.

### Deep dives

Per-subsystem detail lives in `docs/design/` (moved verbatim from this file). Read the relevant file before changing that area.

- **Data model**: Record `data` is keyed by field UUID; `VALID_DTYPES` in `schema_service.py` is the authority on field types; Python/TypeScript mirrors must change together. [docs/design/data-model.md](docs/design/data-model.md)
- **Records**: `RecordService.update` replaces `data` whole; `_check_unique` and `_check_references` are the single enforcement points; moves and bulk edits go through their planners. [docs/design/data-model.md](docs/design/data-model.md)
- **Names, labels and templates**: `domain/templating.py` is the one string builder; names are machine slugs, labels are display text. [docs/design/data-model.md](docs/design/data-model.md)
- **Field restrictions**: Restrictions are declared once in `domain/field_descriptors.py` (`FIELD_TYPES`). [docs/design/data-model.md](docs/design/data-model.md)
- **Formula fields**: A formula is worked out when read, never stored. [docs/design/data-model.md](docs/design/data-model.md)
- **History (audit log)**: History must stay complete (`tests/services/test_audit_replay.py`); `audit_log.local_seq` is write order; revert is records-only and goes through `RecordService`. [docs/design/history.md](docs/design/history.md)
- **Object stores and drives**: Where a file is comes from the `stored_objects` inventory; the transfer engine's per-file order is the safety argument, do not reorder it; the app says "drive", code says "volume". [docs/design/files-and-stores.md](docs/design/files-and-stores.md)
- **Files by name and folder**: `FileAccessService` plans then exports; `domain/file_access.py` holds the one path rule; the files list is answered from the database, never a plan. [docs/design/files-and-stores.md](docs/design/files-and-stores.md)
- **Sync**: Star topology with one authority; one action (`op_id`) is applied whole; what travels is `WIRE_FIELDS`; releases and workflows are never synced; `civex.workflows.host` and `civex.db.migrate` are the public hosting surfaces. [docs/design/sync.md](docs/design/sync.md)
- **Summaries and charts**: A chart is one definition (`domain/charts.py`); summaries group exactly the records a `RecordQuery` lists. [docs/design/analysis-and-releases.md](docs/design/analysis-and-releases.md)
- **Releases (frozen, citable copies)**: Releases belong to a host and are never synced. [docs/design/analysis-and-releases.md](docs/design/analysis-and-releases.md)
- **Data checks**: `QualityService` asks the schema what needs a look. [docs/design/analysis-and-releases.md](docs/design/analysis-and-releases.md)
- **Notes on records**: Notes are their own kind in `domain/notes.py` + `NoteService`. [docs/design/analysis-and-releases.md](docs/design/analysis-and-releases.md)
- **Bundles**: `BundleService` exports/imports a zip of schemas, collections and records. [docs/design/analysis-and-releases.md](docs/design/analysis-and-releases.md)
- **Retention**: `RetentionService` runs only when started by a person or cron. [docs/design/analysis-and-releases.md](docs/design/analysis-and-releases.md)
- **Workflows and steps**: `executor.run()` commits nothing; a step is run one way, as a task document (`workflows/contract.py`) by a `StepRunner`; what it gets and gives are ports on disk (`workflows/ports.py`); `workflows/run.py::process_job` is the one execution path; only `civex/save` writes records, all Saves together when the run ends (`workflows/pending.py`). [docs/design/workflows-and-steps.md](docs/design/workflows-and-steps.md)

## Frontend

React + TypeScript (Vite), React Router, TanStack Query v5. `api/` typed fetch wrappers, `hooks/` query hooks, `pages/` one per route, `components/`. Component and content rules are in `frontend/UI-AUDIT.md`.

- One component per concept in `components/ui/` (`Button`, `DataTable`, `TabNav`, `Disclosure`, `InfoTip`, `CheckRow`, `ProgressBar`, `FileDropZone`, …). Don't write a raw `<button>`, `<table>` or `<details>` outside `ui/` (lint warns). Reuse and extend existing components (explorer, `DataTable`, `useBulkSelection`, `useRangeSelect`, `ColumnPicker`, `FilterControls`) rather than building parallel ones.
- Few words: explanations are tooltips, not paragraphs. Rows and cards are clickable as a whole; controls are at least 32 px.
- **Anything that is a place lives in the address**: tabs (`useTabParam`), the explorer's state, list search/filter/sort/page (`useListParams`). Cancel/done use `useBack(fallback)`.
- **React Router's functional `setSearchParams` is not queued**: two calls in one event and the second undoes the first. Change several params in one call (e.g. `Pagination`'s `onPageSize` changes size and page together).
- **Served under a host**: never write `'/api/...'`; build URLs with `utils/host.apiUrl`. Browser-stored keys go through `utils/host.projectKey`. A new extension slot (`utils/slots.ts`) is a promise to every host: prefer data and links.
- `DynamicField` is the single editable input for any field type. File uploads go only through `hooks/useFileUploads` (batched `PUT /files/batch`; never a request per file).
- The status bar is generic: each kind of background work is a source hook in `hooks/tasks/`, listed in `hooks/useBackgroundTasks`.
- `JobsTable` owns its own pagination; don't duplicate it in parent pages.
- **Shift-click ranges** in any checkbox list use `hooks/useRangeSelect`.
- Permissions and features: `usePermissions`/`useFeatures` assume everything until the server answers, so nothing flickers.
- **The explorer** (`components/explorer/RecordsExplorer`): the records are the page; charts are a panel beside them (`SplitPane`), never a peer in a mode switch. Files (`show=files`) and problems (`show=checks`) are views of the same query, reached from menus. **All kinds** (`schema=*`) lists every kind: only `@open_notes` filters and `META_SORTS` sorts are allowed there, field conditions are refused ("choose a kind of record first"), and there are no charts. A record's page is the collection's explorer in its `inside` form under the fields, not a second explorer and never a link to the same records elsewhere.
- Ask AI's read tools build a `RecordQuery` and call the explorer's services: there is no AI query language, and a refused query comes back as `tool_error` for the model to correct.

## Key files for common tasks

| Task | File |
|---|---|
| Add a CLI command | `src/civex/cli/<group>.py` + register in `src/civex/main.py` |
| Add business logic | `src/civex/services/<name>_service.py` |
| Add a DB table | `src/civex/db/models.py` + `repositories/local/` (its class named in `repositories/protocols.py`) + a migration |
| Add a built-in step | `src/civex/workflows/builtins/<name>/step.yaml` + `<name>.py` (listed in `builtins._steps`) + `docs/_prose/plugins/<slug>.md` |
| Add an API endpoint | `src/civex/server/routers/<resource>.py` |
| New domain types | `src/civex/domain/dtos.py` or `domain/exceptions.py` |
| Add a frontend API call | `frontend/src/api/<resource>.ts` + `frontend/src/hooks/use<Resource>.ts` |

**Migrations**: a committed migration's parent never changes (`tests/db/test_migration_parents.py` / `migration_parents.json`); join side-by-side migrations with a merge migration. A batch rebuild of `audit_log` drops the `local_seq` trigger. **Never edit a migration after it has run on any machine** (a database stamped past it then lacks the change, and Alembic can't tell): add a new revision. `civex doctor --repair` / the Health page (`services/health_service.py`) is the safety net for a database that lacks tables or columns, not a licence to edit.

## Documentation

The docs site is under `docs/` (MkDocs Material). Some pages are generated; editing them directly loses the change:

| Path | Source of truth |
|---|---|
| `docs/reference/cli/*` | Generated from `civex.main:app` by `docs/_gen/_cli.py` |
| `docs/reference/http-api.md` + `openapi.json` | Generated from `create_app().openapi()` |
| `docs/reference/plugins/*` | Generated from each `step.yaml` + `docs/_prose/plugins/*.md` |
| `docs/reference/standards.md` | Generated from `src/civex/domain/crosswalk/registry.yaml` by `docs/_gen/standards.py` (committed; a test checks it) |
| everything else under `docs/` | Hand-written |

- New CLI command: prose help only; no indented line art, never `\b` escapes.
- New HTTP endpoint: a docstring, and `Field(description=)` on new request/response models.
- New built-in step: `docs/_prose/plugins/<slug>.md` with the `<!-- civex:tables -->` marker, or CI fails.

`make docs` serves with live reload; `make docs-build` runs the strict build CI uses.

### Field indexes and query statistics

- **`db/field_values.field_value(entity, field_id, kind)` is the only way SQL reads a record field** (`kind` = `number` | `text` | `boolean`, from `domain/field_index.kind_of`): filters, sorts, `find_key_match` and indexes all use it, with the JSON path as a literal, because an expression index is used only when the query's expression is the indexed text. Sorts are `<value> ASC|DESC NULLS LAST` with `_tie_breakers` (`created_at, id`, in the last key's direction).
- **Managed field indexes** (`IndexService`, `ctx.index_svc`, the one decision point): a field is indexed when in a uniqueness key or chosen in `[db] indexed_fields` (config.toml, field ids; per computer, never synced). Made at runtime, not by migration (`ix_rf_<field id hex>`, `db/field_indexes.py`); `reconcile()` creates the missing, drops the stale, refreshes statistics. The server runs it on `services/index_jobs`, the CLI in the foreground. PostgreSQL builds CONCURRENTLY on an autocommit connection; SQLite builds give way to saves (`db/index_gate`). `civex db move` copies them.
- **PostgreSQL equality** is JSONB containment (`data @> {id: value}`, `ix_records_data_gin`) only when the value's JSON type is the field's (`_contains_same`); anything else stays a typed comparison. `tests/db/test_postgres_field_indexes.py` holds it.
- **Statistics** are decided in `db/statistics.py`: `ANALYZE records` after an index build and a bulk write (`after_bulk_write`), `PRAGMA optimize` on SQLite close and every 10 minutes in the server. `tests/services/test_field_indexes.py` checks plans with `EXPLAIN QUERY PLAN`.

### Metering a project (`civex.usage`)

`usage.project_usage(engine) -> Usage` is the public, read-only way for a host to measure a project (stored bytes/objects counted once per sha; `records_estimate` exact on SQLite, `reltuples` on PostgreSQL). Each measurement is its own read-only transaction under `statement_timeout`; a failure is `None`, never 0. The engine's `search_path` is honoured. Keep the signature and `Usage` fields stable (`tests/test_usage.py`).
