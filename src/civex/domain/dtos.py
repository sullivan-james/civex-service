"""
Plain Python dataclasses that travel between every layer: CLI, services, repos, server.
No SQLAlchemy, no Pydantic — just data.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, NamedTuple

from civex.domain.citation import Citation
from civex.domain.release_views import DEFAULT as DEFAULT_VIEWS
from civex.domain.file_refs import media_type_of
from civex.domain.naming import display_label
from civex.domain.templating import from_field_list


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    dt = datetime.fromisoformat(s)
    return dt


@dataclass
class FieldDTO:
    id: uuid.UUID
    schema_id: uuid.UUID
    name: str
    dtype: str  # "integer" | "float" | "string" | "boolean" | "file" | "reference" | "url" | "reference_list" | "tags" | "longtext"
    required: bool
    restrictions: dict[str, Any]
    created_at: datetime
    default_value: Any | None = None
    position: int | None = None
    # Free-text display name; None means "derive one from name".
    # See civex.domain.naming for the name/label split.
    label: str | None = None
    # Soft-delete marker; None means live. See SchemaRepository.delete_field.
    deleted_at: datetime | None = None
    # Free text: what the field holds, for people (and exports).
    description: str | None = None
    # The concept the field stands for in a shared vocabulary: an absolute IRI
    # (`civex.domain.iris.validate_term`); None: none given.
    term: str | None = None

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.label)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "schema_id": str(self.schema_id),
            "name": self.name,
            "label": self.label,
            "description": self.description,
            "term": self.term,
            "dtype": self.dtype,
            "required": self.required,
            "restrictions": self.restrictions,
            "default_value": self.default_value,
            "position": self.position,
            "created_at": self.created_at.isoformat(),
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> FieldDTO:
        return cls(
            id=uuid.UUID(d["id"]),
            schema_id=uuid.UUID(d["schema_id"]),
            name=d["name"],
            label=d.get("label"),
            description=d.get("description"),
            term=d.get("term"),
            dtype=d["dtype"],
            required=d["required"],
            restrictions=d.get("restrictions") or {},
            default_value=d.get("default_value"),
            position=d.get("position"),
            created_at=datetime.fromisoformat(d["created_at"]),
            deleted_at=_parse_dt(d.get("deleted_at")),
        )


@dataclass
class SchemaDTO:
    id: uuid.UUID
    name: str
    description: str | None
    parent_id: uuid.UUID | None
    created_at: datetime
    fields: list[FieldDTO] = field(default_factory=list)
    # Template (domain/templating.py) that builds a record's natural name from
    # its field values; None means "use the first plain value".
    display_template: str | None = None
    # Free-text display name; None means "derive one from name".
    label: str | None = None
    # Soft-delete marker; None means live. See SchemaRepository.delete/restore.
    deleted_at: datetime | None = None
    # Fields deleted from this schema and still restorable. `fields` holds only
    # the live ones, so nothing that reads a schema sees a deleted field.
    deleted_fields: list[FieldDTO] = field(default_factory=list)
    # Uniqueness policies: each a list of this schema's own field ids. See
    # domain/uniqueness.py.
    unique_keys: list[list[str]] = field(default_factory=list)
    # The charts a list of this kind opens with (`civex.domain.charts`, each
    # as `Chart.to_dict` writes it); empty: none set.
    charts: list[dict[str, Any]] = field(default_factory=list)
    # The concept this kind of record stands for in a shared vocabulary: an
    # absolute IRI (`civex.domain.iris.validate_term`); None: none given.
    term: str | None = None

    @property
    def display_name(self) -> str:
        return display_label(self.name, self.label)

    @property
    def unique_key_names(self) -> list[list[str]]:
        """`unique_keys` by field name; a key naming a field that's gone is dropped."""
        by_id = {str(f.id): f.name for f in self.fields}
        return [
            [by_id[i] for i in key]
            for key in self.unique_keys
            if all(i in by_id for i in key)
        ]

    def to_dict(self) -> dict[str, Any]:
        # fields excluded — it's a loaded relationship, not a scalar property
        return {
            "id": str(self.id),
            "name": self.name,
            "label": self.label,
            "description": self.description,
            "term": self.term,
            "parent_id": str(self.parent_id) if self.parent_id else None,
            "display_template": self.display_template,
            "unique_keys": self.unique_keys,
            # None when none are set, as before kinds had charts: an entry
            # written then says the same thing as one written now.
            "charts": self.charts or None,
            "created_at": self.created_at.isoformat(),
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> SchemaDTO:
        return cls(
            id=uuid.UUID(d["id"]),
            name=d["name"],
            label=d.get("label"),
            description=d.get("description"),
            term=d.get("term"),
            parent_id=uuid.UUID(d["parent_id"]) if d.get("parent_id") else None,
            # Dumps and audit rows older than templates carry a field list.
            display_template=d.get("display_template")
            or (
                from_field_list(d["display_fields"])
                if d.get("display_fields")
                else None
            ),
            unique_keys=d.get("unique_keys") or [],
            charts=d.get("charts") or [],
            created_at=datetime.fromisoformat(d["created_at"]),
            deleted_at=_parse_dt(d.get("deleted_at")),
        )


@dataclass
class SchemaDeleteImpactDTO:
    """What deleting a schema would take with it, computed up front so the
    caller can warn before the delete happens rather than after it fails."""

    child_schema_count: int
    record_count: int


@dataclass
class ResolvedField:
    """
    A field together with the name of the schema it was defined on.
    Used by SchemaService.collect_fields() to show field inheritance.
    """

    field: FieldDTO
    source_schema_name: str


@dataclass(frozen=True)
class DeletedField:
    """A deleted field and the schema it was defined on (which may be an
    ancestor of the schema a record is typed by), so it can be restored."""

    field: FieldDTO
    schema_name: str


@dataclass(frozen=True)
class ResolvedSchema:
    """A schema with its inherited fields flattened and indexed. Resolving a
    schema walks its parent chain, so a caller does it once per operation and
    hands this down rather than each helper re-resolving from a schema id."""

    schema: SchemaDTO
    fields: list[ResolvedField]  # own fields first, then inherited
    by_name: dict[str, FieldDTO]
    name_to_id: dict[str, str]  # field name -> str(field.id)
    id_to_name: dict[str, str]  # str(field.id) -> field name
    # Fields deleted from this schema or one it inherits from, by str(field.id):
    # what a record's leftover values belong to, and what can be restored.
    deleted_by_id: dict[str, DeletedField] = field(default_factory=dict)


def values_by_name(
    data: dict[str, Any], id_to_name: dict[str, str], names: Any
) -> dict[str, Any]:
    """A record's stored values (keyed by field id) keyed by field name: the
    one rule for it. `id_to_name` and `names` (field names) are its kind's
    fields as resolved (`ResolvedSchema`), own and inherited.

    A record's data is the values of the fields its kind has. A deleted
    field's value stays in the stored data (so a restore brings it back) but
    isn't one of them. Nor is a value left under a key that names no field at
    all: the id of a field that is gone for good (its kind was purged, or the
    record's kind no longer sits under the one that had it), or a name kept
    from before values were stored by field id whose field has since gone.
    Passed through, it would read as a field no kind has, and a bundle or a
    release of the record could not be read back ("A line of records.jsonl
    can't be read")."""
    return {
        id_to_name.get(k, k): v
        for k, v in data.items()
        if k in id_to_name or k in names
    }


@dataclass
class FieldValueDTO:
    """One value of one record, described for a person: the record's name, where
    it lives, the field's label and type, and the value as it is now. What a
    list of changes needs to say "depth on Encounter 12" instead of two ids.
    Response-only: worked out when read, never stored, so a rename shows."""

    record_id: str
    record_name: str | None
    dataset_name: str | None
    schema_name: str | None
    field_name: str | None  # what a write names; None when the field is gone
    field_label: str | None  # None when the field no longer exists
    dtype: str | None
    value: Any = None
    record_deleted: bool = False
    field_deleted: bool = False


@dataclass
class NameIssue:
    """A schema or field whose `name` predates slug validation.

    Reported by `SchemaService.lint_names()` / `civex schema lint`. Nothing is
    broken — these names still resolve — but they read badly in workflow YAML
    and CSV headers, so they're worth renaming (with a label taking over the
    human-facing text).
    """

    kind: str  # "schema" | "field"
    schema_name: str
    name: str
    suggestion: str | None  # slugified alternative, None if undecidable


@dataclass
class DatasetDTO:
    id: uuid.UUID
    name: str
    description: str | None
    record_count: int
    created_at: datetime
    # Soft-delete marker; None means live. See DatasetRepository.delete/restore.
    deleted_at: datetime | None = None
    # IANA zone datetime values are read and shown in; None = unset.
    timezone: str | None = None
    # "local" | "global" -- see civex.domain.scopes.
    scope: str = "local"

    def to_dict(self) -> dict[str, Any]:
        # record_count excluded — it's a computed value, not stored on the entity
        return {
            "id": str(self.id),
            "name": self.name,
            "description": self.description,
            "timezone": self.timezone,
            "scope": self.scope,
            "created_at": self.created_at.isoformat(),
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> DatasetDTO:
        return cls(
            id=uuid.UUID(d["id"]),
            name=d["name"],
            description=d.get("description"),
            record_count=0,
            created_at=datetime.fromisoformat(d["created_at"]),
            deleted_at=_parse_dt(d.get("deleted_at")),
            # Absent in bundles/audit rows written before timezones existed.
            timezone=d.get("timezone"),
            # Likewise absent before collection scopes existed.
            scope=d.get("scope") or "local",
        )


@dataclass
class ViewDTO:
    """A saved column/filter/sort definition against a base schema -- a named
    civex.domain.query.RecordQuery plus columns. filter_tree is the filter
    tree shape of civex.domain.filters, unchanged: its conditions may test the
    base schema's own fields, an ancestor's or a descendant's. columns may
    additionally contain single-hop reference-field joins (see ViewService)."""

    id: uuid.UUID
    schema_id: uuid.UUID
    schema_name: str  # denormalised for display, resolved by the repo
    name: str
    columns: list[str]  # base schema field names, or "ref_field.target_field" joins
    filter_tree: dict[str, Any] | None  # civex.domain.filters wire shape
    sort: list[dict[str, Any]]  # [{"field": <name>, "direction": "asc"|"desc"}, ...]
    created_at: datetime
    # How the view's files are arranged when exported: "tree" or "flat"
    # (civex.domain.file_access.LAYOUTS).
    files_layout: str = "tree"

    def to_dict(self) -> dict[str, Any]:
        # schema_name excluded -- denormalized display field, not stored on the entity
        return {
            "id": str(self.id),
            "schema_id": str(self.schema_id),
            "name": self.name,
            "columns": self.columns,
            "filter_tree": self.filter_tree,
            "sort": self.sort,
            "files_layout": self.files_layout,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ViewDTO:
        return cls(
            id=uuid.UUID(d["id"]),
            schema_id=uuid.UUID(d["schema_id"]),
            schema_name="",
            name=d["name"],
            columns=d.get("columns") or [],
            filter_tree=d.get("filter_tree"),
            sort=d.get("sort") or [],
            created_at=datetime.fromisoformat(d["created_at"]),
            files_layout=d.get("files_layout") or "tree",
        )


@dataclass
class DashboardDTO:
    """The project's Analytics page as stored: its cards in order, each as
    `civex.domain.dashboard.Card.to_dict` writes it."""

    id: uuid.UUID
    cards: list[dict[str, Any]]
    created_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "cards": self.cards,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class DashboardCardDTO:
    """A card as the page shows it: the stored card, and for a chart the
    names of the kind and collection its records are of (None when that
    kind, or the collection, is gone)."""

    card: Any  # civex.domain.dashboard.Card
    schema_name: str | None = None
    schema_label: str | None = None
    collection_name: str | None = None
    # Why the chart can't be drawn any more (its kind or collection is gone).
    problem: str | None = None


@dataclass
class DashboardPageDTO:
    cards: list[DashboardCardDTO]
    # Whether anyone has edited the page yet (False: the default cards).
    edited: bool


@dataclass
class ExportDefinitionDTO:
    """An export saved with a schema (`schema_name`): which kind of record holds
    the files (`holder`, None = any kind beneath), which file fields (empty =
    every one), a filter on those records, and a layout
    (civex.domain.file_access.LAYOUTS). Which collection or record it runs on is
    not part of it."""

    id: uuid.UUID
    schema_id: uuid.UUID
    schema_name: str  # denormalised for display, resolved by the repo
    name: str
    holder_id: uuid.UUID | None
    holder: str | None  # the holder's schema name, resolved by the repo
    fields: list[str]
    filter_tree: dict[str, Any] | None
    files_layout: str
    created_at: datetime
    # Whether the files are exported (False: tables alone), and the tables to
    # make beside them (`civex.domain.tables.TableSpec`s as dicts).
    include_files: bool = True
    tables: list[dict[str, Any]] = field(default_factory=list)
    # How a run hands it over (civex.domain.file_access.METHODS) and, for a
    # copy, the drive to copy onto (None: the project folder).
    method: str = "link"
    volume: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "schema_id": str(self.schema_id),
            "name": self.name,
            "holder_id": str(self.holder_id) if self.holder_id else None,
            "fields": self.fields,
            "filter_tree": self.filter_tree,
            "files_layout": self.files_layout,
            "include_files": self.include_files,
            "tables": self.tables,
            "method": self.method,
            "volume": self.volume,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class FileRef:
    """
    Stored as a dict in record.data for 'file' dtype fields.
    The actual bytes live in <volume_path>/<sha256[:2]>/<sha256[2:]>.
    """

    sha256: str
    filename: str  # original user-facing filename
    size: int  # bytes
    volume: str = "default"  # which named volume holds this object
    # Its media (MIME) type, judged by the name's extension when it is stored
    # (`file_refs.media_type_of`). Not part of a release's record hash.
    media_type: str = ""

    def __post_init__(self) -> None:
        if not self.media_type:
            self.media_type = media_type_of(self.filename)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sha256": self.sha256,
            "filename": self.filename,
            "size": self.size,
            "volume": self.volume,
            "media_type": self.media_type,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> FileRef:
        return cls(
            sha256=d["sha256"],
            filename=d["filename"],
            size=d["size"],
            volume=d.get("volume", "default"),
            media_type=d.get("media_type") or "",
        )


# Keys the server adds to a file value in responses. They describe the moment
# of the read, so a client that echoes them back must not get them stored, and
# a history diff must not count them as an edit.
DERIVED_FILE_KEYS = ("resolved_filename", "location")


@dataclass
class DirectPart:
    """One part of a file going straight to storage: which, and where to PUT it."""

    number: int  # from 1, in order
    url: str

    def to_dict(self) -> dict[str, Any]:
        return {"number": self.number, "url": self.url}


@dataclass
class UploadedPart:
    """A part that went in: which, and the tag storage answered with."""

    number: int
    etag: str

    def to_dict(self) -> dict[str, Any]:
        return {"number": self.number, "etag": self.etag}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> UploadedPart:
        return cls(number=int(d["number"]), etag=str(d["etag"]))


@dataclass
class DirectUpload:
    """How to send a file's bytes straight to where they are kept, so they
    never pass through the civex server (an S3 bucket: presigned URLs). One
    `url` to PUT the whole file to with `headers`, or, for a big file, an
    `upload_id` and a URL per part of `part_size` bytes (the last part
    shorter); either way the uploader then tells the server it is complete
    (`ObjectStore.complete_upload`). `expires_at` is unix time: after it the
    URLs stop working and a fresh target must be asked for."""

    url: str | None
    headers: dict[str, str]
    upload_id: str | None
    part_size: int
    parts: list[DirectPart]
    expires_at: int

    @property
    def multipart(self) -> bool:
        return self.upload_id is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "headers": dict(self.headers),
            "upload_id": self.upload_id,
            "part_size": self.part_size,
            "parts": [p.to_dict() for p in self.parts],
            "expires_at": self.expires_at,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> DirectUpload:
        return cls(
            url=d.get("url"),
            headers={str(k): str(v) for k, v in (d.get("headers") or {}).items()},
            upload_id=d.get("upload_id"),
            part_size=int(d.get("part_size") or 0),
            parts=[
                DirectPart(number=int(p["number"]), url=str(p["url"]))
                for p in d.get("parts") or []
            ],
            expires_at=int(d.get("expires_at") or 0),
        )


@dataclass
class ResumedUpload:
    """A multipart direct upload picked up again (`ObjectStore.resume_upload`):
    the parts storage already holds (`held`, with their tags) and fresh URLs
    for the parts still to send (`parts`), at the part size the upload began
    with."""

    part_size: int
    parts: list[DirectPart]
    held: list[UploadedPart]
    expires_at: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_size": self.part_size,
            "parts": [p.to_dict() for p in self.parts],
            "held": [p.to_dict() for p in self.held],
            "expires_at": self.expires_at,
        }


# Volume states. "online" is the only one that accepts writes.
VOLUME_ONLINE = "online"
VOLUME_OFFLINE = "offline"  # the path isn't there (drive not plugged in)
VOLUME_WRONG_DRIVE = "wrong_drive"  # something is there, but it isn't this volume
VOLUME_READONLY = "readonly"  # reachable; marked read-only
VOLUME_RETIRED = "retired"  # reachable; no longer written to

# What a volume's configured `state` may be (the others above are worked out).
VOLUME_CONFIG_STATES = ("active", "readonly", "retired")


@dataclass(frozen=True)
class VolumeStatus:
    """Whether a volume can be used right now, and if not, why and what to do
    about it. Produced only by `VolumeAwareFileObjectStore.volume_status()`."""

    state: str  # one of the VOLUME_* constants
    reason: str = ""  # what civex expected vs found; empty when online
    fix: str = ""  # plain-language next step; empty when online
    volume_id: str | None = None  # the verified identity, once the volume has one

    @property
    def reachable(self) -> bool:
        """Its objects can be read and listed."""
        return self.state in (VOLUME_ONLINE, VOLUME_READONLY, VOLUME_RETIRED)

    @property
    def writable(self) -> bool:
        return self.state == VOLUME_ONLINE


@dataclass
class RoomSummary:
    """Room for new files over every volume a write may use: on those
    connected now, and what the offline ones' allocations leave. An offline
    volume without an allocation is in `offline_unknown`: its room can't be
    known until it is connected."""

    connected_bytes: int = 0
    offline_bytes: int = 0
    offline: list[str] = field(default_factory=list)  # offline volumes' labels
    offline_unknown: list[str] = field(default_factory=list)

    @property
    def with_offline_bytes(self) -> int:
        return self.connected_bytes + self.offline_bytes


@dataclass
class DirectoryEntry:
    name: str
    path: str


@dataclass
class StorageLocation:
    """A place to start browsing from: the project, home, or a mounted drive."""

    label: str
    path: str
    kind: str  # "project" | "home" | "drive"
    free_bytes: int | None = None
    total_bytes: int | None = None
    network: bool = False
    source: str | None = None  # where a network drive really lives (host:/share)


@dataclass
class DirectoryListing:
    path: str
    parent: str | None  # None at the top of the filesystem
    entries: list[DirectoryEntry]  # folders only
    truncated: bool
    locations: list[StorageLocation]
    hint: str | None = None  # why a drive might be missing, where it's known


@dataclass
class PathInspection:
    """What adding a folder as a volume would involve, decided in one place
    (`StoreService.inspect_path`) so the preview in the UI and the real
    `add_volume` can't disagree. `problems` block the add; `warnings` don't."""

    path: str
    exists: bool
    is_dir: bool
    writable: bool
    will_create: bool
    inside_project: bool
    same_disk_as_project: bool | None
    free_bytes: int | None
    total_bytes: int | None
    existing_volume: str | None  # a configured volume already at this path
    marker_volume: str | None  # configured volume whose drive this is
    has_civex_data: bool
    problems: list[str]
    warnings: list[str]
    is_network: bool = False


@dataclass
class FileCopy:
    """One place a file's content is (or is recorded to be)."""

    volume: str
    path: str  # where the object is, or would be, on that volume
    present: bool | None  # None: recorded there, but the volume can't be checked now
    state: str  # the volume's state (VOLUME_*)
    network: bool = False
    records: int = 0  # live records whose file is this copy


@dataclass
class CollectionUse:
    id: str
    name: str | None  # None if the collection no longer exists
    records: int


@dataclass
class RecordUse:
    """A live record that uses a file, named as the UI names it, with the
    records above it (outermost first)."""

    id: str
    name: str
    collection: str | None
    trail: list[str]


@dataclass
class FileInfo:
    """Where a file's content is stored and what uses it."""

    sha256: str
    size: int | None
    copies: list[FileCopy]
    records: int  # live records that use it
    jobs: int  # workflow runs that took it as an input
    collections: list[CollectionUse]
    # The live records that use it, named (at most RECORD_USES_SHOWN).
    uses: list[RecordUse] = field(default_factory=list)
    # Deleted records that still reference it: they keep it while they can be
    # restored, but don't count as using it until they are.
    deleted_records: int = 0
    # The releases that keep it (by name): it stays while any of them does,
    # and yanking them gives it up.
    releases: list[str] = field(default_factory=list)


@dataclass
class CollectionVolumeShare:
    """How much of a collection's data one volume holds."""

    volume: str
    files: int
    bytes: int
    shared_files: int  # of those, files another collection uses too
    shared_bytes: int = 0  # and their size
    state: str = "online"  # the volume's state now (see VolumeStatus)
    available: bool = True


@dataclass
class CollectionStorage:
    """Where a collection's files are: one share per volume that holds any."""

    collection_id: str
    files: int  # distinct files the collection's records use
    bytes: int  # of those the catalog has a size for
    volumes: list[CollectionVolumeShare]
    unlocated_files: int  # used by records but not in the catalog on any volume
    # Where those are: "server" (the project follows one: only there) or
    # "missing" (nowhere this project can get them from).
    unlocated_place: str = "missing"


@dataclass
class VolumeSurplus:
    """Files on a volume that no collection uses."""

    unused_files: int = 0  # nothing at all uses them (garbage collection can reclaim)
    unused_bytes: int = 0
    history_files: int = 0  # only workflow run history uses them
    history_bytes: int = 0
    # Copies the records of more than one collection point at: each collection
    # counts them, so its share overlaps another's by these.
    shared_files: int = 0
    shared_bytes: int = 0


@dataclass
class StoredObjectInfo:
    """One object on disk in the content-addressed store, as seen by GC --
    not what a FileRef claims to point at, but what's actually there."""

    sha256: str
    volume: str
    size: int
    mtime: float  # unix timestamp; objects are write-once, so this is effectively creation time

    def to_dict(self) -> dict[str, Any]:
        return {
            "sha256": self.sha256,
            "volume": self.volume,
            "size": self.size,
            "mtime": self.mtime,
        }


@dataclass
class GCReport:
    """Result of a GCService.run() pass over the object store."""

    dry_run: bool
    grace_days: int
    scanned: int  # total objects found in the store
    referenced: int  # distinct sha256 reachable from a live root
    protected_by_grace: int  # unreferenced but younger than the grace period
    deleted: list[StoredObjectInfo]  # collected (or, if dry_run, collectible)
    stale_scratch_removed: int = 0  # abandoned put_stream() .part files reclaimed
    # Sources that failed to read while collecting references (e.g. a
    # corrupt JSON row). Non-empty means the reference set may be
    # incomplete, so run() refuses to delete anything this pass regardless
    # of the dry_run flag it was called with -- see GCService.run().
    errors: list[str] = field(default_factory=list)
    # The one volume this pass was limited to, or None for the whole store.
    volume: str | None = None

    @property
    def deleted_count(self) -> int:
        return len(self.deleted)

    @property
    def deleted_bytes(self) -> int:
        return sum(o.size for o in self.deleted)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "grace_days": self.grace_days,
            "scanned": self.scanned,
            "referenced": self.referenced,
            "protected_by_grace": self.protected_by_grace,
            "deleted_count": self.deleted_count,
            "deleted_bytes": self.deleted_bytes,
            "deleted": [o.to_dict() for o in self.deleted],
            "stale_scratch_removed": self.stale_scratch_removed,
            "errors": self.errors,
            "volume": self.volume,
        }


#: The most locations `RecordService.points` answers with at once.
POINTS_DEFAULT_LIMIT = 10_000
POINTS_MAX_LIMIT = 50_000


@dataclass
class RecordPoint:
    """One record's location, for a map: its id, its name as every list shows
    it, and the geometry (GeoJSON, WGS84) of the field asked for, which may be
    held by a record above it."""

    id: uuid.UUID
    name: str | None
    geometry: dict[str, Any]


@dataclass
class RecordPoints:
    """The locations of the records a query lists (`RecordService.points`):
    those with a value in `field` (of `schema`, the kind listed or one above
    it), oldest first, at most `limit`; `total` counts every record with one
    and `truncated` says some were left out."""

    schema: str
    field: str
    points: list[RecordPoint]
    total: int
    limit: int

    @property
    def truncated(self) -> bool:
        return self.total > len(self.points)


@dataclass
class FormulaPreviewDTO:
    """What a formula would give, without saving it (`RecordService.
    preview_formula`): the value, or why it can't be worked out for that
    record (`error`), or why the formula itself can't be saved (`problem`)."""

    value: Any = None
    error: str | None = None
    problem: str | None = None
    #: The result type it gives (worked out when none was given).
    result: str | None = None
    #: The record it was worked out for, if any.
    record_id: uuid.UUID | None = None
    record_name: str | None = None


@dataclass
class RecordDTO:
    id: uuid.UUID
    dataset_id: uuid.UUID
    schema_id: uuid.UUID
    schema_name: str  # denormalised for display
    parent_record_id: uuid.UUID | None  # set for child-schema records
    data: dict[str, Any]  # field_name → coerced value or FileRef.to_dict()
    created_at: datetime
    updated_at: datetime
    natural_name: str | None = (
        None  # first meaningful field value; computed by RecordService
    )
    # Soft-delete marker; None means live. See RecordRepository.delete/restore.
    deleted_at: datetime | None = None
    # id -> that target's natural_name, for every reference/reference_list
    # value on this record. Response-only, like schema_name -- computed by
    # RecordService._attach_reference_labels, never stored or round-tripped.
    reference_labels: dict[str, str | None] | None = None
    # Response-only, like reference_labels: the name of the collection this
    # record lives in, and -- only for reference targets living in a
    # *different* collection (a global one) -- target id -> that collection's
    # name, so a client can mark where a reference comes from.
    dataset_name: str | None = None
    reference_collections: dict[str, str] | None = None
    # Response-only, like reference_labels: live child counts per child schema
    # name, and the requested columns the record's own data can't answer
    # (inherited fields, `ref.field` joins). See RecordService.query_records.
    # Formula fields (worked out when read, never stored) are in `derived`
    # too; `formula_errors` says why one is blank when it can't be worked out.
    child_counts: dict[str, int] | None = None
    derived: dict[str, Any] | None = None
    formula_errors: dict[str, str] | None = None
    # Response-only: values this record still holds for fields that have been
    # deleted from its schema, each with when it was deleted and the schema to
    # restore it on. Nothing in `data` is lost; a restore brings them back.
    deleted_fields: list[dict[str, Any]] | None = None
    # Response-only: how many of its threads of notes are not yet resolved,
    # and the first line of the latest of them (`civex.domain.notes`).
    open_notes: int | None = None
    latest_note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        # schema_name excluded — denormalized display field, not stored on the entity
        return {
            "id": str(self.id),
            "dataset_id": str(self.dataset_id),
            "schema_id": str(self.schema_id),
            "parent_record_id": str(self.parent_record_id)
            if self.parent_record_id
            else None,
            "data": self.data,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RecordDTO:
        return cls(
            id=uuid.UUID(d["id"]),
            dataset_id=uuid.UUID(d["dataset_id"]),
            schema_id=uuid.UUID(d["schema_id"]),
            schema_name="",
            parent_record_id=uuid.UUID(d["parent_record_id"])
            if d.get("parent_record_id")
            else None,
            data=d.get("data") or {},
            created_at=datetime.fromisoformat(d["created_at"]),
            updated_at=datetime.fromisoformat(d["updated_at"]),
            deleted_at=_parse_dt(d.get("deleted_at")),
        )


@dataclass
class NoteDTO:
    """A note left on a record (`civex.domain.notes`). `thread_id` is the
    note it replies to (a thread's first note), None for one that starts a
    thread; `replies` (response-only, never in a snapshot) are a thread's
    replies, oldest first, filled in by `NoteService.notes`."""

    id: uuid.UUID
    record_id: uuid.UUID
    body: str
    author: str | None
    created_at: datetime
    edited_at: datetime | None = None
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    deleted_at: datetime | None = None
    thread_id: uuid.UUID | None = None
    replies: list[NoteDTO] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        def iso(v: datetime | None) -> str | None:
            return v.isoformat() if v else None

        return {
            "id": str(self.id),
            "record_id": str(self.record_id),
            "thread_id": str(self.thread_id) if self.thread_id else None,
            "body": self.body,
            "author": self.author,
            "created_at": self.created_at.isoformat(),
            "edited_at": iso(self.edited_at),
            "resolved_at": iso(self.resolved_at),
            "resolved_by": self.resolved_by,
            "deleted_at": iso(self.deleted_at),
        }


@dataclass
class ReleaseDTO:
    """A frozen, citable copy of the data (`civex.domain.release`)."""

    id: uuid.UUID
    name: str
    title: str
    content_hash: str
    bundle_sha256: str
    bundle_size: int
    created_at: datetime
    description: str | None = None
    # The project's citation, frozen when the release was made (its title
    # and description are the release's own, above): `cited` puts them
    # together.
    citation: Citation = field(default_factory=Citation)
    doi: str | None = None
    # What it covers: {} the whole project, {"collections": [names]}, or
    # {"query": RecordQuery fields}, or {"records": [ids]}.
    scope: dict[str, Any] = field(default_factory=dict)
    counts: dict[str, Any] = field(default_factory=dict)
    # The history position it was taken at: this copy's audit_log.local_seq
    # (local only: another copy's numbers mean nothing here, so it never
    # travels) and the authority's feed number on a synced project.
    local_seq: int | None = None
    feed_seq: int | None = None
    civex_version: str = ""
    created_by: str | None = None
    updated_at: datetime | None = None
    withdrawn_at: datetime | None = None
    withdrawn_by: str | None = None
    withdrawn_reason: str | None = None
    # Yanked: its data given up for good; what is left is this tombstone.
    yanked_at: datetime | None = None
    yanked_by: str | None = None
    yanked_reason: str | None = None
    # None while held back unpublished (it can still be discarded).
    published_at: datetime | None = None
    # The views it offers (`domain.release_views`): what every download and
    # deposit of it gives. Not part of its content.
    views: list[str] = field(default_factory=lambda: list(DEFAULT_VIEWS))
    # Whether kinds' and fields' descriptions and terms go with every view.
    descriptions: bool = True
    # The workflow files it holds (`deposit.code_listing`: `hash`, `files`),
    # None when it holds none; and who looked at them (`by`, `at`, `hash`).
    code: dict[str, Any] | None = None
    code_confirmed: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        def iso(v: datetime | None) -> str | None:
            return v.isoformat() if v else None

        out: dict[str, Any] = {
            "id": str(self.id),
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "citation": self.citation.frozen(),
            "doi": self.doi,
            "scope": self.scope,
            "content_hash": self.content_hash,
            "bundle_sha256": self.bundle_sha256,
            "bundle_size": self.bundle_size,
            "counts": self.counts,
            "feed_seq": self.feed_seq,
            "civex_version": self.civex_version,
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by,
            "updated_at": iso(self.updated_at),
            "withdrawn_at": iso(self.withdrawn_at),
            "withdrawn_by": self.withdrawn_by,
            "withdrawn_reason": self.withdrawn_reason,
            "published_at": iso(self.published_at),
            "yanked_at": iso(self.yanked_at),
            "yanked_by": self.yanked_by,
            "yanked_reason": self.yanked_reason,
            "views": list(self.views),
            "descriptions": self.descriptions,
            "code": self.code,
            "code_confirmed": self.code_confirmed,
        }
        if self.local_seq is not None:
            out["local_seq"] = self.local_seq
        return out

    @property
    def cited(self) -> Citation:
        """The whole citation: the frozen copy with the release's title and
        description."""
        whole = Citation.from_dict(self.citation.frozen())
        whole.title, whole.description = self.title, self.description
        return whole


@dataclass
class ReleaseCaptureDTO:
    """What a release asked for now will hold, taken as it is
    (`ReleaseService.capture`): make the release from it later with
    `create(capture=id)` and it is the data as it was at `created_at`."""

    id: uuid.UUID
    created_at: datetime
    scope: dict[str, Any] = field(default_factory=dict)
    records: int = 0
    created_by: str | None = None
    # Where history was when it was taken (as `ReleaseDTO`).
    local_seq: int | None = None
    feed_seq: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "created_at": self.created_at.isoformat(),
            "created_by": self.created_by,
            "scope": self.scope,
            "records": self.records,
            "feed_seq": self.feed_seq,
        }


@dataclass
class ReferrerGroupDTO:
    """How many live records of one schema, in one collection, reference a
    record through one field -- one row of a record's "Referenced by"."""

    dataset_id: uuid.UUID
    dataset_name: str
    schema_name: str  # the referrers' schema, which owns the field
    field_name: str
    dtype: str  # "reference" | "reference_list"
    count: int


@dataclass
class AuditLogDTO:
    id: uuid.UUID
    action: str  # "create" | "update" | "delete" | "restore" | "purge"
    entity_type: str  # "record" | "schema" | "field" | "dataset" | "view"
    entity_id: uuid.UUID
    old_data: dict[str, Any] | None
    new_data: dict[str, Any] | None
    timestamp: datetime
    # Response-only, like RecordDTO.reference_labels: what the entry changed, as
    # `audit_diff.Change.to_dict()` rows, worked out by AuditService on a read.
    # Never stored.
    changes: list[dict[str, Any]] = field(default_factory=list)
    # Response-only, like `changes`: where the thing this entry is about is now
    # -- {kind, status: live|deleted|gone, name, collection, deleted_at} -- so a
    # lost record can be told from one that was edited, deleted or purged.
    now: dict[str, Any] | None = None
    # Who made the change, as the machine that made it reported it (the name
    # chosen in the project, else the OS user). None for entries from before
    # this was recorded.
    actor: str | None = None
    # The device a synced change came through, as the authority stamped it
    # from the device's token (None: made on the authority, not synced yet, or
    # synced before this was kept).
    device: str | None = None
    # How the change is stored (`AuditLog.format`): 1 = whole `old_data` and
    # `new_data`; 2 = `delta` (only what changed) with `new_data` the thing's
    # identity; 4 (`audit_diff.THINNED`) = values dropped by retention, only the
    # identity left in `new_data`; 5 (`SLIM`) = a record's delete, its identity
    # in `old_data` and its values in the record's row. Read the two sides with
    # `audit_diff.entry_snapshots`.
    delta: dict[str, Any] | None = None
    format: int = 1
    # Response-only, like `changes`: what became of this change when it was sent
    # to the authority, if it did not go in as made -- `SyncConflictDTO.to_dict()`
    # rows (clashes, a refusal, an edit against a delete), open or settled. Never
    # stored, and never in a sync bundle.
    sync: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": str(self.entity_id),
            "old_data": self.old_data,
            "new_data": self.new_data,
            "timestamp": self.timestamp.isoformat(),
            **({"delta": self.delta, "format": self.format} if self.delta else {}),
            # A thinned entry or a slim delete says so, or a copy would read its
            # identity as values.
            **({"format": self.format} if self.format in (4, 5) else {}),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> AuditLogDTO:
        return cls(
            id=uuid.UUID(d["id"]),
            action=d["action"],
            entity_type=d["entity_type"],
            entity_id=uuid.UUID(d["entity_id"]),
            old_data=d.get("old_data"),
            new_data=d.get("new_data"),
            timestamp=datetime.fromisoformat(d["timestamp"]),
            delta=d.get("delta"),
            format=int(d.get("format") or 1),
        )


@dataclass
class BlockerDTO:
    """The deleted thing standing between a record and being restored: its
    collection, its schema, or the nearest-to-the-top deleted record above it.
    Restoring this one first is what unblocks the other."""

    kind: str  # "collection" | "schema" | "record"
    id: uuid.UUID
    name: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "id": str(self.id), "name": self.name}


@dataclass
class RestoreConflictDTO:
    """Why a deleted record can't come back although nothing above it is
    deleted: while it was gone, another record took the values of a uniqueness
    key (`fields`). Resolving it means changing or deleting `existing_id`, or
    leaving this one deleted."""

    record_id: (
        uuid.UUID
    )  # the record that can't come back (may be below the one asked for)
    record_name: str
    existing_id: str
    existing_name: str
    fields: list[str]

    @property
    def message(self) -> str:
        names = (
            self.fields[0]
            if len(self.fields) == 1
            else ", ".join(self.fields[:-1]) + " and " + self.fields[-1]
        )
        return (
            f"'{self.record_name}' can't come back: '{self.existing_name}' now has "
            f"the same {names}, and these must be unique. Change or delete "
            f"'{self.existing_name}' first, or leave this one deleted."
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": str(self.record_id),
            "record_name": self.record_name,
            "existing_id": self.existing_id,
            "existing_name": self.existing_name,
            "fields": self.fields,
            "message": self.message,
        }


@dataclass
class RestorePlanDTO:
    """What restoring something from Recently Deleted would do, worked out
    without doing it: whether it can be done, what is in the way, and what
    comes back. `records` counts the records restored, the record itself
    included when it is one; only what was deleted *with* it comes back, never
    something deleted on its own earlier."""

    kind: str  # "record" | "collection" | "schema" | "field"
    id: uuid.UUID
    name: str
    records: int
    blocked_by: BlockerDTO | None = None
    # Where a restored record will be (its collection), for saying so.
    collection: str | None = None
    collection_id: uuid.UUID | None = None
    # For a field: the schema it belongs to.
    schema_name: str | None = None
    # When it was deleted, for saying so.
    deleted_at: datetime | None = None
    # Why it can't come back when no deleted thing above it is the cause (a
    # field whose name has since been taken). Restoring something else won't
    # help, so there is no `blocked_by`.
    reason: str | None = None
    # For a record held back only by deleted records above it: how many of them
    # (each would come back by itself, not with what was deleted alongside it).
    # Restoring just this record then brings back `parents_needed + 1`.
    parents_needed: int | None = None
    # A live record has taken the unique values of one that would come back.
    conflict: RestoreConflictDTO | None = None

    @property
    def can_restore(self) -> bool:
        return self.blocked_by is None and self.reason is None and self.conflict is None

    @property
    def blocked_message(self) -> str | None:
        """Why it can't be restored, in plain words; None when it can."""
        return self.held_back_message or (
            self.conflict.message if self.conflict else None
        )

    @property
    def held_back_message(self) -> str | None:
        """Why it is held back by something deleted (or a taken field name),
        as opposed to a clash of unique values (`conflict`), which restoring
        less (`only_this`) can sidestep."""
        if self.reason:
            return self.reason
        b = self.blocked_by
        if b is None:
            return None
        where = {
            "collection": "is in the collection",
            "schema": "is a field of the schema"
            if self.kind == "field"
            else "is typed by the schema",
            "record": "is under the record",
        }[b.kind]
        return (
            f"'{self.name}' {where} '{b.name}', which is deleted. Restore that first."
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "id": str(self.id),
            "name": self.name,
            "records": self.records,
            "blocked_by": self.blocked_by.to_dict() if self.blocked_by else None,
            "collection": self.collection,
            "collection_id": str(self.collection_id) if self.collection_id else None,
            "schema_name": self.schema_name,
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
            "parents_needed": self.parents_needed,
            "blocked": self.blocked_message,
            "conflict": self.conflict.to_dict() if self.conflict else None,
            "can_restore": self.can_restore,
        }


@dataclass
class RetentionCutoffs:
    """Delete what is older than these instants; None leaves that kind alone."""

    deleted_before: datetime | None = None  # things deleted before this, for good
    audit_before: datetime | None = None  # change history before this
    runs_before: datetime | None = None  # finished workflow runs before this
    values_before: datetime | None = None  # the values of record changes before this


@dataclass
class RetentionReportDTO:
    """What a retention clean-up removed, or with `dry_run` would remove."""

    dry_run: bool
    deleted_records: int = 0
    deleted_collections: int = 0
    deleted_schemas: int = 0
    # Things that could not be deleted for good, with why.
    skipped: list[str] = field(default_factory=list)
    audit_entries: int = 0
    audit_batches: int = 0
    # Older history kept anyway: about something that can still be restored, or
    # not yet pushed to the remote.
    audit_kept_restorable: int = 0
    audit_kept_unsynced: int = 0
    # Kept however old: each thing's creation and latest entry.
    audit_kept_first_and_last: int = 0
    runs: int = 0
    run_steps: int = 0
    # Record changes whose values were dropped (who, what and when kept).
    values_thinned: int = 0

    @property
    def anything(self) -> bool:
        return bool(
            self.deleted_records
            or self.deleted_collections
            or self.deleted_schemas
            or self.audit_entries
            or self.runs
            or self.values_thinned
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "deleted_records": self.deleted_records,
            "deleted_collections": self.deleted_collections,
            "deleted_schemas": self.deleted_schemas,
            "skipped": self.skipped,
            "audit_entries": self.audit_entries,
            "audit_batches": self.audit_batches,
            "audit_kept_restorable": self.audit_kept_restorable,
            "audit_kept_unsynced": self.audit_kept_unsynced,
            "audit_kept_first_and_last": self.audit_kept_first_and_last,
            "runs": self.runs,
            "run_steps": self.run_steps,
            "values_thinned": self.values_thinned,
            "anything": self.anything,
        }


class RestoreRow(NamedTuple):
    """The few columns of a record that deciding a restore needs: no values,
    so a bulk delete of tens of thousands is a few megabytes, not the data."""

    id: uuid.UUID
    parent_record_id: uuid.UUID | None
    dataset_id: uuid.UUID
    schema_id: uuid.UUID
    deleted_at: datetime | None


@dataclass
class RestoreSetDTO:
    """Which of a set of deleted records can come back, worked out for the whole
    set at once, however big it is (a bulk delete can be tens of thousands, so
    nothing here is a query per record, and nothing is dropped for size)."""

    # Every record that would be live afterwards, parents before what sits
    # under them: the chosen ones that can come back and what was deleted with
    # each, counting each once.
    coming: list[uuid.UUID] = field(default_factory=list)
    # How many of the chosen records are among them.
    restored: int = 0
    # Chosen records left deleted: something above them is deleted and is not
    # coming back, or their unique values were taken meanwhile.
    blocked: list[uuid.UUID] = field(default_factory=list)
    # What `coming` is, by record (the columns the history entries are made of).
    rows: dict[uuid.UUID, RestoreRow] = field(default_factory=dict)
    # Asked for, but not deleted: already live, or gone altogether.
    absent: list[uuid.UUID] = field(default_factory=list)


@dataclass
class RecordChangesDTO:
    """A set of changes to records, of any size: what one bulk action did or
    what undoing one does. Bulk delete, bulk edit, restore and the undo of any
    of them are all this, applied by `RecordService.apply_changes`."""

    delete: list[uuid.UUID] = field(default_factory=list)
    restore: list[uuid.UUID] = field(default_factory=list)
    # record -> field name -> new value (None clears the field)
    update: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict)
    # Undoing a workflow run: {job_id, workflow, undo: True}. The runs the
    # updates start say it started them, and the undone workflow is not
    # started again by its own undo.
    cause: dict[str, Any] | None = None


@dataclass
class RecordChangesResultDTO:
    deleted: int = 0  # records deleted in their own right
    restored: int = 0  # records restored in their own right
    came_back: int = 0  # records live again in all, with what went with them
    updated: int = 0  # records whose fields were changed
    runs: int = 0  # workflow runs queued by the updates
    # What was not applied and why, at most the first few (the count is exact).
    left: dict[uuid.UUID, str] = field(default_factory=dict)
    left_count: int = 0
    deleted_asked: int = 0  # of the records asked to delete, those live
    unchanged: int = 0  # asked, but already as wanted (restored, or deleted)


@dataclass
class RecordMovePlanDTO:
    """What moving some records to a collection would do, worked out without
    doing it. A record moves with everything beneath it and keeps its id; its
    files stay where they are stored."""

    collection: str  # where they would go
    collection_id: uuid.UUID
    parent_id: uuid.UUID | None  # the record they would sit inside, if any
    parent_name: str | None
    roots: int  # chosen records that would move
    records: int  # with everything beneath them
    skipped: int  # chosen records already where they would go
    sources: list[str]  # the collections they would leave
    problems: list[str]  # why it can't be done, in plain words; empty when it can

    @property
    def can_move(self) -> bool:
        return not self.problems and self.records > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "collection": self.collection,
            "collection_id": str(self.collection_id),
            "parent_id": str(self.parent_id) if self.parent_id else None,
            "parent_name": self.parent_name,
            "roots": self.roots,
            "records": self.records,
            "skipped": self.skipped,
            "sources": self.sources,
            "problems": self.problems,
            "can_move": self.can_move,
        }


@dataclass
class RecordMoveResultDTO:
    roots: int  # chosen records moved
    records: int  # records moved in all, with everything beneath them
    collection: str


@dataclass
class BulkEditSkipDTO:
    """A chosen record a bulk edit leaves as it is, and why, in plain words."""

    record_id: uuid.UUID
    name: str | None  # the record's natural name
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": str(self.record_id),
            "name": self.name,
            "reason": self.reason,
        }


@dataclass
class MissingFileGroupDTO:
    """Records of one kind in one collection whose one field cites files nothing
    can supply: how many records and how many distinct files."""

    collection: str | None
    schema: str
    field: str
    records: int = 0
    files: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "collection": self.collection,
            "schema": self.schema,
            "field": self.field,
            "records": self.records,
            "files": self.files,
        }


@dataclass
class MissingFilesRemovalDTO:
    """What taking files out of the records citing them did (or, planned, would
    do): records changed, the groups they fall in, and records left as they are
    with the reason (a required field that would be left empty)."""

    changed: int = 0
    groups: list[MissingFileGroupDTO] = field(default_factory=list)
    skipped: list[BulkEditSkipDTO] = field(default_factory=list)
    skipped_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "changed": self.changed,
            "groups": [g.to_dict() for g in self.groups],
            "skipped": [s.to_dict() for s in self.skipped],
            "skipped_count": self.skipped_count,
        }


@dataclass
class RecordBulkEditPlanDTO:
    """What setting (or clearing) some fields on many records would do,
    worked out without doing it. A record takes every change or none: one
    that can't (no such field of its own, a value its field won't take, a
    uniqueness key taken) is skipped and named, and the rest go ahead."""

    fields: list[str]  # the fields being set or cleared
    records: int  # chosen (live) records
    changing: int  # would change
    unchanged: int  # already hold every value
    skipped: int  # can't take the change, exactly counted
    skipped_records: list[BulkEditSkipDTO]  # the first MAX_REPORTED of them
    runs: int  # workflow runs the edit would queue
    workflows: list[str]  # which workflows those are
    automation_paused: bool  # so no runs would start

    @property
    def can_apply(self) -> bool:
        return self.changing > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "fields": self.fields,
            "records": self.records,
            "changing": self.changing,
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "skipped_records": [s.to_dict() for s in self.skipped_records],
            "runs": self.runs,
            "workflows": self.workflows,
            "automation_paused": self.automation_paused,
            "can_apply": self.can_apply,
        }


@dataclass
class RecordBulkEditResultDTO:
    changed: int  # records changed
    unchanged: int  # already held every value
    skipped: int  # left as they were, exactly counted
    skipped_records: list[BulkEditSkipDTO]  # the first MAX_REPORTED of them
    runs: int  # workflow runs queued

    def to_dict(self) -> dict[str, Any]:
        return {
            "changed": self.changed,
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "skipped_records": [s.to_dict() for s in self.skipped_records],
            "runs": self.runs,
        }


@dataclass
class RestoreSetResultDTO:
    restored: int  # records restored in their own right
    came_back: int  # records live again in all, with what went with them
    left: list[str]  # chosen records still held back, as ids
    # asked for, but not deleted (already live, or gone altogether), as ids
    absent: list[str] = field(default_factory=list)


@dataclass
class RestoreAllPlanDTO:
    """What restoring every deleted thing a history filter matches would do,
    worked out without doing it."""

    collections: int  # deleted collections matched
    schemas: int  # deleted schemas matched
    records: int  # deleted records matched, each deleted in its own right
    restores: int  # records that would come back in all, with what went with them
    blocked: int  # matched, but something above is deleted and not in the set
    fields: int = 0  # deleted fields matched
    # Ask to restore with this and what was found here is not searched for again
    # (while history has not moved); None when it was too big to keep.
    key: str | None = None

    @property
    def things(self) -> int:
        return self.collections + self.schemas + self.fields + self.records

    def to_dict(self) -> dict[str, Any]:
        return {
            "collections": self.collections,
            "schemas": self.schemas,
            "fields": self.fields,
            "records": self.records,
            "restores": self.restores,
            "blocked": self.blocked,
            "things": self.things,
            "key": self.key,
        }


@dataclass
class RestoreAllResultDTO:
    restored: int  # things brought back
    records: int  # records that came back in all
    blocked: int  # left deleted: something above them is deleted and not in the set

    def to_dict(self) -> dict[str, Any]:
        return {
            "restored": self.restored,
            "records": self.records,
            "blocked": self.blocked,
        }


# What reverting one field of an entry would do. See AuditService.plan_revert.
REVERT_APPLY = "apply"  # the field still holds what the entry left; safe to put back
REVERT_CONFLICT = "conflict"  # edited since the entry; put back only when forced
REVERT_SAME = "same"  # already holds the older value; nothing to do
REVERT_SKIPPED = "skipped"  # can't be put back (`reason` says why)


@dataclass
class RevertFieldDTO:
    field: str
    label: str | None
    dtype: str | None
    current: Any  # what the record holds now
    target: Any  # what reverting would put back
    status: str  # REVERT_*
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "label": self.label,
            "dtype": self.dtype,
            "current": self.current,
            "target": self.target,
            "status": self.status,
            "reason": self.reason,
        }


@dataclass
class RevertPlanDTO:
    """What undoing an audit entry would do, worked out without doing it.

    `kind`: "update" puts fields back, "restore" brings a deleted record back
    (undoing a delete), "delete" removes a record (undoing a create).
    `blocked` is why nothing can be undone at all, else None."""

    audit_id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    kind: str | None
    fields: list[RevertFieldDTO] = field(default_factory=list)
    blocked: str | None = None
    # What to restore first, when that is why `blocked` is set.
    blocker: BlockerDTO | None = None

    @property
    def can_apply(self) -> bool:
        if self.blocked:
            return False
        if self.kind != "update":
            return True
        return any(f.status in (REVERT_APPLY, REVERT_CONFLICT) for f in self.fields)

    @property
    def has_conflicts(self) -> bool:
        return any(f.status == REVERT_CONFLICT for f in self.fields)

    def to_dict(self) -> dict[str, Any]:
        return {
            "audit_id": str(self.audit_id),
            "entity_type": self.entity_type,
            "entity_id": str(self.entity_id),
            "kind": self.kind,
            "fields": [f.to_dict() for f in self.fields],
            "blocked": self.blocked,
            "blocker": self.blocker.to_dict() if self.blocker else None,
            "can_apply": self.can_apply,
            "has_conflicts": self.has_conflicts,
        }


@dataclass
class BatchRevertDTO:
    """Undoing every change of one bulk edit, each by the one-entry revert
    rule (`AuditService.plan_revert`): planned (`applied` is how many would
    be undone) or done. A change that can't be undone is left and counted in
    `left`, the first few with why in `reasons`."""

    batch_id: uuid.UUID
    entries: int = 0
    applied: int = 0
    # Undone (or would be) only with `force`: a field was edited since.
    conflicts: int = 0
    # Nothing to do: every field already as it was.
    same: int = 0
    left: int = 0
    reasons: list[dict[str, str]] = field(default_factory=list)
    # Distinct records the changes are about, and the fields put back (or that
    # would be).
    records: int = 0
    fields: int = 0
    # Rolling back to a point: the changes that are not to records (and so not
    # undone), counted as `kind`, `action`, `count`.
    not_undone: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": str(self.batch_id),
            "entries": self.entries,
            "applied": self.applied,
            "conflicts": self.conflicts,
            "same": self.same,
            "left": self.left,
            "reasons": self.reasons,
            "records": self.records,
            "fields": self.fields,
            "not_undone": self.not_undone,
        }


@dataclass
class RevertResultDTO:
    audit_id: uuid.UUID
    entity_id: uuid.UUID
    kind: str
    applied: list[str] = field(default_factory=list)  # field names put back

    def to_dict(self) -> dict[str, Any]:
        return {
            "audit_id": str(self.audit_id),
            "entity_id": str(self.entity_id),
            "kind": self.kind,
            "applied": self.applied,
        }


@dataclass
class AuditBatchDTO:
    """What a bulk operation was, for the one event it shows as in history."""

    id: uuid.UUID
    kind: str  # "import" | "delete" | "restore" | "purge" | "workflow"
    label: str | None  # a workflow's name, an import's file; else None
    ref: str | None  # what started it, to link to (a workflow run's id)
    created_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "kind": self.kind,
            "label": self.label,
            "ref": self.ref,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class AuditEventDTO:
    """One line of history: a single change, or a whole batch of them. A batch
    reports how many matching changes it holds and of what (`parts`), not the
    changes themselves; those are paged separately."""

    id: uuid.UUID  # the entry's id, or the batch's
    timestamp: datetime  # the latest change in it
    count: int  # changes in it that match the filters
    entry: AuditLogDTO | None = None
    batch: AuditBatchDTO | None = None
    parts: list[dict[str, Any]] = field(
        default_factory=list
    )  # {entity_type, action, count}
    # Who made it: the entry's actor, or for a batch the one its changes were
    # made by. None when it was not recorded.
    actor: str | None = None
    # The device it came through, when synced (see AuditLogDTO.device).
    device: str | None = None
    # Deletes this change sent that the authority found already made by another
    # change: `{count, by, own, own_devices}` (who made those). They are left out of `count` and
    # `parts`: the authority's history says whose they were.
    already_done: dict[str, Any] | None = None


@dataclass
class ErrorEnvelope:
    """How a failed workflow step is recorded: a built-in raising and a `run:`
    command exiting non-zero arrive here in the same shape.

    `step` is added by the executor, which knows which step id was running: a
    job error that doesn't say which step failed is close to useless in a
    multi-step workflow.
    """

    kind: str
    message: str
    retryable: bool = False
    step: str | None = None

    @classmethod
    def from_exception(
        cls, exc: BaseException, step: str | None = None
    ) -> "ErrorEnvelope":
        """Classify any exception. Anything that doesn't declare a `kind`
        (a bare ValueError from a built-in, say) is an unclassified crash:
        reported as such, and never as retryable, because there's no basis
        to guess and guessing wrong re-runs a permanently broken step."""
        return cls(
            kind=getattr(exc, "kind", None) or "step_error",
            message=str(exc) or exc.__class__.__name__,
            retryable=bool(getattr(exc, "retryable", False)),
            step=step,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "message": self.message,
            "retryable": self.retryable,
            "step": self.step,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ErrorEnvelope":
        return cls(
            kind=raw.get("kind", "step_error"),
            message=raw.get("message", ""),
            retryable=bool(raw.get("retryable", False)),
            step=raw.get("step"),
        )


@dataclass
class StepExecution:
    """One step's resolved inputs/outputs/timing/outcome from a single
    `executor.run()` pass (CIVEX-117). Persisted as a list of these (via
    `to_dict()`) on the `step_executions` table, one row per step
    (CIVEX-170) -- `WorkflowJobDTO.step_executions` reassembles that back
    into this same list-of-dicts shape.

    `outputs` is None for a step that raised (there's nothing to report) or
    was skipped by a falsy `if:` (its plugin never ran). `error` is the same
    human-readable message form `ErrorEnvelope.message` uses, not the full
    envelope -- the failing step already names itself via `step_id`.

    `depends_on` is the dependency edges of this run
    (`executor.dependencies`) -- the step ids (not virtual ones like
    `__input__`) this step's `inputs`/`if` reference. It reflects the
    dependencies actually used by this run rather than requiring a separate
    fetch/parse of the workflow's YAML to draw a DAG of it.
    """

    step_id: str
    plugin: str
    status: str  # success | failed | skipped
    inputs: dict[str, Any]
    outputs: dict[str, Any] | None
    duration_seconds: float
    error: str | None = None
    depends_on: list[str] = field(default_factory=list)
    # What the result came from beside its ports: the task's hash, what it
    # looked up, and where its time went (`executor._provenance`).
    provenance: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "plugin": self.plugin,
            "status": self.status,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "duration_seconds": self.duration_seconds,
            "error": self.error,
            "depends_on": self.depends_on,
            "provenance": self.provenance,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "StepExecution":
        return cls(
            step_id=raw["step_id"],
            plugin=raw["plugin"],
            status=raw["status"],
            inputs=raw.get("inputs") or {},
            outputs=raw.get("outputs"),
            duration_seconds=raw.get("duration_seconds", 0.0),
            error=raw.get("error"),
            depends_on=raw.get("depends_on") or [],
            provenance=raw.get("provenance"),
        )


@dataclass
class WorkflowJobDTO:
    id: uuid.UUID
    workflow_name: str
    record_id: uuid.UUID | None  # None: a run that isn't about a record
    schema_name: str  # resolved via record_id -> schemas.name, not stored (CIVEX-171)
    trigger: (
        str  # record_created | record_updated | schedule | workflow_finished | manual
    )
    status: str  # pending | running | completed | failed | cancelled | review | rejected | expired
    error: str | None  # human-readable message; == error_details["message"] when set
    error_details: dict[str, Any] | None  # ErrorEnvelope.to_dict(), when known
    log: str | None  # captured stdout/stderr from execution
    input_data: (
        dict[str, Any] | None
    )  # pre-seeded __input__ step outputs for manual+batch runs
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    depth: int = 0  # trigger chain depth; jobs enqueued at MAX_JOB_DEPTH are refused
    # Per-step execution records (CIVEX-117), backed by the `step_executions`
    # table (CIVEX-170): list of StepExecution.to_dict(), in execution order.
    # None for jobs still pending/running, or that have no steps recorded.
    step_executions: list[dict[str, Any]] | None = None
    # Records this run created or updated: [{record_id, schema_name,
    # natural_name, action}, ...] in touch order. None for jobs still
    # pending/running, or that predate this field.
    affected_records: list[dict[str, Any]] | None = None
    # What caused the run: {"changes": [{field, before, after, watched}],
    # "caused_by": {job_id, workflow} | None}. None for a run started by hand,
    # or one that predates this field.
    trigger_detail: dict[str, Any] | None = None
    # What the steps flagged: [{level: "warn" |
    # "fail", step, message, record}], in order; `warning_count` is how many are
    # warnings. A completed run with some is "completed with warnings".
    warnings: list[dict[str, Any]] = field(default_factory=list)
    warning_count: int = 0
    # How its saving went (`WorkflowJob.saving`): what it saved, what approving
    # it left out, and changes held for review. None: nothing to say.
    saving: dict[str, Any] | None = None
    # The outputs it keeps for people to download (`WorkflowJob.kept`).
    kept: list[dict[str, Any]] = field(default_factory=list)

    @property
    def outcome(self) -> str:
        """`status`, except a completed run that left warnings is
        "completed_with_warnings"."""
        if self.status == "completed" and self.warning_count:
            return "completed_with_warnings"
        return self.status

    @property
    def duration_seconds(self) -> float | None:
        """How long the run took, from its start to its end; None until it has
        both."""
        if self.started_at is None or self.finished_at is None:
            return None
        return max(0.0, (self.finished_at - self.started_at).total_seconds())

    @property
    def records_touched(self) -> int | None:
        """How many records the run created, updated or deleted; None until it
        has finished."""
        if self.affected_records is None:
            return None
        return len(self.affected_records)

    @property
    def batch_size(self) -> int:
        """How many records the run was started for: more than one only for a
        batch run."""
        return len((self.trigger_detail or {}).get("record_ids") or [None])


@dataclass
class AiUsageEventDTO:
    id: uuid.UUID
    provider: str  # "anthropic" | "openai-compat"
    model: str
    input_tokens: int
    output_tokens: int
    created_at: datetime


@dataclass
class AnalyticsFilters:
    """The one query-param contract shared by every `/analytics` endpoint
    (server/routers/analytics.py). Each endpoint documents which of these it
    actually applies -- unused fields are simply ignored rather than
    rejected, so the frontend filter bar can send the same params to every
    widget without per-widget special cases.

    `dataset`/`schema` are names (not ids), matching how every other
    endpoint in this API addresses them. `workflow_id`/`plugin_id` are the
    string identifiers used elsewhere too (WorkflowDef.name and the plugin
    registry key, e.g. "civex/table") -- neither resource has a separate
    numeric/uuid id.
    """

    start: datetime | None = None
    end: datetime | None = None
    bucket: str = "day"  # day | week | month
    dataset: str | None = None
    schema: str | None = None
    workflow_id: str | None = None
    plugin_id: str | None = None
    status: str | None = None
    trigger: str | None = None
    entity_type: str | None = None
    action: str | None = None


@dataclass
class OrphanDTO:
    """A live record that sits under a deleted one, and what it sits under
    (the deleted records directly above it, topmost first)."""

    record: RecordDTO
    above: list[RecordDTO]


@dataclass(frozen=True)
class BucketCheck:
    """Whether civex can keep files in a bucket, worked out by trying
    (`BucketService.check`): `problems` stop it being used; `warnings` don't."""

    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass(frozen=True)
class BucketStatus:
    """Where a project's files are kept (`BucketService.status`): the bucket it
    names, or None for drives; what each holds; and whether switching is
    allowed now (`can_switch`, else `blocked` says why in plain words).
    `left_on_drives` counts files recorded on drives while a bucket is set,
    which a project using a bucket can't reach."""

    bucket: str | None
    prefix: str = ""
    region: str | None = None
    endpoint: str | None = None
    profile: str | None = None
    direct: bool = True
    bucket_files: int = 0
    bucket_bytes: int = 0
    drive_files: int = 0
    drive_bytes: int = 0
    can_switch: bool = True
    blocked: str | None = None

    @property
    def left_on_drives(self) -> int:
        return self.drive_files if self.bucket else 0
