"""A project: what a context is built from, and how one is first made.

`Project` is a project as whoever hosts it sees it. `civex serve` and the CLI
host the one project in the current directory (`Project.local`); a service
hosting many projects builds one per request, with its own settings store,
engine and signed-in actor. Everything downstream (`build_context`, the
services) takes a `Project` and never asks where it came from.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from civex.config import Config, ConfigStore, FileConfigStore
from civex.domain.accounts import Account
from civex.domain.features import LOCAL_FEATURES
from civex.domain.permissions import EVERYTHING, READ, Permissions
from civex.domain.sync import PushAccepted

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine


@dataclass
class Project:
    """What a context is built from.

    `actor` is who changes made through this context are recorded as (the
    project's chosen name or the OS user locally; the signed-in person on a
    hosted service). `device_id` is this machine's device, when the project
    follows an authority; None lets the context work it out. `engine` lets a
    host share one connection pool across projects (None: one per database
    URL), and `migrated` says the host already brought the database up to
    date, so the context needn't check on every request.

    `read_engine` is an optional second engine, a read replica's: a context
    built `read_only=True` (see `build_context`) serves its reads from it, and
    every other context, and every write, uses `engine`. `needs_primary` makes
    even those reads use `engine`: a host sets it for a request that follows
    its own writes (read-your-writes), since a replica may lag the primary.
    Nothing changes while `read_engine` is None, and on SQLite it is ignored."""

    config: Config
    config_store: ConfigStore
    actor: str | None = None
    device_id: uuid.UUID | None = None
    engine: Engine | None = None
    migrated: bool = False
    read_engine: Engine | None = None
    needs_primary: bool = False
    # What the host offers for this project (`domain.features`): a project in
    # a folder on this machine gets everything a machine can do.
    features: frozenset[str] = LOCAL_FEATURES
    # What whoever this request is for may do (`domain.permissions`): the
    # services ask it at their boundaries, and the sync authority asks it about
    # each pushed change. The local user may do anything.
    permissions: Permissions = EVERYTHING
    # Who that is, as the host knows them; None: whoever sits at this machine.
    account: Account | None = None
    # Called once, after a device's push has been committed and only when it
    # took at least one change (`domain.sync.PushAccepted`), so a host can
    # attribute and count pushes (who sent them, how much) without reading its
    # own responses. A failure in it is logged and never fails the push.
    push_accepted: Callable[[PushAccepted], None] | None = None
    # Runs the steps of a workflow that are programs (`workflows.step_contract.
    # StepRunner`): a host that runs them elsewhere or under limits supplies
    # one; None runs them on this machine (`workflows.step_runner`).
    step_runner: Any = None
    # Starts and lists workflow runs for a host that makes them itself
    # (`workflows.hosted_runs.HostedRuns`), used only where the host also offers
    # `features.HOSTED_RUNS`; None: runs happen on this machine.
    hosted_runs: Any = None
    # Where what the last Try of a workflow gave is kept for "run this step" and the
    # terminal (`workflows.trial_cache`), for a host whose requests are answered by
    # more than one process: a private folder they all reach. Its bounds and eviction
    # are the cache's own. None: in this process's memory.
    trial_cache_dir: Any = None
    # Names this project's step caches (`workflows.step_runner.cache_key`), so
    # a host sharing one cache store between projects keeps them apart: its
    # project id. None: the project's folder.
    cache_scope: str | None = None
    # A host that runs steps in containers of its own sets this: a workflow
    # whose `run:` step names no `image` is then refused when saved or tried
    # (`WorkflowService.check`), since the host has no environment to run the
    # commands in. False: they run on this machine.
    require_step_image: bool = False
    # With `require_step_image`: a function that turns an image a person typed
    # (`python:3.12-slim`) into the pinned reference the host runs
    # (`python:3.12-slim@sha256:…`), or raises LookupError when it can't be found.
    # A workflow is saved pinned, so a run never refuses it for its image.
    image_resolver: Any = None
    # A host that keeps what each step of a run took in and gave itself
    # (`workflows.hosted_runs.KeepsStepFlow`, from `workflows.host.step_flow`)
    # sets this where it runs workflows: civex then keeps no step inputs or
    # outputs in its runs, only how many (`workflows.step_counts`), and hands
    # them to the host on the runs `run_pending` returns. A `hosted_runs` that
    # is a `KeepsStepFlow` says the same. False: kept with the run.
    keeps_step_flow: bool = False
    # Carries what changes in the project to the pages showing it
    # (`domain.live.LiveChannel`): a host serving it from several processes
    # supplies one that reaches them all. None: this process tells its own
    # pages (`domain.live.local_channel`).
    live: Any = None
    # How many bytes of files the host will still take for this project (a
    # plan's storage left); None, or a function answering None, is no limit.
    # The web app asks before sending (`GET /files/room`) so a file that will
    # not fit is refused up front, not after it has all gone up.
    upload_room: Callable[[], int | None] | None = None
    # A folder on real disk for the scratch files of work too large for
    # memory (a release's records and file plan, a deposit's zips): a host
    # whose temporary folder is held in memory (a tmpfs `/tmp`) points it
    # elsewhere. None: the system's temporary folder.
    scratch_dir: Path | None = None
    # How many bytes of release views (`release_package`) are kept cached in
    # the scratch folder, every release together. None: civex's default.
    views_budget: int | None = None

    @classmethod
    def local(cls, config: Config) -> Project:
        """The project at `config.project_root`, kept in its config.toml, with
        changes recorded as its chosen name or the OS user."""
        from civex.identity import local_actor

        return cls(
            config=config,
            config_store=FileConfigStore(config.project_root),
            actor=local_actor(config.identity.name),
            features=local_features(config),
            # A copy marked read-only (`[project] read_only`) may be read, not
            # changed: the same rule a host's reader is held to.
            permissions=Permissions.of(READ)
            if config.project.read_only
            else EVERYTHING,
        )


def live_channel(project: Project) -> Any:
    """Where `project`'s changes are told (`Project.live`, else this process's
    channel for its database)."""
    if project.live is not None:
        return project.live
    from civex.domain.live import local_channel

    return local_channel(project.config.db.url)


def local_features(config: Config) -> frozenset[str]:
    """What a machine does for the project at `config`: everything, except
    that a project keeping its files in a bucket (`[store.s3]`) has no drives
    to manage, and offers files straight to and from the bucket instead."""
    from civex.domain import features

    s3 = config.store_config.s3
    if s3 is None:
        return LOCAL_FEATURES
    offered = set(LOCAL_FEATURES) - {features.VOLUMES}
    if s3.direct:
        offered.add(features.DIRECT_FILES)
    return frozenset(offered)


_README = """\
This directory is managed by civex (https://civexdata.github.io/civex-docs/).
Do not edit its contents manually — use the civex CLI or UI instead.

  config.toml   project configuration
  civex.db      SQLite database (records, schemas, workflows)
  objects/      content-addressed file storage
  workflows/    YAML workflow definitions
"""

# Keeps secrets (API keys in config.toml) and local state out of any surrounding
# git repository. workflows/ is intentionally NOT ignored — it
# holds shareable definitions.
_GITIGNORE = """\
# civex local state — do not commit
config.toml
civex.db
civex.db-journal
civex.db-wal
civex.db-indexing*
objects/
logs/
.cache/
"""


def scaffold_project(
    path: Path, db_url: str | None = None, docker_managed: bool = False
) -> str:
    """
    Create a _civex/ directory tree inside *path* and initialise the database.

    If *db_url* is not supplied, a SQLite database at _civex/civex.db is used.
    *docker_managed* records whether *db_url* points at a container civex
    itself provisioned (see civex.services.db_service) — used later to decide
    whether to run container-recovery checks before a command connects.
    Returns the db_url that was written to config.toml.

    Raises FileExistsError if _civex/ already exists — callers decide how to
    surface that (CLI prints a warning; the desktop launcher silently skips).
    """
    civex_dir = path / "_civex"
    if civex_dir.exists():
        raise FileExistsError(f"Already initialised: {civex_dir}")

    path.mkdir(parents=True, exist_ok=True)
    civex_dir.mkdir()
    for sub in ("objects", "workflows"):
        (civex_dir / sub).mkdir()

    (civex_dir / "README").write_text(_README)
    (civex_dir / ".gitignore").write_text(_GITIGNORE)

    if db_url is None:
        db_path = civex_dir / "civex.db"
        db_url = f"sqlite:///{db_path.as_posix()}"

    config_toml = f'[db]\nurl = "{db_url}"\n'
    if docker_managed:
        config_toml += "docker_managed = true\n"
    (civex_dir / "config.toml").write_text(config_toml)

    from sqlalchemy import create_engine
    from civex.db.migrate import ensure_schema_current

    engine = create_engine(db_url)
    ensure_schema_current(engine)
    engine.dispose()

    return db_url
