from __future__ import annotations

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from civex.domain import features as features_
from civex.domain.features import LOCAL_FEATURES
from civex.server.app_page import render_app_page
from civex.server.deps import requires
from civex.server.errors import RequestContextMiddleware, register_error_handlers
from civex.server.routers import (
    runs,
    me,
    logs,
    server_control,
    ai,
    analytics,
    audit,
    bucket,
    datasets,
    db,
    health,
    indexes,
    bundle,
    design,
    export_definitions,
    file_access,
    imports,
    file_imports,
    tracked_drives,
    files,
    jobs,
    legal,
    live,
    steps,
    record_files,
    notes,
    records,
    releases,
    remote,
    retention,
    schemas,
    settings,
    status,
    store,
    sync_peer,
    terminal,
    transfers,
    updates,
    views,
    workflows,
    dashboard,
)
from civex.server.security import LocalGuardMiddleware


def _find_dist() -> Path:
    # 1. Package-installed static copy (populated by `civex install` / pip data)
    p = Path(__file__).parent / "static"
    if (p / "index.html").exists():
        return p
    # 2. PyInstaller one-file bundle — sys._MEIPASS is the temp extraction root
    if getattr(sys, "frozen", False):
        p = Path(getattr(sys, "_MEIPASS")) / "frontend_dist"  # noqa: SLF001
        if (p / "index.html").exists():
            return p
    # 3. Development source tree
    return Path(__file__).resolve().parents[3] / "frontend" / "dist"


_DIST = _find_dist()


def _init_observability() -> None:
    """Configure logging + telemetry from env vars and (best-effort) project config.

    Runs at app creation so it takes effect inside uvicorn's --reload worker too.
    Falls back to sane defaults when no civex project is present (e.g. under tests).
    """
    import os

    from civex.observability import (
        TELEMETRY_ENV,
        configure_logging,
        get_logger,
        init_telemetry,
    )

    level = os.environ.get("CIVEX_LOG_LEVEL", "INFO")
    json_env = os.environ.get("CIVEX_LOG_JSON")
    json_console = None if json_env is None else json_env == "1"
    log_file = None
    # Only ever the person's own choice, never the project's (`TelemetryConfig`).
    dsn = os.environ.get(TELEMETRY_ENV)
    environment = "local"
    ignored = False

    try:
        from civex.config import load_config

        cfg = load_config()
        level = os.environ.get("CIVEX_LOG_LEVEL", cfg.logging.level)
        if json_env is None:
            json_console = cfg.logging.json_console
        if cfg.logging.to_file:
            log_file = cfg.civex_dir / "logs" / "civex.log"
        environment = cfg.telemetry.environment
        ignored = cfg.telemetry.ignored_dsn
    except Exception:
        pass  # No project / unreadable config — console logging with defaults.

    configure_logging(level=level, json_console=json_console, log_file=log_file)
    if ignored:
        get_logger(__name__).warning(
            "telemetry_dsn_in_project_ignored",
            hint=f"a project can't turn on crash reports: set {TELEMETRY_ENV} instead",
        )
    init_telemetry(dsn, environment=environment)


_OPENAPI_TAGS = [
    {
        "name": "sync",
        "description": (
            "What an authority offers to the devices that follow it: handshake, "
            "push, feed, snapshot and files. For other civex installs, not people; "
            "only reachable remotely on an instance set to serve."
        ),
    },
    {
        "name": "schemas",
        "description": (
            "Define the shape of your data: schemas are named collections of "
            "typed fields (integer, float, string, boolean, date, datetime, "
            "file, file_list, reference), with restrictions (min/max, choices, "
            "accepted file types, ...) and optional inheritance from a parent "
            "schema. Create a schema before creating any records."
        ),
    },
    {
        "name": "collections",
        "description": (
            "Datasets are named containers of records that all conform to the "
            "same schema. Use this to create, rename, or delete the datasets "
            "you organize records into."
        ),
    },
    {
        "name": "records",
        "description": (
            "Create, read, update, delete, and bulk-import the individual rows "
            "of data that live inside a dataset. Record data is validated "
            "against its schema's field types and restrictions on every write."
        ),
    },
    {
        "name": "notes",
        "description": (
            "Notes on records, in threads: leave one, reply, resolve a "
            "thread. In history and sync; find what is open with the "
            "records' `@open_notes` filter."
        ),
    },
    {
        "name": "releases",
        "description": (
            "Frozen, citable copies of the data: a named version with a content "
            "hash, a citation, and a bundle that can be read back into a project."
        ),
    },
    {
        "name": "files",
        "description": (
            "Upload binary attachments (referenced from `file` / `file_list` "
            "record fields) and download them back out by content hash."
        ),
    },
    {
        "name": "workflows",
        "description": (
            "Author and manage YAML workflow definitions: chains of "
            "steps, triggered automatically on record create/update or run "
            "manually, that read and write record fields."
        ),
    },
    {
        "name": "jobs",
        "description": (
            "Inspect the queue of workflow runs — one job per trigger firing or "
            "manual run — including their status, inputs, and outputs."
        ),
    },
    {
        "name": "audit",
        "description": (
            "Read the change history recorded for records, schemas, fields, "
            "and datasets — every create/update/delete with a full before/"
            "after data snapshot and timestamp."
        ),
    },
    {
        "name": "retention",
        "description": (
            "Clean up by age: deleted items, change history and finished "
            "workflow runs older than the retention settings or a given date."
        ),
    },
    {
        "name": "steps",
        "description": "The built-in steps a workflow can use, with their declared inputs, outputs and settings.",
    },
    {
        "name": "ai",
        "description": (
            "AI-assisted helpers layered on top of the data model — schema "
            "suggestions, record extraction, and similar model-backed "
            "endpoints — plus the AI provider configuration they run against."
        ),
    },
    {
        "name": "remote",
        "description": (
            "Push and pull a project's schemas, datasets, and records to/from "
            "a remote civex server, and check the current sync status."
        ),
    },
    {
        "name": "store",
        "description": (
            "Manage the object volumes that back file storage — add, update, "
            "or remove a volume, and inspect per-volume usage stats."
        ),
    },
    {
        "name": "health",
        "description": (
            "What `civex doctor` checks (the install, the database's shape, "
            "references, records under a deleted one, files left on drives) "
            "and its repair. Reachable when the database lacks something."
        ),
    },
    {
        "name": "db",
        "description": (
            "Inspect and configure the underlying database connection: "
            "connection status, pending migrations, the configured URL, and "
            "(when using the bundled Docker Postgres) container lifecycle. "
            "Deliberately reachable even when the database itself is down."
        ),
    },
    {
        "name": "bundle",
        "description": (
            "A project's data as one file another civex can read: schemas, "
            "collections, records (ids kept), the files they cite (optional) "
            "and the project's workflows. Export one, say what "
            "one holds, or read one into this project."
        ),
    },
    {
        "name": "design",
        "description": (
            "A project's design (schemas, fields, collections) as a document; "
            "what would change to bring it to another version of a design, each "
            "change safe or harmful with the records it could affect; and making "
            "the changes chosen."
        ),
    },
    {
        "name": "legal",
        "description": (
            "Read-only endpoints for the software's own license text and "
            "acceptable-use policy, independent of any particular project."
        ),
    },
    {
        "name": "status",
        "description": (
            "Live health checks, such as a round-trip database query, for "
            "monitoring whether a running server is actually functional."
        ),
    },
    {
        "name": "terminal",
        "description": (
            "A WebSocket-backed interactive shell in the project directory, "
            "used by the web UI's embedded terminal panel."
        ),
    },
    {
        "name": "logs",
        "description": (
            "Every log civex keeps on this computer (this project's server, the "
            "desktop app, its launcher, updates): their latest lines, "
            "downloading one, and opening its folder."
        ),
    },
    {
        "name": "update",
        "description": (
            "Updating civex itself from the app: whether a newer version is on "
            "PyPI, and updating and starting again. The update runs after civex "
            "has exited, so a running copy is never replaced."
        ),
    },
    {
        "name": "settings",
        "description": (
            "Per-project UI preferences, such as whether the Advanced "
            "navigation section (terminal, YAML editing) "
            "is shown by default."
        ),
    },
    {
        "name": "analytics",
        "description": (
            "Aggregate, filterable, time-bucketed reads over records, "
            "workflow jobs, audit events, and AI usage — the read path "
            "dashboard widgets call. Every endpoint shares one query-param "
            "filter contract (date range, dataset, schema, workflow_id, "
            "plugin_id, status, trigger); each documents which of those it "
            "actually applies."
        ),
    },
]

_DESCRIPTION = """\
civex is a local-first research data management system: schemas, records, \
files, and workflow automation in one place, running on your own machine \
against your own database.

Every endpoint below is served under the `/api` prefix (e.g. `GET /api/schemas`); \
paths in this reference omit that prefix for brevity.

## Errors

Errors share one envelope shape across the API. Domain errors (not found, \
already exists, validation, misconfiguration) return a 4xx/5xx status with a \
JSON body of `{"detail": "<message>"}`. Request body/query validation \
failures return 422 with `{"detail": "Request validation failed", "errors": \
[...]}`, one entry per invalid field. Anything unexpected returns a generic \
500 with `{"detail": "Internal server error", "request_id": "<id>"}` — the \
same id echoed on the `x-request-id` response header, for correlating with \
server logs.

See the [getting started guide](https://civexdata.github.io/civex-docs/getting-started/install.html) \
for installing the CLI and standing up your first project.
"""


def _migrate_on_startup() -> None:
    """Bring the project database to the current schema before serving.

    Best-effort: with no project, or a database that is down, the server must
    still start (the `db` router is deliberately reachable in that state), so
    failures are logged and left for the per-request path to report.
    """
    import structlog

    try:
        from civex.config import DBLimits, PartitionLayout, load_config
        from civex.context import _get_engine
        from civex.db.migrate import ensure_schema_current

        db = load_config().db
        ensure_schema_current(
            _get_engine(db.url, DBLimits.for_config(db).client_check_interval),
            PartitionLayout.for_config(db),
        )
    except Exception as exc:
        from civex.domain.exceptions import DatabaseTooNewError

        log = structlog.get_logger("civex.server")
        if isinstance(exc, DatabaseTooNewError):
            log.error(
                "database_too_new",
                error=str(exc),
                database=exc.database,
                revisions=exc.revisions,
                civex_version=exc.civex_version,
            )
        else:
            log.warning("startup_migration_skipped", error=str(exc))


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    _migrate_on_startup()
    _leave_a_reason()
    from civex.services.transfer_jobs import jobs

    from civex.services.history_jobs import history_jobs, thinning_jobs
    from civex.services.index_jobs import index_jobs
    from civex.services.sync_jobs import sync_jobs

    jobs.ensure_running()  # picks up anything a restart left waiting
    sync_jobs.ensure_worker()  # idles unless the project follows an authority
    history_jobs.ensure_running()  # converts history from before deltas, if any
    thinning_jobs.ensure_running()  # drops old changes' values, daily
    index_jobs.ensure_running()  # field indexes in step, planner statistics fresh
    try:
        yield
    finally:
        jobs.shutdown()
        sync_jobs.shutdown()
        history_jobs.shutdown()
        thinning_jobs.shutdown()
        index_jobs.shutdown()
        from civex import crash

        crash.stop_clean()


def _leave_a_reason() -> None:
    """Crash log, uncaught-exception logging, "stopping: signal N" and the
    clean-stop marker (`civex.crash`). Best effort: never stops the server."""
    try:
        from civex import crash
        from civex.config import load_config

        crash.install(load_config().civex_dir)
    except Exception as exc:  # noqa: BLE001 - no project (tests) or unreadable
        import structlog

        structlog.get_logger("civex.server").warning(
            "crash_reasons_skipped", error=str(exc)
        )


def _base_app(**kwargs) -> FastAPI:
    _init_observability()
    from civex import __version__

    app = FastAPI(
        title="civex",
        version=__version__,
        contact={
            "name": "James Sullivan",
            "email": "sullivanj041@gmail.com",
        },
        license_info={
            "name": "PolyForm Shield 1.0.0",
            "url": "https://polyformproject.org/licenses/shield/1.0.0",
        },
        **kwargs,
    )

    @app.get("/health", include_in_schema=False)
    def health():
        return {"status": "ok"}

    return app


def create_sync_app() -> FastAPI:
    """Only what devices call (`civex serve --sync-only`): put on a network,
    there is nothing else to reach, however a proxy in front treats the Host
    header. No background work: run the app on this machine for that."""
    app = _base_app(openapi_url=None)
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(sync_peer.router, prefix="/api")
    app.include_router(server_control.router, prefix="/api")
    return app


def api_routers(
    features: frozenset[str] = LOCAL_FEATURES,
) -> list[tuple[APIRouter, str | None]]:
    """Every API router a host with `features` includes, with the feature each
    is wholly part of (None: part of every civex). The one list, so
    `create_app`, `create_sync_app` and a host serving many projects can't
    disagree about what the API is."""
    routers: list[tuple[APIRouter, str | tuple[str, ...] | None]] = [
        (ai.router, features_.AI),
        (server_control.router, features_.DESKTOP),
        (logs.router, features_.LOGS),
        (schemas.router, None),
        (datasets.router, None),
        (bundle.router, None),
        (design.router, None),
        (
            steps.router,
            (
                features_.WORKFLOW_LIBRARY,
                features_.WORKFLOW_RUNS,
                features_.LOCAL_WORKFLOWS,
            ),
        ),
        (notes.router, None),
        (releases.router, features_.RELEASES),
        (records.router, None),
        (record_files.router, None),
        (export_definitions.router, None),
        (imports.router, None),
        (file_imports.router, features_.SERVER_PATH_IMPORT),
        (tracked_drives.router, features_.SERVER_PATH_IMPORT),
        (file_access.router, None),
        (files.router, None),
        # Edited in `_civex/` on a machine, or in the library on a host; the
        # routes that run things on this machine ask for LOCAL_WORKFLOWS alone.
        (workflows.router, (features_.LOCAL_WORKFLOWS, features_.WORKFLOW_LIBRARY)),
        # Reading runs is part of any host that makes them; changing them is not.
        (jobs.read_router, (features_.LOCAL_WORKFLOWS, features_.WORKFLOW_RUNS)),
        (jobs.router, features_.LOCAL_WORKFLOWS),
        (jobs.automation_router, features_.LOCAL_WORKFLOWS),
        (runs.router, features_.WORKFLOW_RUNS),
        (audit.router, None),
        (retention.router, None),
        (store.router, features_.VOLUMES),
        (bucket.router, features_.STORE_ADMIN),
        (sync_peer.router, None),
        (remote.following, None),
        (remote.devices, None),
        (transfers.router, features_.VOLUMES),
        (db.router, features_.DB_ADMIN),
        (health.router, None),
        (indexes.router, features_.DB_ADMIN),
        (legal.router, None),
        (status.router, None),
        (live.router, None),
        (me.router, None),
        (terminal.router, features_.TERMINAL),
        (settings.router, None),
        (updates.router, features_.UPDATES),
        (analytics.router, None),
        (views.router, None),
        (views.all_views_router, None),
        (dashboard.router, None),
    ]
    out: list[tuple[APIRouter, str | None]] = []
    for router, wanted in routers:
        if wanted is None or isinstance(wanted, str):
            if wanted is None or wanted in features:
                out.append((router, wanted))
        else:  # any one of them: the route then asks for the one that is on
            on = next((w for w in wanted if w in features), None)
            if on is not None:
                out.append((router, on))
    return out


def create_app(features: frozenset[str] = LOCAL_FEATURES) -> FastAPI:
    """The app for a project on this machine, or, with a narrower `features`,
    for a host that does less (a hosted project has no drives or terminal)."""
    app = _base_app(
        description=_DESCRIPTION, openapi_tags=_OPENAPI_TAGS, lifespan=_lifespan
    )

    # Local-only guard: blocks DNS-rebinding and cross-origin (CSRF) attacks
    # against the loopback server. No-op when CIVEX_ALLOW_REMOTE=1.
    app.add_middleware(LocalGuardMiddleware)
    # Added last → outermost: every request gets a correlation id before any
    # other layer runs, and it stays bound through the exception handlers.
    app.add_middleware(RequestContextMiddleware)

    register_error_handlers(app)

    for router, feature in api_routers(features):
        app.include_router(
            router,
            prefix="/api",
            dependencies=[requires(feature)] if feature else [],
        )

    if features_.SERVER_PATH_IMPORT in features:
        from civex.server.previews import PATH, previews_app

        app.mount(PATH + "/{preview_id}", previews_app(_DIST))

    if (_DIST / "index.html").exists():
        app.mount(
            "/assets", StaticFiles(directory=str(_DIST / "assets")), name="assets"
        )

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa_fallback(full_path: str):
            # Pages of the app are the app; an address under /api that no
            # router has is a request this server doesn't know (often a page
            # newer than the running server), which must say so as data,
            # never answer with the app's HTML.
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(
                    404,
                    detail=f"This server has no /{full_path}. If civex was just "
                    "updated, restart it.",
                )
            # Never reused without asking: a browser that kept it would load
            # an older app after an update (its assets have hashed names, so
            # those may be cached).
            return HTMLResponse(
                render_app_page(_DIST),
                headers={
                    "Cache-Control": "no-cache",
                    # No other site may show the app inside its own page.
                    "Content-Security-Policy": "frame-ancestors 'self'",
                },
            )
    else:

        @app.get("/", include_in_schema=False)
        def root():
            return {
                "message": (
                    "civex API is running — no built frontend found. "
                    "For production: `cd frontend && npm run build`. "
                    "For development: `cd frontend && npm run dev` then browse to http://localhost:5173"
                )
            }

    return app


app = create_app()
