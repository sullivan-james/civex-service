"""
Project config — finds the nearest _civex/ directory (like git walks up from cwd)
and loads config.toml from it.

Minimal config.toml (local only):
    [db]
    url = "sqlite:///..."

A `[remote]` table written by civex before 1.2 is ignored (and dropped on the
next save): the old push/pull sync was removed.
"""

from __future__ import annotations

import os
import threading
import time
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Mapping, Protocol

from civex.domain.exceptions import ConfigError, NotFoundError, ValidationError
from civex.domain.file_types import normalise_rule


@dataclass
class AIConfig:
    api_key: str
    model: str = "claude-sonnet-4-6"
    provider: str = "anthropic"  # "anthropic" | "openai-compat"
    base_url: str | None = None  # required when provider == "openai-compat"
    from_env: bool = (
        False  # True when key came from ANTHROPIC_API_KEY; not written to config.toml
    )


@dataclass
class LoggingConfig:
    level: str = "INFO"
    json_console: bool | None = None  # None = auto (pretty on a TTY, JSON otherwise)
    to_file: bool = True  # write rotating JSON logs to _civex/logs/


@dataclass
class TelemetryConfig:
    dsn: str | None = None  # opt-in Sentry DSN; None = disabled (default)
    environment: str = "local"


@dataclass
class WorkflowsConfig:
    # Wall-clock budget for one `run:` step, overridable per step with `timeout`.
    step_timeout: float = 60.0
    # Files in a workflow's folder that are not editable text (a JAR, a model), in
    # megabytes: the largest one, and all of a workflow's together.
    max_file_mb: int = 100
    max_files_mb: int = 500


def _interval(value: object) -> int:
    """Seconds between automatic syncs; 0 means never (only when asked)."""
    seconds = int(value)  # type: ignore[call-overload]
    return 0 if seconds <= 0 else max(5, seconds)


def _hours(value: object) -> int:
    """Hours a pushed file may take to arrive; 0 means no allowance."""
    try:
        return max(0, int(value))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 24


def _stores_files(value: object) -> str:
    """The kinds of file an authority stores; a rule that can't be read
    stores everything (as before it was set), never nothing."""
    try:
        return normalise_rule(str(value)) if value else ""
    except ValidationError:
        return ""


@dataclass
class IdentityConfig:
    """Who changes made in this project are recorded as. None: the operating-system user. It is only a label
    (history says who, unverified); a synced change is attributed by the
    authority from the device's token."""

    name: str | None = None


@dataclass
class ProjectConfig:
    """What this copy of the project may be used for. `read_only`: nothing in
    it can be changed (a release read into a new project with `civex clone
    --release` starts so; it is a copy to read and cite, not to edit). Take it
    off by deleting the line from config.toml."""

    read_only: bool = False


@dataclass
class ImportConfig:
    """How large a spreadsheet the import wizard will read (`[import]`). A file
    over any limit is refused with the limit named, before it is parsed."""

    # Largest file, in megabytes.
    max_file_mb: int = 50
    # Largest an Excel file may be once unpacked (it is a zip), in megabytes,
    # and the most it may expand by, so a small file can't unpack into memory.
    max_unpacked_mb: int = 200
    # Largest an old-format .xls file may be (it can't be streamed).
    max_xls_mb: int = 10
    max_ratio: int = 100
    # Most rows (under the headings) and columns.
    max_rows: int = 1_000_000
    max_columns: int = 1000


@dataclass
class SyncConfig:
    """Keeping this project in step with other copies of it (CIVEX-305): one
    instance is the *authority* and every other device follows it."""

    # The authority this project syncs to, e.g. "https://civex.example.org".
    # None: not synced. The token is not here (config.toml is shared and
    # backed up); it lives in the user's own state, see `civex.user_state`.
    remote: str | None = None
    # This instance is an authority: it accepts changes from devices that hold
    # a token, and no one else may reach anything but `/api/sync/v1`.
    serve: bool = False
    # Stops the background sync (a manual sync still works). Kept here so every
    # process sees it, like `[automation] paused`.
    paused: bool = False
    # How often the background sync looks for changes, in seconds. 0 = never:
    # it syncs only when asked (Sync now, `civex sync`).
    interval_seconds: int = 60
    # How long a file cited by a pushed (or pulled) record counts as `arriving`
    # (its device is still uploading) before it is reported missing, in hours.
    # 0: never arriving, a file not here is missing at once.
    arriving_hours: int = 24
    # Which files a device keeps a copy of (`DOWNLOAD_MODES`): "all" fetches
    # every file the project's records cite in the background, a few at a time;
    # "opened" fetches one only when it is opened or exported (for a computer
    # short of space). Either way a file is fetched on demand. A project
    # whose settings don't name it keeps "all"; a new copy made by joining an
    # authority is set to "opened" (see `SyncService.connect`).
    download_files: str = "all"
    # Per collection (by id), overriding `download_files` for its files: "keep"
    # (a copy stays on this computer, fetched in the background) or "opened"
    # (fetched when opened or exported; its copies can be removed to free
    # space). Keyed by id like placement, so a rename changes nothing.
    collection_files: dict[str, str] = field(default_factory=dict)
    # Serving: what devices may publish to this authority's library of shared
    # workflows (`LIBRARY_MODES`, `domain/library.py`). "off": none;
    # "workflows": workflow files only; "all": the files of a workflow's own
    # folder too, which are code that a person who installs them runs. Only devices allowed to publish may (`civex sync
    # device allow-publish`); downloading needs only being a device.
    library: str = "workflows"
    # Serving: "Files this repo stores", the kinds of file this authority
    # keeps (`civex.domain.file_types`): extensions and media types as a file
    # field's "File types accepted" writes them (".raw,image/*"); empty keeps
    # every file. Devices learn it when they sync and keep the bytes of other
    # kinds to themselves (their records still sync). It applies to uploads
    # from then on: nothing already stored is removed.
    stores_files: str = ""
    # Following: how fast files may go up in the background, so the rest of
    # the connection (pages, live updates, record pushes) is not queued behind
    # them: "auto" (about 85% of what the link carries, measured as it goes),
    # "off", or a number of megabytes per second (`upload_pacer`).
    upload_limit: str = "auto"


def _upload_limit(value: object) -> str:
    """The upload limit setting as stored: "auto", "off" or megabytes per second."""
    from civex.services.upload_pacer import parse_limit

    mode, fixed = parse_limit(None if value is None else str(value))
    if mode == "fixed" and fixed is not None:
        return f"{fixed / (1024 * 1024):g}"
    return mode


DOWNLOAD_MODES = ("all", "opened")
LIBRARY_MODES = ("off", "workflows", "all")
COLLECTION_FILE_MODES = ("keep", "opened")


@dataclass
class AutomationConfig:
    # The kill switch for workflows. While true nothing new starts: triggers
    # enqueue nothing, queued runs aren't picked up, and manual runs are
    # refused. Set by `civex automation stop` / the Stop button (which also
    # cancels what is waiting or running) and cleared by Resume. Kept here, in
    # config.toml, so it survives a restart and every process (the server, a
    # terminal) sees the same answer.
    paused: bool = False


# How long the values of record changes are kept by default (a year).
DEFAULT_VALUES_DAYS = 365


@dataclass
class RetentionConfig:
    """How long things are kept, for the clean-up pass (`RetentionService`) to
    work through. Nothing here runs by itself: a person or a schedule starts the
    clean-up, and every default keeps everything, as before, except the values
    of old record changes (`values_days`), dropped daily after a year."""

    # Soft-deleted schemas/collections/records can be restored for this many
    # days. Only when `auto_purge_deleted` is on does a clean-up permanently
    # delete them after that; otherwise purging stays an explicit action.
    purge_after_days: int = 30
    auto_purge_deleted: bool = False
    # Keep change history (the audit log) this many days; None = forever.
    audit_days: int | None = None
    # Keep the values of record changes this many days; after that an entry
    # keeps only who, what and when ("thinned"). None = forever. On by
    # default: it is what bounds a long-lived project's history.
    values_days: int | None = DEFAULT_VALUES_DAYS
    # Keep finished workflow runs, with their step logs, this many days;
    # None = forever.
    run_days: int | None = None


@dataclass
class UIConfig:
    # Surfaces the Terminal/YAML-workflow-editor nav group by
    # default. Off for new projects — those are power-user escape hatches,
    # not the researcher-facing front door.
    show_advanced: bool = False


@dataclass
class MapConfig:
    # An XYZ tile URL for the location editor's street-level map, e.g.
    # "https://tile.example.org/{z}/{x}/{y}.png". Unset (the default) keeps
    # the editor on its bundled coastlines, which need no account and work
    # offline. Whoever sets this is responsible for the tile provider's
    # terms of use (the public OpenStreetMap servers, for one, rule out
    # heavy use).
    tile_url: str | None = None
    attribution: str | None = None


@dataclass
class DBConfig:
    url: str
    docker_managed: bool = False
    # PostgreSQL only; used when a database is first migrated to the
    # partitioned layout (civex.db.partitioning). None: the environment
    # (CIVEX_RECORDS_PARTITIONS), else 8. 0 or 1: keep `records` a plain table.
    records_partitions: int | None = None

    # Field ids a person chose to index in this computer's database
    # (`IndexService`, `domain/field_index.py`). About this database only: a
    # setting, never synced or in history, and kept when the database moves.
    indexed_fields: list[str] = field(default_factory=list)

    # PostgreSQL deadlines, in seconds (`DBLimits`, `civex.db.limits`). None:
    # the environment, else the default; 0 turns one off.
    statement_timeout: int | None = None
    idle_transaction_timeout: int | None = None
    client_check_interval: int | None = None


DEFAULT_RECORDS_PARTITIONS = 8
DEFAULT_AUDIT_MONTHS_AHEAD = 2

ENV_RECORDS = "CIVEX_RECORDS_PARTITIONS"
ENV_AUDIT = "CIVEX_AUDIT_PARTITIONS"
ENV_AUDIT_AHEAD = "CIVEX_AUDIT_MONTHS_AHEAD"

_OFF_WORDS = {"off", "none", "false", "no"}


def _partition_count(value: object, source: str) -> int:
    """A partition count from a config value or environment string: a whole
    number, or one of the words that mean "none" (a count below 2 keeps a
    plain table)."""
    if isinstance(value, bool):
        raise ConfigError(f"{source}: expected a number or 'off', got {value!r}")
    if isinstance(value, int):
        number = value
    else:
        word = str(value).strip().lower()
        if word in _OFF_WORDS:
            return 0
        try:
            number = int(word)
        except ValueError:
            raise ConfigError(
                f"{source}: expected a number or 'off', got {value!r}"
            ) from None
    if number < 0:
        raise ConfigError(f"{source}: must not be negative, got {number}")
    return number


@dataclass(frozen=True)
class PartitionLayout:
    """Which partitioned layout a PostgreSQL database gets when it is migrated
    (civex.db.partitioning; docs/contributing/records-partitioning.md).

    Only read when the migration runs (once per database): changing it later
    does not re-layout an existing database. SQLite ignores it.
    """

    records_partitions: int = DEFAULT_RECORDS_PARTITIONS  # < 2: plain table
    audit_monthly: bool = True
    audit_months_ahead: int = DEFAULT_AUDIT_MONTHS_AHEAD

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> PartitionLayout:
        env = os.environ if environ is None else environ
        records = env.get(ENV_RECORDS, "").strip()
        audit = env.get(ENV_AUDIT, "").strip().lower()
        ahead = env.get(ENV_AUDIT_AHEAD, "").strip()
        return cls(
            records_partitions=(
                _partition_count(records, ENV_RECORDS)
                if records
                else DEFAULT_RECORDS_PARTITIONS
            ),
            audit_monthly=audit not in _OFF_WORDS | {"0"},
            audit_months_ahead=(
                _partition_count(ahead, ENV_AUDIT_AHEAD)
                if ahead
                else DEFAULT_AUDIT_MONTHS_AHEAD
            ),
        )

    @classmethod
    def for_config(
        cls, db: "DBConfig", environ: Mapping[str, str] | None = None
    ) -> PartitionLayout:
        """The layout a project's `[db]` section asks for, else the
        environment's. Every place that migrates a project's database takes
        its layout from here."""
        layout = cls.from_env(environ)
        if db.records_partitions is not None:
            layout = replace(layout, records_partitions=db.records_partitions)
        return layout


DEFAULT_STATEMENT_TIMEOUT = 30
# Off until the sync stops holding a transaction across network calls: a
# request that streams a file in or out keeps its transaction open meanwhile.
DEFAULT_IDLE_TRANSACTION_TIMEOUT = 0
DEFAULT_CLIENT_CHECK_INTERVAL = 10
# A sync request may apply a large push: it gets this many times as long.
SYNC_STATEMENT_FACTOR = 4

ENV_STATEMENT_TIMEOUT = "CIVEX_DB_STATEMENT_TIMEOUT"
ENV_IDLE_TRANSACTION_TIMEOUT = "CIVEX_DB_IDLE_TRANSACTION_TIMEOUT"
ENV_CLIENT_CHECK_INTERVAL = "CIVEX_DB_CLIENT_CHECK_INTERVAL"

_LIMIT_FIELDS = (
    ("statement_timeout", ENV_STATEMENT_TIMEOUT, DEFAULT_STATEMENT_TIMEOUT),
    (
        "idle_transaction_timeout",
        ENV_IDLE_TRANSACTION_TIMEOUT,
        DEFAULT_IDLE_TRANSACTION_TIMEOUT,
    ),
    ("client_check_interval", ENV_CLIENT_CHECK_INTERVAL, DEFAULT_CLIENT_CHECK_INTERVAL),
)


def _seconds(value: object, source: str) -> int:
    """A number of seconds from a config value or environment string: a whole
    number of at least 0, or a word meaning "off" (0)."""
    if isinstance(value, bool):
        raise ConfigError(f"{source}: expected seconds or 'off', got {value!r}")
    if isinstance(value, int):
        number = value
    else:
        word = str(value).strip().lower()
        if word in _OFF_WORDS:
            return 0
        try:
            number = int(word)
        except ValueError:
            raise ConfigError(
                f"{source}: expected seconds or 'off', got {value!r}"
            ) from None
    if number < 0:
        raise ConfigError(f"{source}: expected seconds or 'off', got {value!r}")
    return number


@dataclass(frozen=True)
class DBLimits:
    """Deadlines for PostgreSQL work on engines civex makes itself
    (`civex.db.limits`). The statement and idle-transaction deadlines apply to
    requests to civex's own server; the client check to every connection.
    Migrations, partition conversion, imports and other long work are exempt.
    A host's own engine (`Project.engine`) gets none of them. SQLite ignores
    them all. 0 turns one off."""

    statement_timeout: int = DEFAULT_STATEMENT_TIMEOUT
    idle_transaction_timeout: int = DEFAULT_IDLE_TRANSACTION_TIMEOUT
    client_check_interval: int = DEFAULT_CLIENT_CHECK_INTERVAL

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> DBLimits:
        env = os.environ if environ is None else environ
        values: dict[str, int] = {}
        for name, var, default in _LIMIT_FIELDS:
            raw = env.get(var, "").strip()
            values[name] = _seconds(raw, var) if raw else default
        return cls(**values)

    @classmethod
    def for_config(
        cls, db: "DBConfig", environ: Mapping[str, str] | None = None
    ) -> DBLimits:
        """The deadlines a project's `[db]` section sets, else the
        environment's, else the defaults."""
        limits = cls.from_env(environ)
        chosen = {
            name: getattr(db, name)
            for name, _, _ in _LIMIT_FIELDS
            if getattr(db, name) is not None
        }
        return replace(limits, **chosen) if chosen else limits


VOLUME_KIND_STORE = "store"
VOLUME_KIND_TRACKED = "tracked"
VOLUME_KINDS = (VOLUME_KIND_STORE, VOLUME_KIND_TRACKED)


@dataclass
class VolumeConfig:
    name: str
    path: (
        str  # raw string — may be relative (resolved against project root) or absolute
    )
    allocated_gb: float | None = None  # None = unlimited
    # Identity: also written to a `.civex-volume` marker in the volume's root,
    # so the drive is recognised wherever it is mounted and a different drive
    # at the same path is not mistaken for it. Set by `store add` / `store
    # adopt`; None for a volume that predates identities (checked by path only).
    id: str | None = None
    state: str = "active"  # active | readonly | retired
    # What the volume is called wherever a person sees it; None = its name.
    # `name` is the volume's permanent key: the inventory, file references,
    # placements, exports and transfers all refer to it, so renaming a volume
    # changes only this (`StoreService.rename_volume`), never the key.
    label: str | None = None
    # "store": Civex's own files, kept by content (`<root>/<sha[:2]>/...`).
    # "tracked": a drive whose files Civex only reads where they are: `path`
    # is the drive's root (its marker is there) and `folders` the folders on
    # it that are tracked. Civex never writes, moves or deletes anything on a
    # tracked drive but its own marker (`VolumeAwareFileObjectStore._mutable`).
    kind: str = "store"
    folders: list[str] = field(default_factory=list)  # tracked only: POSIX, relative
    # False: no marker could be written on the drive (a read-only share); its
    # identity is kept here only, and judged by its tracked files.
    marker: bool = True

    @property
    def display(self) -> str:
        """The volume as a person knows it: its label, else its name."""
        return self.label or self.name

    @property
    def tracked(self) -> bool:
        return self.kind == VOLUME_KIND_TRACKED


@dataclass
class PlacementConfig:
    """A collection's home volume. Keyed in `StoreConfig.placement` by the
    collection's id, so renaming a collection changes nothing here."""

    volume: str  # a key of StoreConfig.volumes
    on_unavailable: str = "spill"  # domain.placement: spill | fail


@dataclass
class S3Config:
    """Files kept in an S3 bucket (or anything speaking its API: MinIO, R2)
    instead of on drives: `[store.s3]`. Objects are `<prefix>/<sha[:2]>/<sha[2:]>`.
    Credentials are never here (config.toml is shared and backed up): boto3
    reads them from the environment, `profile`, or the machine's role."""

    bucket: str
    prefix: str = ""
    region: str | None = None
    endpoint: str | None = None  # e.g. "http://127.0.0.1:9000" for MinIO
    profile: str | None = None  # an AWS profile name, else the default chain
    # Names of environment variables holding the keys (never the keys). Take
    # precedence over `profile`; a named variable that is unset or empty is an
    # error, never a fallback to another source. They let one process hold
    # several S3Configs with different credentials.
    access_key_env: str | None = None
    secret_key_env: str | None = None
    session_token_env: str | None = None
    # Files go straight between a device or browser and the bucket by presigned
    # URL (`direct_files`), never through civex. Off: civex streams them.
    direct: bool = True


# The one logical volume an S3 store is: what its inventory rows and the
# `location` on a file value name.
S3_VOLUME = "s3"


@dataclass
class StoreConfig:
    volumes: dict[str, VolumeConfig]
    volume_queue: list[str]
    # Files in a bucket instead of on drives. With it set the volumes above
    # are not used (the project has no drives); see `S3Config`.
    s3: S3Config | None = None
    warn_below_pct: float = (
        10.0  # show warning in UI when less than this % of space remains
    )
    full_below_gb: float = (
        1.0  # treat volume as full below this disk headroom (absolute)
    )
    # collection id -> home volume. Per-machine like the volumes it names, so
    # it lives here and not on the collection (which dump/sync carry elsewhere).
    placement: dict[str, PlacementConfig] = field(default_factory=dict)
    # Keys of volumes removed from this project. Something saved may still
    # name one (an export, a move); it must never be read as another volume
    # that happens to be called that, so no label may take one.
    removed_volumes: list[str] = field(default_factory=list)

    def homes(self) -> dict[str, str]:
        """Collection id -> its home drive, for drives that exist."""
        return {
            cid: place.volume
            for cid, place in self.placement.items()
            if place.volume in self.volumes
        }

    def label_of(self, name: str) -> str:
        """What the volume whose key is `name` is called: its label, else the
        key itself (also for a volume this computer does not know). Keys only:
        a name someone typed goes through `find_volume` first."""
        vc = self.volumes.get(name)
        return vc.display if vc is not None else name

    def find_volume(self, ref: str) -> str | None:
        """The key of the volume `ref` names: a key exactly, else a key or a
        label regardless of case. None if neither. Unambiguous because a label
        may not equal another volume's key or label (`rename_volume`), nor a
        new key an existing one in another case (`add_volume`)."""
        if ref in self.volumes:
            return ref
        wanted = " ".join(ref.split()).casefold()
        for name in self.volumes:
            if name.casefold() == wanted:
                return name
        if wanted in {k.casefold() for k in self.removed_volumes}:
            return None  # a removed volume's key is never another's label
        for name, vc in self.volumes.items():
            if vc.label is not None and vc.label.casefold() == wanted:
                return name
        return None

    def resolve_volume(self, ref: str) -> str:
        """The key of the volume `ref` names (its key or its label, in any
        case), or NotFoundError. The one reading of a volume someone typed or
        sent: every command and request that takes a volume goes through it."""
        key = self.find_volume(ref)
        if key is None:
            raise NotFoundError(f"Volume '{ref}' not found")
        return key


def _default_store(project_root: Path) -> StoreConfig:
    default_vol = VolumeConfig(name="default", path="_civex/objects")
    return StoreConfig(volumes={"default": default_vol}, volume_queue=["default"])


@dataclass
class Config:
    project_root: Path
    db: DBConfig
    store: StoreConfig | None = (
        None  # None until first access; use store_config property
    )
    ai: AIConfig | None = None  # None when [ai] is absent and ANTHROPIC_API_KEY not set
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)
    workflows: WorkflowsConfig = field(default_factory=WorkflowsConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    map: MapConfig = field(default_factory=MapConfig)
    retention: RetentionConfig = field(default_factory=RetentionConfig)
    automation: AutomationConfig = field(default_factory=AutomationConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)
    import_: ImportConfig = field(default_factory=ImportConfig)
    identity: IdentityConfig = field(default_factory=IdentityConfig)
    project: ProjectConfig = field(default_factory=ProjectConfig)

    @property
    def civex_dir(self) -> Path:
        return self.project_root / "_civex"

    @property
    def objects_dir(self) -> Path:
        return self.civex_dir / "objects"

    @property
    def store_config(self) -> StoreConfig:
        if self.store is None:
            self.store = _default_store(self.project_root)
        return self.store


def find_project_root(start: Path | None = None) -> Path | None:
    """Walk up from `start` (the cwd by default) looking for a _civex
    directory."""
    here = (start or Path.cwd()).resolve()
    for directory in [here, *here.parents]:
        if (directory / "_civex").is_dir():
            return directory
    return None


def _retry_sharing_violation(action, attempts: int = 40, delay: float = 0.005):
    """Run `action()`; on Windows, a file that another thread has open for
    reading or replacing raises PermissionError for a moment, so try again.
    Elsewhere (and when it persists) the error is real and propagates."""
    for attempt in range(attempts):
        try:
            return action()
        except PermissionError:
            if os.name != "nt" or attempt == attempts - 1:
                raise
            time.sleep(delay)


def _optional_days(value: object) -> int | None:
    """A retention period in days from the file: a positive whole number, or
    nothing (0 or absent) for keep-forever."""
    if value is None:
        return None
    days = int(value)  # type: ignore[call-overload]
    return days if days > 0 else None


def load_config() -> Config:
    """The configuration of the project the current directory is in."""
    root = find_project_root()
    if root is None:
        raise ConfigError("No civex project found. Run `civex init` to create one.")
    return load_config_at(root)


def load_config_at(root: Path) -> Config:
    """The configuration of the project at `root`, read from its config.toml."""
    config_path = root / "_civex" / "config.toml"

    def _read() -> dict:
        with open(config_path, "rb") as f:
            return tomllib.load(f)

    try:
        data = _retry_sharing_violation(_read)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(
            f"Malformed config file ({config_path}): {e}. "
            "If the database URL contains backslashes (Windows path), replace them with forward slashes."
        )
    return parse_config(data, root)


def _warn_label_clashes(sc: StoreConfig) -> None:
    """Say so when a hand-edited config.toml gives two volumes the same
    name, or one the key of another: it still loads (a key always means its
    own volume), but the label can't name a volume."""
    import logging

    taken: dict[str, str] = {k.casefold(): k for k in sc.volumes}
    taken.update({k.casefold(): k for k in sc.removed_volumes})
    for name, vc in sc.volumes.items():
        if vc.label is None:
            continue
        other = taken.get(vc.label.casefold())
        if other is not None and other != name:
            logging.getLogger(__name__).warning(
                "Volume '%s' is labelled '%s', which is already the name of "
                "volume '%s'; rename one of them (civex store rename).",
                name,
                vc.label,
                other,
            )
        taken.setdefault(vc.label.casefold(), name)


def parse_config(data: dict, root: Path) -> Config:
    """A `Config` from what a config.toml holds (the parsed TOML), for the
    project at `root`. Pure: whoever keeps the text (a file beside the
    project, a hosted service's database) parses it with this, and writes it
    back with `render_config`, so there is one reading of every setting."""
    store: StoreConfig | None = None
    if "store" in data:
        sd = data["store"]
        raw_vols = sd.get("volumes", {})
        volumes = {
            name: VolumeConfig(
                name=name,
                path=vcfg["path"],
                allocated_gb=vcfg.get("allocated_gb"),
                id=vcfg.get("id"),
                state=vcfg.get("state", "active"),
                label=vcfg.get("label") or None,
                kind=(
                    VOLUME_KIND_TRACKED
                    if vcfg.get("kind") == VOLUME_KIND_TRACKED
                    else VOLUME_KIND_STORE
                ),
                folders=[str(f) for f in vcfg.get("folders") or []],
                marker=vcfg.get("marker", True) is not False,
            )
            for name, vcfg in raw_vols.items()
        }
        if not volumes:
            volumes = {"default": VolumeConfig(name="default", path="_civex/objects")}
        queue = sd.get("volume_queue", list(volumes.keys()))
        placement = {
            cid: PlacementConfig(
                volume=pcfg["volume"],
                on_unavailable=pcfg.get("on_unavailable", "spill"),
            )
            for cid, pcfg in sd.get("placement", {}).items()
        }
        s3: S3Config | None = None
        if "s3" in sd:
            s3d = sd["s3"]
            if not s3d.get("bucket"):
                raise ConfigError("[store.s3] needs a bucket")
            s3 = S3Config(
                bucket=str(s3d["bucket"]),
                prefix=str(s3d.get("prefix", "")).strip("/"),
                region=s3d.get("region") or None,
                endpoint=s3d.get("endpoint") or None,
                profile=s3d.get("profile") or None,
                access_key_env=s3d.get("access_key_env") or None,
                secret_key_env=s3d.get("secret_key_env") or None,
                session_token_env=s3d.get("session_token_env") or None,
                direct=bool(s3d.get("direct", True)),
            )
        store = StoreConfig(
            volumes=volumes,
            volume_queue=queue,
            warn_below_pct=float(sd.get("warn_below_pct", 10.0)),
            full_below_gb=float(sd.get("full_below_gb", 1.0)),
            placement=placement,
            s3=s3,
            removed_volumes=[str(k) for k in sd.get("removed_volumes", [])],
        )
        _warn_label_clashes(store)

    ai: AIConfig | None = None
    ai_data = data.get("ai", {})
    import os

    config_key = ai_data.get("api_key")
    env_key = os.environ.get("ANTHROPIC_API_KEY")
    api_key = config_key or env_key
    if api_key:
        ai = AIConfig(
            api_key=api_key,
            model=ai_data.get("model", "claude-sonnet-4-6"),
            provider=ai_data.get("provider", "anthropic"),
            base_url=ai_data.get("base_url") or None,
            from_env=(not config_key and bool(env_key)),
        )

    log_data = data.get("logging", {})
    logging_cfg = LoggingConfig(
        level=str(log_data.get("level", "INFO")),
        json_console=log_data.get("json_console"),
        to_file=bool(log_data.get("to_file", True)),
    )

    tel_data = data.get("telemetry", {})
    telemetry_cfg = TelemetryConfig(
        dsn=tel_data.get("dsn") or os.environ.get("CIVEX_SENTRY_DSN"),
        environment=str(tel_data.get("environment", "local")),
    )

    workflows_data = data.get("workflows", {})
    workflows_cfg = WorkflowsConfig(
        step_timeout=float(workflows_data.get("step_timeout", 60.0)),
        max_file_mb=max(1, int(workflows_data.get("max_file_mb", 100))),
        max_files_mb=max(1, int(workflows_data.get("max_files_mb", 500))),
    )

    ui_data = data.get("ui", {})
    ui_cfg = UIConfig(show_advanced=bool(ui_data.get("show_advanced", False)))

    map_data = data.get("map", {})
    map_cfg = MapConfig(
        tile_url=map_data.get("tile_url") or None,
        attribution=map_data.get("attribution") or None,
    )

    retention_data = data.get("retention", {})
    retention_cfg = RetentionConfig(
        purge_after_days=int(retention_data.get("purge_after_days", 30)),
        auto_purge_deleted=bool(retention_data.get("auto_purge_deleted", False)),
        audit_days=_optional_days(retention_data.get("audit_days")),
        # Absent is the default; 0 is kept forever (so "off" survives a save).
        values_days=_optional_days(
            retention_data.get("values_days", DEFAULT_VALUES_DAYS)
        ),
        run_days=_optional_days(retention_data.get("run_days")),
    )

    automation_cfg = AutomationConfig(
        paused=bool(data.get("automation", {}).get("paused", False)),
    )

    identity_name = str(data.get("identity", {}).get("name") or "").strip()[:100]
    project_cfg = ProjectConfig(
        read_only=bool(data.get("project", {}).get("read_only", False))
    )
    import_data = data.get("import", {})
    _imp = ImportConfig()
    import_cfg = ImportConfig(
        **{
            name: max(1, int(import_data.get(name, getattr(_imp, name))))
            for name in _imp.__dataclass_fields__
        }
    )
    sync_data = data.get("sync", {})
    sync_cfg = SyncConfig(
        remote=(str(sync_data["remote"]).rstrip("/") or None)
        if sync_data.get("remote")
        else None,
        serve=bool(sync_data.get("serve", False)),
        paused=bool(sync_data.get("paused", False)),
        interval_seconds=_interval(sync_data.get("interval_seconds", 60)),
        arriving_hours=_hours(sync_data.get("arriving_hours", 24)),
        download_files=(
            str(sync_data.get("download_files"))
            if sync_data.get("download_files") in DOWNLOAD_MODES
            else "all"
        ),
        collection_files={
            str(cid): str(mode)
            for cid, mode in (sync_data.get("collection_files") or {}).items()
            if mode in COLLECTION_FILE_MODES
        },
        library=(
            str(sync_data.get("library"))
            if sync_data.get("library") in LIBRARY_MODES
            else "workflows"
        ),
        stores_files=_stores_files(sync_data.get("stores_files")),
        upload_limit=_upload_limit(sync_data.get("upload_limit")),
    )

    return Config(
        project_root=root,
        db=DBConfig(
            url=data["db"]["url"],
            docker_managed=bool(data["db"].get("docker_managed", False)),
            indexed_fields=[str(f) for f in data["db"].get("indexed_fields", [])],
            records_partitions=(
                _partition_count(
                    data["db"]["records_partitions"], "[db] records_partitions"
                )
                if "records_partitions" in data["db"]
                else None
            ),
            **{
                name: _seconds(data["db"][name], f"[db] {name}")
                for name, _, _ in _LIMIT_FIELDS
                if name in data["db"]
            },
        ),
        store=store,
        ai=ai,
        logging=logging_cfg,
        telemetry=telemetry_cfg,
        workflows=workflows_cfg,
        ui=ui_cfg,
        map=map_cfg,
        import_=import_cfg,
        retention=retention_cfg,
        automation=automation_cfg,
        sync=sync_cfg,
        identity=IdentityConfig(name=identity_name or None),
        project=project_cfg,
    )


def _ts(s: str) -> str:
    """Escape a string for use inside a TOML double-quoted value."""
    return s.replace("\\", "/")  # backslashes → forward slashes (valid on all OSes)


def _tv(s: str) -> str:
    """A TOML basic string for free text that may contain quotes. Written as
    UTF-8, not escaped: JSON escapes a character beyond the BMP as a surrogate
    pair (`\\ud83d...`), which TOML refuses, so the file would not load. DEL is
    the one character JSON leaves raw that TOML does not allow."""
    import json

    return json.dumps(s, ensure_ascii=False).replace("\x7f", "\\u007f")


def _tk(s: str) -> str:
    """Return a TOML key segment, quoted if necessary."""
    import re

    if re.fullmatch(r"[A-Za-z0-9_-]+", s):
        return s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def read_automation_paused(civex_dir: Path) -> bool:
    """Whether automation is paused, read straight from `config.toml` (see
    `read_flag`): every trigger, queue claim and workflow step asks, and a
    worker in another process must see a Stop at once."""
    return read_flag(civex_dir, "automation", "paused")


def read_sync_flag(civex_dir: Path, key: str) -> bool:
    """A boolean from `[sync]` (`serve`, `paused`), read straight from
    `config.toml` (see `read_flag`)."""
    return read_flag(civex_dir, "sync", key)


def render_config(config: Config) -> str:
    """A `Config` as config.toml text: only what differs from the defaults is
    written. Pure, and the inverse of `parse_config`."""
    lines: list[str] = [
        "[db]\n",
        f'url = "{_ts(config.db.url)}"\n',
    ]
    if config.db.docker_managed:
        lines.append("docker_managed = true\n")
    if config.db.records_partitions is not None:
        lines.append(f"records_partitions = {int(config.db.records_partitions)}\n")
    for name, _, _ in _LIMIT_FIELDS:
        if getattr(config.db, name) is not None:
            lines.append(f"{name} = {int(getattr(config.db, name))}\n")
    if config.db.indexed_fields:
        listed = ", ".join(_tv(f) for f in config.db.indexed_fields)
        lines.append(f"indexed_fields = [{listed}]\n")

    if config.ai and not config.ai.from_env:
        lines += ["\n[ai]\n", f'api_key = "{_ts(config.ai.api_key)}"\n']
        lines.append(f'model = "{config.ai.model}"\n')
        if config.ai.provider != "anthropic":
            lines.append(f'provider = "{config.ai.provider}"\n')
        if config.ai.base_url:
            lines.append(f'base_url = "{_ts(config.ai.base_url)}"\n')

    sc = config.store
    if sc is not None:
        is_default = (
            list(sc.volumes.keys()) == ["default"]
            and sc.volumes["default"].path == "_civex/objects"
            and sc.volumes["default"].allocated_gb is None
            and sc.volumes["default"].id is None
            and sc.volumes["default"].state == "active"
            and sc.volumes["default"].label is None
            and sc.volume_queue == ["default"]
            and sc.warn_below_pct == 10.0
            and sc.full_below_gb == 1.0
            and not sc.placement
            and not sc.removed_volumes
            and sc.s3 is None
        )
        if not is_default:
            queue_str = ", ".join(f'"{_ts(n)}"' for n in sc.volume_queue)
            lines += [
                "\n[store]\n",
                f"volume_queue = [{queue_str}]\n",
                f"warn_below_pct = {sc.warn_below_pct}\n",
                f"full_below_gb = {sc.full_below_gb}\n",
            ]
            if sc.removed_volumes:
                removed = ", ".join(_tv(k) for k in sc.removed_volumes)
                lines.append(f"removed_volumes = [{removed}]\n")
            for vol in sc.volumes.values():
                key = f"store.volumes.{_tk(vol.name)}"
                lines.append(f"\n[{key}]\n")
                lines.append(f'path = "{_ts(vol.path)}"\n')
                if vol.allocated_gb is not None:
                    lines.append(f"allocated_gb = {vol.allocated_gb}\n")
                if vol.id:
                    lines.append(f'id = "{_ts(vol.id)}"\n')
                if vol.state != "active":
                    lines.append(f'state = "{_ts(vol.state)}"\n')
                if vol.label is not None and vol.label != vol.name:
                    lines.append(f"label = {_tv(vol.label)}\n")
                if vol.tracked:
                    lines.append(f'kind = "{VOLUME_KIND_TRACKED}"\n')
                    folders = ", ".join(_tv(f) for f in vol.folders)
                    lines.append(f"folders = [{folders}]\n")
                    if not vol.marker:
                        lines.append("marker = false\n")
            for cid, place in sc.placement.items():
                lines.append(f"\n[store.placement.{_tk(cid)}]\n")
                lines.append(f'volume = "{_ts(place.volume)}"\n')
                if place.on_unavailable != "spill":
                    lines.append(f'on_unavailable = "{_ts(place.on_unavailable)}"\n')
            if sc.s3 is not None:
                lines.append("\n[store.s3]\n")
                lines.append(f"bucket = {_tv(sc.s3.bucket)}\n")
                if sc.s3.prefix:
                    lines.append(f"prefix = {_tv(sc.s3.prefix)}\n")
                if sc.s3.region:
                    lines.append(f"region = {_tv(sc.s3.region)}\n")
                if sc.s3.endpoint:
                    lines.append(f"endpoint = {_tv(sc.s3.endpoint)}\n")
                if sc.s3.profile:
                    lines.append(f"profile = {_tv(sc.s3.profile)}\n")
                for _k in ("access_key_env", "secret_key_env", "session_token_env"):
                    if getattr(sc.s3, _k):
                        lines.append(f"{_k} = {_tv(getattr(sc.s3, _k))}\n")
                if not sc.s3.direct:
                    lines.append("direct = false\n")

    if config.workflows.step_timeout != 60.0:
        lines += [
            "\n[workflows]\n",
            f"step_timeout = {config.workflows.step_timeout}\n",
        ]

    if config.ui.show_advanced:
        lines += ["\n[ui]\n", "show_advanced = true\n"]

    if config.map.tile_url or config.map.attribution:
        lines.append("\n[map]\n")
        if config.map.tile_url:
            lines.append(f"tile_url = {_tv(config.map.tile_url)}\n")
        if config.map.attribution:
            lines.append(f"attribution = {_tv(config.map.attribution)}\n")

    if config.automation.paused:
        lines += ["\n[automation]\n", "paused = true\n"]

    if config.identity.name:
        lines += ["\n[identity]\n", f"name = {_tv(config.identity.name)}\n"]

    if config.project.read_only:
        lines += ["\n[project]\n", "read_only = true\n"]

    sync = config.sync
    if (
        sync.remote
        or sync.serve
        or sync.paused
        or sync.interval_seconds != 60
        or sync.arriving_hours != 24
        or sync.download_files != "all"
        or sync.library != "workflows"
        or sync.stores_files
        or sync.upload_limit != "auto"
    ):
        lines.append("\n[sync]\n")
        if sync.remote:
            lines.append(f"remote = {_tv(sync.remote)}\n")
        if sync.serve:
            lines.append("serve = true\n")
        if sync.paused:
            lines.append("paused = true\n")
        if sync.interval_seconds != 60:
            lines.append(f"interval_seconds = {sync.interval_seconds}\n")
        if sync.arriving_hours != 24:
            lines.append(f"arriving_hours = {sync.arriving_hours}\n")
        if sync.download_files != "all":
            lines.append(f"download_files = {_tv(sync.download_files)}\n")
        if sync.library != "workflows":
            lines.append(f"library = {_tv(sync.library)}\n")
        if sync.stores_files:
            lines.append(f"stores_files = {_tv(sync.stores_files)}\n")
        if sync.upload_limit != "auto":
            lines.append(f"upload_limit = {_tv(sync.upload_limit)}\n")
    if sync.collection_files:
        lines.append("\n[sync.collection_files]\n")
        for cid, mode in sorted(sync.collection_files.items()):
            lines.append(f"{_tv(cid)} = {_tv(mode)}\n")

    import_lines = [
        f"{name} = {getattr(config.import_, name)}\n"
        for name in ImportConfig.__dataclass_fields__
        if getattr(config.import_, name) != getattr(ImportConfig(), name)
    ]
    if import_lines:
        lines += ["\n[import]\n", *import_lines]

    retention = config.retention
    retention_lines = []
    if retention.purge_after_days != 30:
        retention_lines.append(f"purge_after_days = {retention.purge_after_days}\n")
    if retention.auto_purge_deleted:
        retention_lines.append("auto_purge_deleted = true\n")
    if retention.audit_days is not None:
        retention_lines.append(f"audit_days = {retention.audit_days}\n")
    if retention.run_days is not None:
        retention_lines.append(f"run_days = {retention.run_days}\n")
    if retention.values_days != DEFAULT_VALUES_DAYS:
        retention_lines.append(f"values_days = {retention.values_days or 0}\n")
    if retention_lines:
        lines += ["\n[retention]\n", *retention_lines]

    content = "".join(lines)

    # Validate the generated TOML before anyone keeps it.
    try:
        tomllib.loads(content)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(
            f"Generated config is invalid TOML: {e}\n\nContent:\n{content}"
        ) from e
    return content


def save_config(config: Config) -> None:
    """Write config back to _civex/config.toml, atomically."""
    config_path = config.civex_dir / "config.toml"
    content = render_config(config)

    # Write a temporary file beside it, check that parses, then swap it in with
    # one atomic rename. Every request reads this file, and a transfer rewrites
    # it while freezing a volume, so a reader must see the old file or the new
    # one, never half of either; and if anything fails the original is untouched.
    tmp = config_path.with_name(
        f"{config_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        tmp.write_text(content, encoding="utf-8")
        with open(tmp, "rb") as f:
            tomllib.load(f)
        _retry_sharing_violation(lambda: os.replace(tmp, config_path))
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise ConfigError(
            f"Failed to write config (the original is untouched): {e}"
        ) from e


class ConfigStore(Protocol):
    """Where a project's settings are kept. The project beside a `_civex/`
    folder keeps them in its config.toml (`FileConfigStore`); a service hosting
    many projects keeps each project's in its own database. Services change
    settings through the store they were given, never by writing a file, so
    the same service runs in both places.

    `flag` answers one boolean fresh from wherever the settings are kept, for
    what is asked on every request or trigger (`[automation] paused`, `[sync]
    serve`), which another process may have just changed."""

    def load(self) -> Config: ...
    def save(self, config: Config) -> None: ...
    def flag(self, section: str, key: str) -> bool: ...


class FileConfigStore:
    """The settings of the project at `root`, in `_civex/config.toml`."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def load(self) -> Config:
        return load_config_at(self._root)

    def save(self, config: Config) -> None:
        save_config(config)

    def flag(self, section: str, key: str) -> bool:
        return read_flag(self._root / "_civex", section, key)


def read_flag(civex_dir: Path, section: str, key: str) -> bool:
    """A boolean from one table of `config.toml`, read straight from the file:
    cheap and cwd-independent, for what is asked per request or per background
    tick. False when the file can't be read."""
    try:
        data = tomllib.loads((civex_dir / "config.toml").read_text("utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False
    return bool(data.get(section, {}).get(key, False))
