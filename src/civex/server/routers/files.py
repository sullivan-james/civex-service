from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import asdict

from civex.domain.sync import SyncError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, Field

from civex.context import AppContext
from civex.domain import features
from civex.domain.dtos import UploadedPart
from civex.domain.exceptions import (
    AllVolumesFull,
    FeatureUnavailableError,
    VolumeUnavailableError,
)
from civex.server.errors import volume_unavailable
from civex.server.files import attachment
from civex.project import Project
from civex.server.deps import current_project, get_ctx
from civex.server.models import FileInfoResponse, FileRefResponse

router = APIRouter(prefix="/files", tags=["files"])


_UPLOAD_CHUNK = 1024 * 1024

_COLLECTION_PARAM = Query(
    default=None,
    description=(
        "Id of the collection the file is for. It only steers which volume receives "
        "*new* content (the collection's home volume, if it has one); a file whose "
        "content is already stored is reused where it lives, never copied again."
    ),
)


async def _read_chunks(file: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await file.read(_UPLOAD_CHUNK):
        yield chunk


class FileRoomResponse(BaseModel):
    room_bytes: int | None = Field(
        description="How many more bytes of files this project may take; null "
        "when there is no limit."
    )
    connected_bytes: int | None = Field(
        default=None,
        description="Room on the drives connected now, over every drive a new "
        "file may be written to; null when files are kept in a bucket.",
    )
    offline_bytes: int | None = Field(
        default=None,
        description="Room the allocations of drives not connected now leave.",
    )
    offline: list[str] = Field(
        default_factory=list, description="Drives not connected now."
    )
    offline_unknown: list[str] = Field(
        default_factory=list,
        description="Drives not connected now whose room can't be known (no "
        "allocation).",
    )


@router.get("/room", response_model=FileRoomResponse)
def file_room(
    collection: str | None = Query(
        None, description="A collection's id: the drives its new files may use."
    ),
    project: Project = Depends(current_project),
    ctx: AppContext = Depends(get_ctx),
) -> FileRoomResponse:
    """How much room is left for files, so the app can refuse a file that will
    not fit before sending it. A project with no limit answers null for
    `room_bytes`. With drives here, also the room on them: connected now, and
    what offline drives' allocations leave."""
    ask = project.upload_room
    room = ask() if ask is not None else None
    drives = ctx.file_svc.room(collection)
    return FileRoomResponse(
        room_bytes=None if room is None else max(int(room), 0),
        connected_bytes=drives.connected_bytes if drives else None,
        offline_bytes=drives.offline_bytes if drives else None,
        offline=drives.offline if drives else [],
        offline_unknown=drives.offline_unknown if drives else [],
    )


@router.post("", response_model=FileRefResponse, status_code=201)
async def upload_file(
    file: UploadFile,
    collection: str | None = _COLLECTION_PARAM,
    ctx: AppContext = Depends(get_ctx),
):
    """Upload a multipart file. Starlette has already spooled the body to a
    temp file by the time this runs; it is hashed and copied into the object
    store 1 MiB at a time, so memory use is independent of file size."""
    try:
        ref = await ctx.file_svc.store_stream(
            _read_chunks(file), file.filename or "upload", file.size, collection
        )
    except (AllVolumesFull, VolumeUnavailableError) as e:
        raise volume_unavailable(e)
    return FileRefResponse(
        sha256=ref.sha256, filename=ref.filename, size=ref.size, volume=ref.volume
    )


@router.put("/stream", response_model=FileRefResponse, status_code=201)
async def upload_file_stream(
    request: Request,
    filename: str = "upload",
    collection: str | None = _COLLECTION_PARAM,
    ctx: AppContext = Depends(get_ctx),
):
    """Upload a raw (non-multipart) request body, streamed straight to the
    object store instead of buffered in memory first. A multipart body sent
    via POST / has to be fully spooled to a temp file by Starlette's form
    parser before this code ever runs -- reading it back into memory here
    would mean the bytes touch disk twice for no reason. Sending the raw
    body instead lets us read it directly off the wire in chunks, and
    (unlike multipart, where per-part sizes aren't available upfront) a raw
    body carries an accurate Content-Length the object store can use to
    pick a volume with enough room before writing a single byte.
    """
    size_hint = None
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            size_hint = int(content_length)
        except ValueError:
            size_hint = None
    try:
        ref = await ctx.file_svc.store_stream(
            request.stream(), filename, size_hint, collection
        )
    except (AllVolumesFull, VolumeUnavailableError) as e:
        raise volume_unavailable(e)
    return FileRefResponse(
        sha256=ref.sha256, filename=ref.filename, size=ref.size, volume=ref.volume
    )


class BatchStop(BaseModel):
    index: int = Field(description="Which file of the batch (from 0) was not stored.")
    message: str = Field(description="Why, in plain words.")


class BatchUploadResponse(BaseModel):
    files: list[FileRefResponse] = Field(
        description="The files stored, in the order sent; fewer than were sent "
        "when one couldn't be stored (see `stopped`)."
    )
    stopped: BatchStop | None = Field(
        default=None,
        description="The file the batch stopped at and why; the files after it "
        "were not stored either.",
    )


class _Body:
    """A request body read in pieces of exact length: a line, then each file."""

    def __init__(self, request: Request) -> None:
        self._chunks = request.stream().__aiter__()
        self._held = b""

    async def _more(self) -> bool:
        try:
            self._held += await self._chunks.__anext__()
            return True
        except StopAsyncIteration:
            return False

    async def line(self, limit: int) -> bytes:
        while b"\n" not in self._held:
            if len(self._held) > limit or not await self._more():
                raise HTTPException(422, detail="The batch has no list of its files")
        line, _, self._held = self._held.partition(b"\n")
        return line

    async def exactly(self, size: int) -> AsyncIterator[bytes]:
        left = size
        while left:
            if not self._held and not await self._more():
                raise HTTPException(422, detail="The batch ended before its files did")
            piece, self._held = self._held[:left], self._held[left:]
            left -= len(piece)
            yield piece

    async def drain(self) -> None:
        self._held = b""
        while await self._more():
            self._held = b""


@router.put("/batch", response_model=BatchUploadResponse)
async def upload_batch(
    request: Request,
    collection: str | None = _COLLECTION_PARAM,
    ctx: AppContext = Depends(get_ctx),
):
    """Store several files sent in one streamed request, so adding hundreds of
    files is a few requests rather than hundreds. The body is one line of JSON,
    `[{"name": ..., "size": ...}, ...]`, then each file's bytes back to back in
    that order. Each file is stored as `PUT /files/stream` stores one (hashed
    as it arrives, never held in memory, its size known before it is written).
    A file that can't be stored (no room on any volume) ends the batch: the
    answer lists those stored before it and says why it stopped."""
    body = _Body(request)
    try:
        manifest = json.loads(await body.line(limit=1024 * 1024))
        items = [(str(m["name"]), int(m["size"])) for m in manifest]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, detail="The batch's list of files can't be read")
    stored: list[FileRefResponse] = []
    for index, (name, size) in enumerate(items):
        try:
            ref = await ctx.file_svc.store_stream(
                body.exactly(size), name or "upload", size, collection
            )
        except (AllVolumesFull, VolumeUnavailableError) as e:
            await body.drain()  # the answer goes back whole, not as a reset
            return BatchUploadResponse(
                files=stored, stopped=BatchStop(index=index, message=str(e))
            )
        stored.append(
            FileRefResponse(
                sha256=ref.sha256,
                filename=ref.filename,
                size=ref.size,
                volume=ref.volume,
            )
        )
    return BatchUploadResponse(files=stored)


# -- straight to storage (`direct_files`) ---------------------------------------


class UploadTargetRequest(BaseModel):
    size: int = Field(ge=1, description="How many bytes the file is.")


class UploadPartTarget(BaseModel):
    number: int = Field(description="Which part, from 1, in order.")
    url: str = Field(description="Where to PUT that part's bytes.")


class UploadTargetResponse(BaseModel):
    """Where to PUT a file's parts so they go straight into storage, never
    through civex: a URL per part of `part_size` bytes (the last shorter).
    Then `POST /files/uploads/complete` with the ticket, the file's SHA-256 and
    each part's ETag; `POST /files/uploads/abort` to give up."""

    part_size: int = Field(description="Bytes per part (the last may be shorter).")
    parts: list[UploadPartTarget] = Field(description="A URL per part, in order.")
    expires_at: int = Field(description="Unix time after which the URLs stop working.")
    ticket: str = Field(description="Names this upload; send it back to finish it.")


class UploadedPartBody(BaseModel):
    number: int = Field(description="Which part.")
    etag: str = Field(description="The ETag storage answered the part's PUT with.")


class UploadCompleteRequest(BaseModel):
    ticket: str = Field(description="The ticket the target came with.")
    sha256: str = Field(
        pattern="^[0-9a-f]{64}$", description="The SHA-256 of the whole file."
    )
    filename: str = Field(default="upload", description="The file's name.")
    parts: list[UploadedPartBody] = Field(description="Each part sent, with its ETag.")


class UploadAbortRequest(BaseModel):
    ticket: str = Field(description="The ticket of the upload to drop.")


def _direct(ctx: AppContext) -> None:
    if features.DIRECT_FILES not in ctx.features:
        raise FeatureUnavailableError(features.DIRECT_FILES)


@router.post("/uploads", response_model=UploadTargetResponse)
def upload_target(body: UploadTargetRequest, ctx: AppContext = Depends(get_ctx)):
    """Begin sending a big file straight to storage (`direct_files`), in parts
    the browser sends several at a time while it hashes the file. Nothing is
    stored until `POST /files/uploads/complete` has checked it. 501 where
    files go through civex."""
    _direct(ctx)
    offered = ctx.file_svc.upload_target(body.size, parts=True)
    if offered is None:
        raise FeatureUnavailableError(features.DIRECT_FILES)
    target, ticket = offered
    ctx.commit()  # the key that signs tickets, made on first use
    return UploadTargetResponse(
        part_size=target.part_size,
        parts=[UploadPartTarget(number=p.number, url=p.url) for p in target.parts],
        expires_at=target.expires_at,
        ticket=ticket,
    )


@router.post("/uploads/complete", response_model=FileRefResponse, status_code=201)
def complete_upload(body: UploadCompleteRequest, ctx: AppContext = Depends(get_ctx)):
    """Finish a direct upload: what arrived is checked against the size the
    ticket promised and `sha256` (read back by the server), and only then
    stored. 422 when it doesn't match (nothing is stored). Asking again after
    it was stored answers the same."""
    _direct(ctx)
    ref = ctx.file_svc.complete_upload(
        body.ticket,
        body.sha256,
        body.filename or "upload",
        [UploadedPart(p.number, p.etag) for p in body.parts],
    )
    ctx.commit()  # recorded before the answer says so
    return FileRefResponse(
        sha256=ref.sha256, filename=ref.filename, size=ref.size, volume=ref.volume
    )


@router.post("/uploads/abort", status_code=204)
def abort_upload(body: UploadAbortRequest, ctx: AppContext = Depends(get_ctx)):
    """Drop a direct upload that will not be finished (stopped)."""
    _direct(ctx)
    ctx.file_svc.abort_upload(body.ticket)
    return Response(status_code=204)


def _serve(ctx: AppContext, sha256: str, filename: str, request: Request) -> Response:
    """The bytes, however this project keeps them: a 307 to storage when it
    hands out URLs and this host offers `direct_files` (a browser follows it;
    a check with HEAD is answered here), the file from disk with Range and
    ETag support, or streamed through when there is no path. Raises
    FileNotFoundError when the content isn't here."""
    if request.method == "HEAD":
        if ctx.file_svc.local_path(sha256) is None and not ctx.file_svc.exists(sha256):
            raise FileNotFoundError(sha256)
        return Response(media_type="application/octet-stream")
    if features.DIRECT_FILES in ctx.features:
        url = ctx.file_svc.download_url(sha256, filename or None)
        if url:
            return RedirectResponse(url, status_code=307)
    path = ctx.file_svc.local_path(sha256)
    if path is not None:
        # Streamed from disk in chunks (with Range/ETag support) rather than
        # read into memory. `filename` sets Content-Disposition: attachment,
        # properly quoted/encoded; without it no disposition header is sent.
        return FileResponse(
            path, media_type="application/octet-stream", filename=filename or None
        )
    if not ctx.file_svc.exists(sha256):
        raise FileNotFoundError(sha256)
    headers = {"Content-Disposition": attachment(filename)} if filename else {}
    return StreamingResponse(
        ctx.file_svc.stream(sha256),
        media_type="application/octet-stream",
        headers=headers,
    )


@router.get("/{sha256}")
def download_file(
    sha256: str,
    request: Request,
    filename: str = "",
    ctx: AppContext = Depends(get_ctx),
):
    """Fetch raw file bytes by content hash.

    This endpoint is content-addressed only — it has no notion of which
    record/field a download is "for", so it can't apply a `filename_template`
    resolution itself. Callers that want a resolved `Content-Disposition`
    filename (e.g. scripted access) should read `resolved_filename` off the
    record via the records API and pass it as `?filename=`; the record-UI
    download link does this implicitly via the `download` attribute.

    Where the project keeps its files in a bucket that hands out URLs
    (`direct_files`), the answer is a 307 to one, and the bytes never pass
    through civex.
    """
    ctx.file_svc.check_readable(sha256)
    try:
        return _serve(ctx, sha256, filename, request)
    except FileNotFoundError:
        # "Not there" and "on a drive that isn't plugged in" are different
        # problems with different fixes: say which.
        offline = ctx.file_svc.offline_location(sha256)
        if offline is None and ctx.sync_svc.fetches_files:
            # Another device added it: fetch it from the authority, then serve.
            try:
                fetched = ctx.sync_svc.fetch_file(sha256)
            except SyncError as e:
                raise HTTPException(
                    503,
                    detail=(
                        "This file hasn't been downloaded to this computer yet, "
                        f"and the server can't be reached to get it: {e}"
                    ),
                )
            if not fetched:
                reason, fix = ctx.sync_svc.not_here_reasons([sha256])[sha256]
                raise HTTPException(404, detail=f"{reason} {fix}")
            ctx.commit()
            return _serve(ctx, sha256, filename, request)
        if offline is not None:
            volume, status = offline
            raise HTTPException(
                503,
                detail=(
                    f"This file is on volume '{volume}', which isn't available right "
                    f"now ({status.reason}). {status.fix}"
                ),
            )
        raise HTTPException(
            404, detail=f"Object {sha256} not found locally or on remote"
        )


@router.head("/{sha256}", include_in_schema=False)
def check_file(
    sha256: str,
    request: Request,
    filename: str = "",
    ctx: AppContext = Depends(get_ctx),
):
    """Whether the file can be served now, answered here even where a GET is
    a redirect to storage: the app checks before it starts a download."""
    return download_file(sha256, request, filename, ctx)


@router.get("/{sha256}/info", response_model=FileInfoResponse)
def file_info(sha256: str, ctx: AppContext = Depends(get_ctx)):
    """Where a file's content is stored and what uses it.

    Lists every place the content is, or is recorded to be (each volume, its
    state, and the object's path on it, including a volume that is unplugged
    right now), the size, and the records, collections and workflow runs that
    use it. A file used by several records is stored once, so this is how to
    see everything that shares it.
    """
    ctx.file_svc.check_readable(sha256)
    return asdict(ctx.file_info_svc.info(sha256))
