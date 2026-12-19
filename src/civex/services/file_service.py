from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterable, BinaryIO

from civex.domain import permissions
from civex.domain.dtos import (
    DirectUpload,
    FileRef,
    ResumedUpload,
    RoomSummary,
    UploadedPart,
)
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.permissions import EVERYTHING, Permissions
from civex.repositories.protocols import ObjectStore, VolumeStore
from civex.services.upload_tickets import UploadTicket, UploadTickets

if TYPE_CHECKING:
    from civex.repositories.s3.store import PutLane

_CHUNK = 1024 * 1024


class FileService:
    def __init__(
        self,
        store: ObjectStore,
        volumes: VolumeStore | None = None,
        permissions: Permissions = EVERYTHING,
    ) -> None:
        # `volumes` is the same store when files are on drives on this machine
        # (where a file has a path on disk); None when they are in a bucket.
        self._store = store
        self._volumes = volumes
        self._permissions = permissions
        # Whether content may be given to this caller (set by `context.py`
        # for one who cannot read every collection; always, for one who can).
        self.readable: Callable[[str], bool] = lambda sha256: True
        # The same for many at once: which of these may be given.
        self.readable_many: Callable[[Iterable[str]], set[str]] = lambda shas: set(shas)
        # Signs the tickets of direct uploads (set by `context.py`; None where
        # nothing can sign them, and then no direct upload is offered).
        self.tickets: UploadTickets | None = None

    # `collection_id` (here and below) is the id of the collection the file is
    # for. It only steers where new content is written -- see
    # VolumeAwareFileObjectStore._write_candidates -- and never causes content
    # that already exists to be stored again.

    def check_readable(self, sha256: str) -> None:
        """404 for content that only collections the caller cannot read use,
        so a file is no more reachable by its hash than its record is."""
        if not self.readable(sha256):
            raise NotFoundError("File not found")

    def _may_add(self, collection_id: str | None) -> None:
        """Adding a file is `ADD_FILES` in the collection it is for (the
        caller must see it: a hidden collection is not there to add to), or in
        some collection when it is not for one."""
        if collection_id is None:
            self._permissions.require_somewhere(permissions.ADD_FILES)
            return
        if not self._permissions.read_scope().sees(collection_id):
            raise NotFoundError("Collection not found")
        self._permissions.require(permissions.ADD_FILES, collection_id)

    def store(
        self,
        path: Path,
        collection_id: str | None = None,
        filename: str | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> FileRef:
        """Copy a file from disk into the object store in fixed-size chunks
        (never reading the whole file into memory). `filename` is the name it
        is stored under (default: the file's own). `stop` is asked between
        chunks: yes ends the copy, keeping nothing (`CopyStopped`)."""
        self._may_add(collection_id)
        return self._store.put_path(
            path, original_filename=filename, collection_id=collection_id, stop=stop
        )

    def room(self, collection_id: str | None = None) -> RoomSummary | None:
        """The room new files of a collection could use on the drives here
        (`VolumeStore.room_summary`); None when files are kept in a bucket."""
        return (
            None if self._volumes is None else self._volumes.room_summary(collection_id)
        )

    async def store_for_library(
        self,
        chunks: AsyncIterable[bytes],
        filename: str,
        size_hint: int | None = None,
    ) -> FileRef:
        """Store a file of a workflow's folder that arrives in chunks, a chunk at a
        time. Not for a collection: who may save it (`EDIT_WORKFLOWS`) is the
        caller's check."""
        return await self._store.put_stream(chunks, filename, size_hint, None)

    def store_unless_stored(
        self,
        path: Path,
        collection_id: str | None = None,
        filename: str | None = None,
    ) -> tuple[FileRef, bool]:
        """`store`, except that a file whose content is already stored is not
        copied again: its content hash is worked out first (the file is read
        once, never held whole) and, when the store has it, only the reference
        is made. Returns the reference and whether anything was stored."""
        self._may_add(collection_id)
        name = filename or path.name
        hasher = hashlib.sha256()
        with path.open("rb") as src:
            while chunk := src.read(_CHUNK):
                hasher.update(chunk)
        sha256 = hasher.hexdigest()
        if self._store.exists(sha256):
            volume = self._store.locate_volumes([sha256]).get(sha256)
            # A tracked drive's copy is the person's, and may change or go:
            # content to be stored gets a copy of Civex's own.
            if volume is not None and not (
                self._volumes is not None and self._volumes.is_tracked(volume)
            ):
                size = self._store.size_of(sha256)
                if size is None:
                    size = path.stat().st_size
                return FileRef(sha256, name, size, volume), False
        ref = self._store.put_path(
            path, original_filename=name, collection_id=collection_id
        )
        return ref, True

    def store_bytes(
        self, data: bytes, filename: str, collection_id: str | None = None
    ) -> FileRef:
        """Store raw bytes (e.g. from an HTTP upload) in the object store."""
        self._may_add(collection_id)
        return self._store.put(data, filename, collection_id)

    async def store_stream(
        self,
        chunks: AsyncIterable[bytes],
        filename: str,
        size_hint: int | None = None,
        collection_id: str | None = None,
    ) -> FileRef:
        """Store a streamed upload without buffering the whole file in
        memory first. See VolumeAwareFileObjectStore.put_stream."""
        self._may_add(collection_id)
        return await self._store.put_stream(chunks, filename, size_hint, collection_id)

    def discard(self, sha256: str) -> bool:
        """Remove content just stored that turned out not to be wanted: a file
        taken in for a record save that was then refused. Every reachable copy
        goes (there is one, the one just written). The caller must know the
        content was new, since this doesn't ask what else uses it; anything
        it misses is left to the clean-up (`GCService`)."""
        self._permissions.require_somewhere(permissions.ADD_FILES)
        return self._store.delete(sha256)

    def offline_location(self, sha256: str):
        """(volume, status) if the content is recorded on a volume that can't be
        reached right now -- so a missing file can be told apart from one on a
        drive that isn't plugged in."""
        return self._store.offline_location(sha256)

    def local_path(self, sha256: str) -> Path | None:
        """Path of the object's bytes on local disk, for streaming it out
        without loading it into memory; None when files aren't on disk here
        (a bucket: use `stream` or `download_url`). FileNotFoundError when
        the content is on no drive here."""
        if self._volumes is None:
            return None
        # A tracked file: None, so it is read through `stream` (hashed).
        return self._volumes.plain_path(sha256)

    def stream(self, sha256: str) -> Iterator[bytes]:
        """The object's bytes a chunk at a time, wherever they are kept."""
        with self._store.open(sha256) as f:
            while chunk := f.read(_CHUNK):
                yield chunk

    def open_stream(self, sha256: str) -> Iterator[bytes]:
        """`stream`, but the file is opened now, not at the first chunk: the
        lookups it needs are made here, in the caller's transaction, and the
        iterator then touches only the bytes (so a slow download holds no
        database connection). FileNotFoundError at once when it is nowhere
        here."""
        f = self._store.open(sha256)

        def chunks() -> Iterator[bytes]:
            with f:
                while chunk := f.read(_CHUNK):
                    yield chunk

        return chunks()

    def read_range(self, sha256: str, offset: int, length: int) -> bytes:
        """At most `length` bytes of the object from `offset` (fewer at its
        end), without reading what comes before (a file seeks; a bucket asks
        for a Range). FileNotFoundError when the content is nowhere here."""
        out = bytearray()
        with self._store.open(sha256) as f:
            if offset:
                f.seek(offset)
            while len(out) < length:
                chunk = f.read(min(_CHUNK, length - len(out)))
                if not chunk:
                    break
                out += chunk
        return bytes(out)

    def retrieve(self, sha256: str) -> bytes:
        """Return the object's bytes."""
        return self._store.get(sha256)

    def exists(self, sha256: str) -> bool:
        return self._store.exists(sha256)

    def project_key(self) -> str:
        """What names this project (for a memo kept across requests that must
        not be shared with another project in the same process)."""
        return self.tickets.project() if self.tickets is not None else ""

    def recheck(self, sha256: str) -> bool | None:
        """Read a held file back and hash it, because a device was sent other
        bytes than its name: a copy that does not match is removed (the devices
        that hold the file send it again). True when it is intact, False when
        it was damaged and dropped, None when not held. The reader must be
        allowed to see the file."""
        self.check_readable(sha256)
        if not self._store.exists(sha256):
            return None
        return sha256 not in self._store.verify([sha256])

    def exists_many(self, shas: Iterable[str]) -> set[str]:
        """Which of these are held, asked together."""
        return self._store.exists_many(shas)

    def size_of(self, sha256: str) -> int | None:
        return self._store.size_of(sha256)

    def sizes_of(self, shas: Iterable[str]) -> dict[str, int]:
        """The size of each of these that is held, the inventory asked once
        for all (a file it doesn't know is looked for one at a time)."""
        wanted = list(dict.fromkeys(shas))
        many = getattr(self._store, "sizes_of", None)
        if many is not None:  # a bucket: the rest asked several at once
            return dict(many(wanted))
        out = {
            sha: rows[0][1] for sha, rows in self._store.copies(wanted).items() if rows
        }
        for sha in wanted:
            if sha not in out and (size := self._store.size_of(sha)) is not None:
                out[sha] = size
        return out

    def object_path(self, sha256: str) -> Path:
        """The object's path on disk. Only for files on drives on this machine."""
        if self._volumes is None:
            raise FileNotFoundError(f"Object {sha256} is not on a drive here")
        return self._volumes.object_path(sha256)

    @contextlib.contextmanager
    def batched(self) -> Iterator[None]:
        """Many files stored in this block are recorded together (where the
        store can: `flush` before committing)."""
        batch = getattr(self._store, "batched_registration", None)
        if batch is None:
            yield
        else:
            with batch():
                yield

    def flush(self) -> None:
        flush = getattr(self._store, "flush_registrations", None)
        if flush is not None:
            flush()

    # -- a big file in parts (`file_parts`) -----------------------------------

    @property
    def takes_parts(self) -> bool:
        return bool(getattr(self._store, "supports_parts", False))

    def begin_parts(
        self, sha256: str, size: int, part_size: int
    ) -> tuple[int, list[int]]:
        self._may_add(None)
        return self._store.begin_parts(sha256, size, part_size)

    async def put_part(
        self, sha256: str, number: int, chunks: AsyncIterable[bytes]
    ) -> None:
        self._may_add(None)
        await self._store.put_part(sha256, number, chunks)

    def finish_parts(self, sha256: str, size: int, filename: str) -> FileRef:
        self._may_add(None)
        return self._store.finish_parts(sha256, size, filename)

    # -- straight to and from storage (`direct_files`) ------------------------

    def upload_target(
        self, size: int, sha256: str | None = None, parts: bool = False
    ) -> tuple[DirectUpload, str] | None:
        """Where an uploader may put the bytes itself (a staging object), and
        the ticket that finishes it; None when they must be sent through civex
        (`store_stream`). `sha256` when the uploader knows it before sending
        (then a small file may go in one PUT); `parts` asks for a multipart
        upload whatever the size."""
        self._permissions.require_somewhere(permissions.ADD_FILES)
        if self.tickets is None:
            return None
        upload_id = self.tickets.new_upload_id()
        target = self._store.upload_target(upload_id, size, sha256, parts)
        if target is None:
            return None
        ticket = self.tickets.sign(
            upload_id, size, sha256, target.upload_id, target.expires_at
        )
        return target, ticket

    def complete_upload(
        self,
        ticket: str,
        sha256: str,
        filename: str,
        parts: list[UploadedPart] | None = None,
    ) -> FileRef:
        """Finish a direct upload named by its ticket: the staged bytes are
        checked against the size promised and `sha256` (which must be the
        ticket's, when it names one), and only then stored. ValidationError
        when they don't match: nothing is stored."""
        self._permissions.require_somewhere(permissions.ADD_FILES)
        promised = self._ticket(ticket)
        if promised.sha256 is not None and promised.sha256 != sha256:
            raise ValidationError("That upload ticket is for another file")
        return self._store.complete_upload(
            promised.upload_id,
            promised.size,
            sha256,
            filename,
            promised.multipart_id,
            parts,
        )

    def upload_targets(
        self, wanted: list[tuple[int, str]]
    ) -> list[tuple[DirectUpload, str] | None]:
        """`upload_target` for many (size, sha256) at once: one request's worth
        of targets, the multipart uploads among them begun side by side."""
        self._permissions.require_somewhere(permissions.ADD_FILES)
        if self.tickets is None or not wanted:
            return [None] * len(wanted)
        tickets = self.tickets
        ids = [tickets.new_upload_id() for _ in wanted]
        many = getattr(self._store, "upload_targets", None)
        asked = [(upload_id, size, sha) for upload_id, (size, sha) in zip(ids, wanted)]
        targets = (
            many(asked)
            if many is not None
            else [self._store.upload_target(*a) for a in asked]
        )
        return [
            None
            if target is None
            else (
                target,
                tickets.sign(upload_id, size, sha, target.upload_id, target.expires_at),
            )
            for target, (upload_id, size, sha) in zip(targets, asked)
        ]

    def complete_uploads(
        self, done: list[tuple[str, str, str, list[UploadedPart]]]
    ) -> list[FileRef | Exception]:
        """`complete_upload` for many (ticket, sha256, filename, parts) at once:
        in order, each one's FileRef or the error it met (a bad ticket, bytes
        that don't match: a ValidationError, and nothing of it is stored)."""
        from civex.repositories.s3.store import StagedUpload

        self._permissions.require_somewhere(permissions.ADD_FILES)
        out: list[FileRef | Exception | None] = []
        staged: list[tuple[int, StagedUpload]] = []
        for ticket, sha256, filename, parts in done:
            try:
                promised = self._ticket(ticket)
                if promised.sha256 is not None and promised.sha256 != sha256:
                    raise ValidationError("That upload ticket is for another file")
            except ValidationError as e:
                out.append(e)
                continue
            staged.append(
                (
                    len(out),
                    StagedUpload(
                        promised.upload_id,
                        promised.size,
                        sha256,
                        filename,
                        promised.multipart_id,
                        parts,
                    ),
                )
            )
            out.append(None)
        many = getattr(self._store, "complete_uploads", None)
        if many is not None:
            for (i, _), answer in zip(staged, many([u for _, u in staged])):
                out[i] = answer
        else:
            for i, u in staged:
                try:
                    out[i] = self._store.complete_upload(
                        u.upload_id,
                        u.size,
                        u.sha256,
                        u.filename,
                        u.multipart_id,
                        u.parts,
                    )
                except ValidationError as e:
                    out[i] = e
        return [answer for answer in out if answer is not None]

    def put_lane(self) -> PutLane | None:
        """Where the store can send many files at once while a stream of them
        is read (a bucket), a `PutLane` for that; None where files are stored
        one at a time (`store_stream`). Checks the caller may add files."""
        self._may_add(None)
        lane = getattr(self._store, "lane", None)
        return lane() if lane is not None else None

    def read_many(
        self, files: list[tuple[str, int]]
    ) -> Iterator[tuple[str, BinaryIO | None]] | None:
        """Where the store can read many files ahead at once (a bucket), an
        iterator of (sha256, reader or None) in order (`S3ObjectStore.
        read_many`); None where it reads them one at a time. No permission
        check: the caller has decided what may be read."""
        many = getattr(self._store, "read_many", None)
        return many(files) if many is not None else None

    def held_ref(self, sha256: str, filename: str) -> FileRef | None:
        """A reference to content already held (an upload just finished), as
        storing it would have given; None when it isn't held or isn't the
        caller's to have."""
        if not self.readable(sha256):
            return None
        rows = self._store.copies([sha256]).get(sha256)
        if not rows:
            return None
        volume, size = rows[0]
        return FileRef(sha256=sha256, filename=filename, size=size, volume=volume)

    def resume_upload(self, ticket: str, sha256: str) -> ResumedUpload | None:
        """Pick a multipart direct upload up again: the parts storage holds
        and fresh URLs for the others, under the same ticket. None when
        storage no longer has the upload (or it was never in parts): ask for a
        new target. ValidationError for a ticket that is not valid for this
        file, or has expired."""
        self._permissions.require_somewhere(permissions.ADD_FILES)
        promised = self._ticket(ticket)
        if promised.sha256 is not None and promised.sha256 != sha256:
            raise ValidationError("That upload ticket is for another file")
        if promised.multipart_id is None:
            return None
        return self._store.resume_upload(
            promised.upload_id, promised.size, promised.multipart_id
        )

    def abort_upload(self, ticket: str) -> None:
        """Drop a direct upload that will not be finished (a person stopped
        it): what was staged goes."""
        self._permissions.require_somewhere(permissions.ADD_FILES)
        promised = self._ticket(ticket)
        self._store.abort_upload(promised.upload_id, promised.multipart_id)

    def _ticket(self, ticket: str) -> UploadTicket:
        if self.tickets is None:
            raise ValidationError("This server takes no direct uploads")
        return self.tickets.read(ticket)

    def download_urls(self, shas: list[str]) -> dict[str, str]:
        """Where each of these held files can be fetched from directly (the
        caller has checked they are held and readable); empty when civex must
        serve them."""
        many = getattr(self._store, "download_urls", None)
        if many is not None:
            return dict(many(shas))
        out = {}
        for sha in shas:
            if (url := self._store.download_url(sha)) is not None:
                out[sha] = url
        return out

    def download_url(self, sha256: str, filename: str | None = None) -> str | None:
        """Where the bytes can be fetched from directly, or None when civex
        must serve them."""
        return self._store.download_url(sha256, filename)
