"""What services take from storage: the only names of it they import.

The object store is an interface, with two implementations (drives here, a
bucket). Each repository has one, the local (SQLAlchemy) class, so its name here
stands for that class to a type checker; at run time nothing is imported, and
no service loads the database's code."""

from __future__ import annotations


import uuid
from datetime import date, datetime
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    AsyncIterable,
    BinaryIO,
    Callable,
    ContextManager,
    Iterable,
    Iterator,
    NamedTuple,
    Protocol,
    runtime_checkable,
)

from civex.domain.dtos import (
    RoomSummary,
    DirectUpload,
    ResumedUpload,
    UploadedPart,
    FileCopy,
    FileRef,
    StoredObjectInfo,
    VolumeStatus,
)
from civex.domain.transfers import CopyResult

# ruff: noqa: F401 (the names are for the services)
if TYPE_CHECKING:
    from civex.repositories.local.audit_repo import (
        LocalAuditRepository as AuditRepository,
    )
    from civex.repositories.local.dashboard_repo import (
        LocalDashboardRepository as DashboardRepository,
    )
    from civex.repositories.local.dataset_repo import (
        LocalDatasetRepository as DatasetRepository,
    )
    from civex.repositories.local.export_definition_repo import (
        LocalExportDefinitionRepository as ExportDefinitionRepository,
    )
    from civex.repositories.local.field_index_repo import (
        LocalFieldIndexRepository as FieldIndexRepository,
    )
    from civex.repositories.local.file_ref_repo import (
        LocalFileReferenceRepository as FileReferenceRepository,
    )
    from civex.repositories.local.library_repo import (
        LocalLibraryRepository as LibraryRepository,
    )
    from civex.repositories.local.note_repo import LocalNoteRepository as NoteRepository
    from civex.repositories.local.record_repo import (
        LocalRecordRepository as RecordRepository,
    )
    from civex.repositories.local.release_repo import (
        LocalReleaseRepository as ReleaseRepository,
    )
    from civex.repositories.local.schema_repo import (
        LocalSchemaRepository as SchemaRepository,
    )
    from civex.repositories.local.sync_repo import LocalSyncRepository as SyncRepository
    from civex.repositories.local.transfer_repo import (
        LocalTransferRepository as TransferRepository,
    )
    from civex.repositories.local.view_repo import LocalViewRepository as ViewRepository
    from civex.repositories.local.job_repo import (
        LocalWorkflowJobRepository as WorkflowJobRepository,
    )
else:

    def __getattr__(name: str) -> Any:
        if name.endswith("Repository"):
            return Any
        raise AttributeError(name)


# (day, dataset_name, schema_name, count) -- see LocalRecordRepository.growth_by_period
RecordGrowthRow = tuple[date, str, str, int]


class RecordPlace(NamedTuple):
    """Where a record is (what `RecordRepository.placement_of` finds): enough
    to judge a record placed under it or pointing at it."""

    id: uuid.UUID
    dataset_id: uuid.UUID
    schema_id: uuid.UUID
    schema_name: str
    deleted_at: datetime | None


# (day, status, count) -- see LocalWorkflowJobRepository.status_counts_by_period
JobStatusRow = tuple[date, str, int]
# (bucket_start, plugin, count) -- already bucketed, see
# LocalWorkflowJobRepository.failure_counts_by_step
StepFailureRow = tuple[str, str, int]
# (day, action, entity_type, count) -- see LocalAuditRepository.event_counts_by_period
AuditEventRow = tuple[date, str, str, int]
# (trigger, count) -- see LocalWorkflowJobRepository.trigger_counts
TriggerCountRow = tuple[str, int]


@runtime_checkable
class ObjectStore(Protocol):
    """
    Content-addressed blob store: what every service that stores, reads or
    asks about a file needs. Implementations: `VolumeAwareFileObjectStore`
    (drives on this machine, which is also a `VolumeStore`) and
    `S3ObjectStore` (a bucket, one logical volume).

    Where a file is is answered in volume terms whoever keeps it (a bucket is
    one volume that is always online), so `RecordService` stamps a `location`
    on every file value the same way.
    """

    # `collection_id` is an optional placement hint: where *new* content goes.
    # Content that is already stored is reused, never copied again.
    def put(
        self, data: bytes, original_filename: str, collection_id: str | None = None
    ) -> FileRef: ...
    async def put_stream(
        self,
        chunks: AsyncIterable[bytes],
        original_filename: str,
        size_hint: int | None = None,
        collection_id: str | None = None,
    ) -> FileRef: ...
    def put_chunks(
        self,
        chunks: Iterable[bytes],
        original_filename: str,
        size_hint: int | None = None,
        collection_id: str | None = None,
        volume: str | None = None,
    ) -> FileRef: ...
    def put_path(
        self,
        path: Path,
        original_filename: str | None = None,
        collection_id: str | None = None,
        volume: str | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> FileRef:
        """`stop` is asked between chunks; when it says yes, nothing is kept
        and `CopyStopped` is raised."""
        ...

    def get(self, sha256: str) -> bytes: ...
    def open(self, sha256: str) -> BinaryIO:
        """The bytes to read from, in order, without holding them all; it can
        be read again from the start (`seek(0)`). FileNotFoundError when the
        content is nowhere here."""
        ...

    def exists(self, sha256: str) -> bool: ...
    def exists_many(self, shas: Iterable[str]) -> set[str]: ...
    def size_of(self, sha256: str) -> int | None: ...
    def delete(self, sha256: str, volume: str | None = None) -> bool: ...
    # -- where is it? (in volume terms) -----------------------------------
    def copies(self, shas: Iterable[str]) -> dict[str, list[tuple[str, int]]]: ...
    def copies_of(self, sha256: str) -> list[FileCopy]: ...
    def copies_used(
        self, record_ids: Iterable[uuid.UUID]
    ) -> dict[tuple[uuid.UUID, str], str]: ...
    def locate_volumes(self, shas: Iterable[str]) -> dict[str, str | None]: ...
    def readable_first(self, volumes: Iterable[str]) -> list[str]: ...
    def homes(self) -> dict[str, str]: ...
    def volume_names(self) -> list[str]: ...
    # A volume someone named (its key or label, any case) as its key, or
    # NotFoundError; and what a volume is called.
    def resolve_volume(self, ref: str) -> str: ...
    def volume_label(self, name: str) -> str: ...
    def volume_status(self, name: str) -> VolumeStatus: ...
    def offline_location(self, sha256: str) -> tuple[str, VolumeStatus] | None: ...
    # -- looking after it (GC) -----------------------------------------------
    def iter_objects(self) -> Iterator[StoredObjectInfo]: ...
    def reconcile_inventory(self) -> dict[str, int]: ...
    def sweep_stale_scratch(
        self, older_than_seconds: float, dry_run: bool = False
    ) -> int: ...
    def gc_lock(self) -> ContextManager[None]: ...
    def verify(
        self,
        shas: Iterable[str] | None = None,
        progress: Callable[[int], None] | None = None,
    ) -> list[str]:
        """Check copies recorded unverified against their hash (a read-back),
        or every copy of exactly `shas`: the ones that don't match are removed
        and returned. Without `shas`, nothing to do for a store that hashes
        what it writes. `progress` is told how many files have been read."""
        ...

    # -- a big file in parts through civex (`file_parts`) --------------------
    # Only a store on drives here takes them (`supports_parts`); a bucket takes
    # them straight (`upload_target`).
    supports_parts: bool

    def begin_parts(
        self,
        sha256: str,
        size: int,
        part_size: int,
        collection_id: str | None = None,
    ) -> tuple[int, list[int]]:
        """Begin or pick up receiving a file in parts: the part size in force
        and the numbers of the parts already held (so an interrupted upload
        sends only the rest)."""
        ...

    async def put_part(
        self, sha256: str, number: int, chunks: AsyncIterable[bytes]
    ) -> None: ...
    def finish_parts(
        self,
        sha256: str,
        size: int,
        original_filename: str,
        collection_id: str | None = None,
    ) -> FileRef:
        """Check the parts and the hash of the whole (one read), then store."""
        ...

    # -- straight to storage (`direct_files`) --------------------------------
    def upload_target(
        self,
        upload_id: str,
        size: int,
        sha256: str | None = None,
        parts: bool = False,
    ) -> DirectUpload | None:
        """Where an uploader may PUT `size` bytes without passing them through
        civex, or None when the bytes must be streamed through `put_stream`:
        always a staging object named by `upload_id`, never a stored file's
        key. With `sha256` (known before sending) a small file may go in one
        PUT that storage checks; else, or with `parts`, a multipart upload.
        Nothing is stored until `complete_upload`."""
        ...

    def complete_upload(
        self,
        upload_id: str,
        size: int,
        sha256: str,
        original_filename: str,
        multipart_id: str | None = None,
        parts: list[UploadedPart] | None = None,
    ) -> FileRef:
        """Check a staged upload (size, then hash) and only then copy it to the
        file's own key, unless held already, and record it verified; the
        staging object is removed. ValidationError when it doesn't match:
        nothing reaches the file's key. A repeat after success answers the
        same."""
        ...

    def resume_upload(
        self, upload_id: str, size: int, multipart_id: str
    ) -> ResumedUpload | None:
        """Pick a multipart upload up again: which parts storage holds, and
        fresh URLs for the rest. None when storage no longer has the upload
        (finished, dropped or swept): a new target must be asked for."""
        ...

    def abort_upload(self, upload_id: str, multipart_id: str | None = None) -> None:
        """Drop a staged upload that will not be finished."""
        ...

    def download_url(self, sha256: str, filename: str | None = None) -> str | None:
        """A URL the bytes can be fetched from straight from storage, for a
        while, or None when they must be streamed through civex."""
        ...


@runtime_checkable
class VolumeStore(ObjectStore, Protocol):
    """An `ObjectStore` made of drives on this machine: everything that is
    about a volume as a place (its folder, moving files between volumes, the
    locks the moves and clean-ups take). Only `StoreService`, the transfer
    engine and the parts of file access that make folders need one."""

    def object_path(self, sha256: str) -> Path: ...
    def path_on(self, sha256: str, volume: str) -> Path: ...
    def volume_path(self, name: str) -> Path: ...
    # A tracked drive: its files are only ever read, never written, moved or
    # removed (anything that would is refused by the store).
    def plain_path(self, sha256: str) -> Path | None:
        """Where to read the object straight off the disk; None for a
        tracked file (read it through `open`)."""
        ...

    def is_tracked(self, volume: str | None) -> bool: ...
    def refuse_tracked_place(self, path: Path | str) -> None: ...
    def list_objects(self) -> list[StoredObjectInfo]: ...
    # -- transfers: see civex.services.transfer_engine ------------------------
    def iter_volume_objects(self, name: str) -> Iterator[StoredObjectInfo]: ...
    def can_accept(self, volume: str, size: int) -> tuple[bool, str]: ...
    def object_size(self, sha256: str, volume: str) -> int: ...
    def transfer_object(
        self,
        sha256: str,
        source: str,
        target: str,
        *,
        verify: str = "copy",
        on_chunk: Callable[[int], None] | None = None,
    ) -> CopyResult: ...
    def record_moves(
        self,
        added: list[tuple[str, str, int]],
        removed: list[tuple[str, str]] = ...,
    ) -> None: ...
    def remove_from_volume(self, sha256: str, volume: str) -> bool: ...
    def read_manifest_names(self, volume: str) -> dict[str, str]: ...
    def append_manifest(
        self, volume: str, sha256: str, filename: str | None, size: int
    ) -> None: ...
    def inventory_totals(
        self, volumes: Iterable[str]
    ) -> dict[str, tuple[int, int]]: ...
    def room_on(self, volume: str) -> int | None: ...
    def room_summary(self, collection_id: str | None = None) -> RoomSummary: ...
    def transfer_lock(self) -> ContextManager[None]: ...
    def touch_transfer_lock(self) -> None: ...
    def transfer_lock_held(self) -> bool: ...
