"""What an authority offers to the devices that follow it (CIVEX-305).

Everything here is for other civex installs, not for people: it is the only part
of the API a remote device may reach, and only on an instance that has been set to
serve (`[sync] serve = true`). The rest of the API stays reachable from this
machine alone, however the server is exposed.

A device joins once with an invite (`civex sync device invite`) and its public
key (`POST /join`), then signs in with that key (`POST /session`) for a
short-lived token, which every other call carries (`Authorization: Bearer`).
Every call says the protocol it speaks (`X-Civex-Protocol`). The protocol is
documented in `docs/guides/sync.md`.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import tempfile
import hashlib
import threading
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, Field, StringConstraints
from pydantic import ValidationError as PydanticValidationError
from starlette.concurrency import run_in_threadpool

from civex.context import AppContext
from civex.repositories.s3.store import DOWNLOAD_SECONDS as DOWNLOAD_LINK_SECONDS
from civex.repositories.s3.store import PutLane
from civex.domain.dtos import UploadedPart
from civex.domain.exceptions import (
    ConfigError,
    FeatureUnavailableError,
    NotAllowedError,
    NotFoundError,
    ValidationError,
    VolumeUnavailableError,
)
from civex.domain.library import (
    MAX_BUNDLE,
    MAX_BYTES,
    SCRIPT,
    WORKFLOW,
    LibraryItemDTO,
)
from civex.domain.sync import (
    FILE_NOT_STORED,
    SNAPSHOT_PAGE_MAX,
    DIRECT_FILES,
    FILE_PART_BYTES,
    FILE_PART_MAX,
    FILE_PART_MIN,
    FILE_PARTS,
    MAX_FILE_PARTS,
    NOT_SYNCED_AFTER,
    PACK_DOWNLOAD_FILE_MAX,
    PACK_DOWNLOAD_MAX_BYTES,
    PACK_DOWNLOAD_MAX_FILES,
    FILE_BATCH_MAX,
    FILE_PACK_DOWNLOADS,
    PACK_FILE_MAX,
    PACK_MAX_BYTES,
    PACK_MAX_FILES,
    NOT_SYNCED_KINDS,
    PROTOCOL_MAX,
    PROTOCOL_MIN,
    SCOPED_PROTOCOL,
    STAGED_PROTOCOL,
    FeedPage,
    PushAccepted,
    PushResult,
    Principal,
    SyncEntry,
    SyncError,
    agree,
    entry_for,
    kinds_for,
    protocol_mismatch,
    protocol_range,
    snapshot_for,
)
from civex.server.deps import current_project, get_ctx
from civex.server.errors import volume_unavailable
from civex.server.models import WorkflowRunResponse
from civex.server.sync_policy import (
    SyncRoute,
    deadlines,
    prefetch_body,
    read_json_body,
)

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/sync/v1",
    tags=["sync"],
    route_class=SyncRoute,
    dependencies=[Depends(prefetch_body), Depends(deadlines)],
)

_CHUNK = 1024 * 1024
# The block a pack's answer is read and sent in.
PACK_BLOCK = 128 * 1024


class SyncHelloResponse(BaseModel):
    protocol_version: int = Field(
        description="The sync protocol this server and the calling device agreed on."
    )
    project_id: str = Field(description="The project's id, shared by every copy.")
    head_seq: int = Field(description="The latest number the authority has handed out.")
    empty: bool = Field(
        description="True when it holds none of the project's things yet (an empty "
        "authority can be filled from a project that has data)."
    )
    seeded_by: str | None = Field(
        default=None, description="The device that put the first data in, if any."
    )
    device_name: str = Field(description="What the token used is called here.")
    feed_floor: int = Field(
        default=0,
        description="The highest number the feed no longer holds (history pruned "
        "here). A device whose cursor is below it copies the project again.",
    )
    counts: dict[str, int] = Field(
        default_factory=dict,
        description="How many of each kind it holds, deleted ones included, so a "
        "device copying it can show how far along it is.",
    )
    protocol_min: int = Field(description="The oldest sync protocol it speaks.")
    protocol_max: int = Field(description="The newest sync protocol it speaks.")
    server_version: str | None = Field(
        default=None, description="The civex release it runs."
    )
    capabilities: list[str] = Field(
        default_factory=list,
        description="Optional features it has, by name. Adding one is not a "
        "protocol change.",
    )
    readable: list[dict[str, Any]] | None = Field(
        default=None,
        description="Protocol 5: the collections the caller may read, each "
        "`{id, seq}` (`seq`: the feed number of its creation, 0 when it has "
        "none). One newly in it that was made before the device's cursor is one "
        "it has been given since it last synced: it asks for it with `snapshot` "
        "and `dataset`. Absent on an older protocol.",
    )
    stores_files: str = Field(
        default="",
        description="The kinds of file this server stores, written as a file "
        "field's accepted types are (`.raw,image/*`); empty: every file. A "
        "device keeps the bytes of other kinds to itself (their records still "
        "sync), and an upload of one cited only under such names is refused "
        "(`X-Civex-Code: file_not_stored`).",
    )


class SyncPushRequest(BaseModel):
    entries: list[dict[str, Any]] = Field(
        description="Changes made on the device, oldest first: history entries with "
        "their snapshots. Each is identified by its id, so sending one twice is "
        "harmless.",
        max_length=500,
    )


class SyncOpResponse(BaseModel):
    op_id: str
    status: str = Field(
        description="applied, merged, conflict, duplicate, rejected or deferred "
        "(deferred: not taken yet; send it again)."
    )
    message: str | None = None
    conflicts: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Values that did not go in as made: field, yours, theirs, kind.",
    )
    hub_seq: int | None = Field(
        default=None, description="Where the authority numbered it, once taken."
    )


class SyncPushResponse(BaseModel):
    results: list[SyncOpResponse] = Field(
        description="One answer per change, in order. Fewer than were sent means "
        "the rest were held back behind one that has to wait."
    )
    head_seq: int


class SyncFeedResponse(BaseModel):
    entries: list[dict[str, Any]] = Field(
        description="Changes past `after`, in the authority's order, each with its "
        "`hub_seq` and whether it was `superseded` by a later settled state."
    )
    head_seq: int
    more: bool = Field(description="There are more past this page.")
    through: int | None = Field(
        default=None,
        description="Protocol 5: the last number looked at to make this page. "
        "A caller who may not see some changes is sent only the others, so the "
        "cursor moves to this, not to the last change sent.",
    )
    mark: str | None = Field(
        default=None,
        description="Which change the page ends at: send it with the next request.",
    )
    reset: str | None = Field(
        default=None,
        description="The device can't go on from `after` and copies the project "
        "again: `floor`, changes after it are no longer held; `log`, that number "
        "is not the change it knew (the authority was restored from a backup).",
    )


class SyncSnapshotResponse(BaseModel):
    kind: str
    items: list[dict[str, Any]] = Field(
        description="Things of this kind as they are now, in the shape a history "
        "entry stores them."
    )
    more: bool
    head_seq: int = Field(
        description="Taken before reading: what changes meanwhile is in the feed past it."
    )
    next: str | None = Field(
        default=None,
        description="Pass as `after` for the next page; null on the last page.",
    )


class SyncFilesRequest(BaseModel):
    sha256: list[str] = Field(
        description="Content hashes of files the device holds.", max_length=5000
    )


class SyncFilesResponse(BaseModel):
    missing: list[str] = Field(description="Those the authority does not have yet.")


class SyncPackedFile(BaseModel):
    sha256: str = Field(description="The file, as named in the pack.")
    stored: bool = Field(description="True when the authority holds it now.")
    error: str | None = Field(default=None, description="Why it was not stored.")
    code: str | None = Field(
        default=None,
        description="`file_not_stored` when this authority doesn't store files "
        "of its kind: the device keeps it.",
    )


class SyncPackResponse(BaseModel):
    """One answer per file in the pack, in order. A file that failed does not
    undo the ones that went in."""

    results: list[SyncPackedFile]


class SyncPackAsk(BaseModel):
    sha256: list[Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]] = Field(
        description="Content hashes of the files wanted.",
        max_length=PACK_DOWNLOAD_MAX_FILES,
    )


class SyncPartsRequest(BaseModel):
    size: int = Field(ge=0, description="How many bytes the whole file is.")
    part_size: int | None = Field(
        default=None, description="The part size wanted (the authority may change it)."
    )


class SyncPartsResponse(BaseModel):
    part_size: int = Field(description="Bytes per part (the last may be shorter).")
    received: list[int] = Field(
        description="The parts already held, from an upload begun before."
    )


class SyncPartsCompleteRequest(BaseModel):
    size: int = Field(ge=0, description="How many bytes the whole file is.")


class SyncUploadTargetRequest(BaseModel):
    size: int = Field(ge=0, description="How many bytes the file is.")


class SyncDirectPart(BaseModel):
    number: int = Field(description="Which part, from 1, in order.")
    url: str = Field(description="Where to PUT that part's bytes.")


class SyncUploadTargetResponse(BaseModel):
    """Where to PUT the file so it goes straight into storage (`direct_files`):
    one URL with `headers` for the whole file, or a URL per part of
    `part_size` bytes. Then `POST /files/{sha256}/complete`."""

    url: str | None = Field(description="PUT the whole file here, with `headers`.")
    headers: dict[str, str] = Field(
        description="Headers the whole-file PUT must carry."
    )
    upload_id: str | None = Field(description="Set when the file goes in parts.")
    part_size: int = Field(description="Bytes per part (the last may be shorter).")
    parts: list[SyncDirectPart] = Field(description="A URL per part, in order.")
    expires_at: int = Field(description="Unix time after which the URLs stop working.")
    ticket: str = Field(
        description="Send it back to `POST /files/{sha256}/complete`: it names "
        "the upload and what was promised."
    )


class SyncUploadedPart(BaseModel):
    number: int = Field(description="Which part.")
    etag: str = Field(description="The ETag storage answered the part's PUT with.")


class SyncCompleteUploadRequest(BaseModel):
    size: int = Field(ge=0, description="How many bytes went in.")
    ticket: str | None = Field(
        default=None, description="The ticket the upload target came with."
    )
    filename: str | None = Field(default=None, description="The file's name, if known.")
    upload_id: str | None = Field(
        default=None, description="From the target, for parts."
    )
    parts: list[SyncUploadedPart] = Field(
        default_factory=list, description="Each part sent, with its ETag."
    )


class SyncResumeUploadRequest(BaseModel):
    ticket: str = Field(description="The ticket the upload target came with.")


class SyncResumeUploadResponse(BaseModel):
    part_size: int = Field(description="Bytes per part, as the upload began.")
    parts: list[SyncDirectPart] = Field(
        description="A fresh URL for each part storage does not hold."
    )
    held: list[SyncUploadedPart] = Field(
        description="The parts storage holds already, with their ETags."
    )
    expires_at: int = Field(description="When the fresh URLs stop working.")


_Sha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class SyncUploadAsk(BaseModel):
    sha256: _Sha = Field(description="The file's content hash.")
    size: int = Field(ge=0, description="How many bytes it is.")


class SyncUploadsRequest(BaseModel):
    files: list[SyncUploadAsk] = Field(
        description="The files to send straight to storage.",
        max_length=FILE_BATCH_MAX,
    )


class SyncUploadOffer(BaseModel):
    """For one file: held already (`held`), refused (`error`, `code`), or
    where to PUT it (as `POST /files/{sha256}/upload` answers) and its
    `ticket`."""

    sha256: str = Field(description="The file, as asked.")
    held: bool = Field(default=False, description="The authority has it already.")
    error: str | None = Field(default=None, description="Why it is not taken.")
    code: str | None = Field(
        default=None,
        description="`file_not_stored` when this authority doesn't store files "
        "of its kind: the device keeps it.",
    )
    url: str | None = Field(default=None, description="PUT the whole file here.")
    headers: dict[str, str] = Field(
        default_factory=dict, description="Headers the whole-file PUT must carry."
    )
    upload_id: str | None = Field(default=None, description="Set for parts.")
    part_size: int = Field(default=0, description="Bytes per part.")
    parts: list[SyncDirectPart] = Field(
        default_factory=list, description="A URL per part, in order."
    )
    expires_at: int = Field(default=0, description="When the URLs stop working.")
    ticket: str | None = Field(
        default=None, description="Send it back to `POST /files/uploads/complete`."
    )


class SyncUploadsResponse(BaseModel):
    files: list[SyncUploadOffer] = Field(description="One per file asked, in order.")


class SyncUploadDone(BaseModel):
    sha256: _Sha = Field(description="The file's content hash.")
    ticket: str = Field(description="The ticket its target came with.")
    filename: str | None = Field(default=None, description="Its name, if known.")
    parts: list[SyncUploadedPart] = Field(
        default_factory=list, description="Each part sent, with its ETag."
    )


class SyncUploadsCompleteRequest(BaseModel):
    files: list[SyncUploadDone] = Field(
        description="Uploads that are done.", max_length=FILE_BATCH_MAX
    )


class SyncDownloadsRequest(BaseModel):
    sha256: list[_Sha] = Field(
        description="Content hashes of the files wanted.", max_length=FILE_BATCH_MAX
    )


class SyncDownloadLink(BaseModel):
    sha256: str = Field(description="The file, as asked.")
    size: int | None = Field(
        default=None, description="Its size; None when it is absent."
    )
    url: str | None = Field(
        default=None,
        description="Where to GET it (ranges work), until `expires_at`; None "
        "when the authority has no copy the caller may read.",
    )


class SyncDownloadsResponse(BaseModel):
    files: list[SyncDownloadLink] = Field(description="One per file asked, in order.")
    expires_at: int = Field(description="When the URLs stop working, unix time.")


class SyncJoinRequest(BaseModel):
    invite: str = Field(description="The invite code the authority's admin gave.")
    device_id: str = Field(description="This device's id (a UUID).")
    public_key: str = Field(
        description="This device's Ed25519 public key, base64 of its 32 bytes."
    )


class SyncJoinResponse(BaseModel):
    project_id: str = Field(description="The project's id, shared by every copy.")
    authority_key: str = Field(
        description="The authority's public key: it signs its answers to sign-ins."
    )
    device_name: str = Field(description="What the device was invited as.")


class SyncLoginRequest(BaseModel):
    device_id: str = Field(description="This device's id (a UUID).")
    public_key: str = Field(
        description="This device's Ed25519 public key, base64 of its 32 bytes."
    )


class SyncLoginStartedResponse(BaseModel):
    user_code: str = Field(
        description="The code the device shows; a person approves it on the authority."
    )
    device_code: str = Field(description="What the device polls with. Secret.")
    expires_at: int = Field(description="Unix seconds; after it the request is gone.")
    interval: int = Field(description="Seconds to wait between polls.")
    verify_url: str | None = Field(
        description="Where a person approves it, when the host has a page for that."
    )


class SyncLoginPendingResponse(BaseModel):
    status: str = Field(description="`pending`: nobody has approved it yet.")


class SyncSessionRequest(BaseModel):
    device_id: str = Field(description="The device signing in.")
    at: int = Field(description="Now, in unix seconds, as the device's clock says.")
    signature: str = Field(
        description="The device's signature over the session request (the "
        "authority's key, the device id and `at`)."
    )


class SyncSessionResponse(BaseModel):
    token: str = Field(description="Send as `Authorization: Bearer` until it expires.")
    expires_at: int = Field(description="When the token stops working, unix seconds.")
    signature: str = Field(
        description="The authority's signature over its answer to this request."
    )


class _Attempts:
    """Failed joins and sign-ins, per project and caller: past `LIMIT` a
    minute, it waits. An invite is far too long to guess; this keeps the log
    quiet. In memory: one process serves an authority. A host serving many
    projects counts each apart (the project is its database, which a host
    gives its own schema), so failures on one never slow another, and callers
    that share an address (behind a proxy) are slowed only on the project they
    failed on."""

    LIMIT = 10
    WINDOW = 60.0

    def __init__(self) -> None:
        self._failed: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    # Kept bounded: past this many callers, the expired are swept, and if
    # that is not enough the least recently failed go (down to 90%).
    MAX_KEYS = 10_000

    @staticmethod
    def _key(request: Request) -> tuple[str, str]:
        """The project (a hash of its database URL: a host puts each project's
        schema in it, and the URL may hold a password) and the caller."""
        host = request.client.host if request.client else ""
        url = current_project(request).config.db.url
        return hashlib.sha256(url.encode()).hexdigest(), host

    def _recent(self, host: tuple[str, str]) -> deque[float]:
        times = self._failed.setdefault(host, deque())
        while times and times[0] < time.monotonic() - self.WINDOW:
            times.popleft()
        return times

    def _sweep(self) -> None:
        cutoff = time.monotonic() - self.WINDOW
        for key in [k for k, t in self._failed.items() if not t or t[-1] < cutoff]:
            del self._failed[key]
        excess = len(self._failed) - self.MAX_KEYS * 9 // 10
        if excess > 0:
            for key in sorted(self._failed, key=lambda k: self._failed[k][-1])[:excess]:
                del self._failed[key]

    def check(self, request: Request) -> None:
        host = self._key(request)
        with self._lock:
            if len(self._recent(host)) >= self.LIMIT:
                raise HTTPException(
                    429, detail="Too many failed attempts: wait a minute"
                )
            if not self._failed[host]:
                del self._failed[host]

    def failed(self, request: Request) -> None:
        host = self._key(request)
        with self._lock:
            self._recent(host).append(time.monotonic())
            if len(self._failed) > self.MAX_KEYS:
                self._sweep()


_attempts = _Attempts()


def _serving(request: Request) -> int:
    """The protocol agreed with the caller, on a server set to serve."""
    try:
        serving = current_project(request).config_store.flag("sync", "serve")
    except ConfigError:
        serving = False
    if not serving:
        # Indistinguishable from there being nothing here, so a server that
        # is not an authority reveals nothing.
        raise HTTPException(404, detail="Not found")
    theirs = protocol_range(request.headers.get("x-civex-protocol"))
    protocol = agree(theirs) if theirs else None
    if protocol is None:
        # Structured, so the device can say which side to update in its own words.
        raise HTTPException(
            426,
            detail={
                "message": protocol_mismatch(theirs, "the device", "this server"),
                "protocol_min": PROTOCOL_MIN,
                "protocol_max": PROTOCOL_MAX,
            },
        )
    if protocol < SCOPED_PROTOCOL and not (
        current_project(request).permissions.read_scope().unrestricted
    ):
        # An older device cannot be told where the authority looked past what
        # it may not see (`through`), so it would read the same hidden tail at
        # every sync, and cannot learn of a collection it is given: it must
        # update before it syncs a project it may only partly read.
        raise HTTPException(
            426,
            detail={
                "message": "Syncing a project you can only partly read needs a "
                "newer civex on this device: update it.",
                "protocol_min": SCOPED_PROTOCOL,
                "protocol_max": PROTOCOL_MAX,
            },
        )
    return protocol


@dataclass
class Peer:
    ctx: AppContext
    who: Principal
    protocol: int  # the version agreed for this request


def peer(
    request: Request,
    # scope="function": the work is committed before the answer is sent. With
    # the default, the commit runs after, and a commit that then fails (the
    # database busy, a full disk) would still have told the device "done": it
    # would never send those changes again, and they would be lost.
    ctx: AppContext = Depends(get_ctx, scope="function"),
) -> Peer:
    """Who is calling: a signed-in device, on a server set to serve."""
    protocol = _serving(request)
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer ") or not auth[7:].strip():
        raise HTTPException(401, detail="Sign in first")
    try:
        who = ctx.authority_svc.authenticate(auth[7:].strip())
    except SyncError as e:
        raise HTTPException(e.status, detail=str(e))
    # Authenticated: end the transaction that did it, so no connection is held
    # while a body is read or the bucket is called (the work after it begins
    # its own, short, with the same deadlines: `civex.db.limits`).
    ctx.commit()
    return Peer(ctx, who, protocol)


def _outside_transaction(handler):
    """A route that moves file bytes or calls the bucket: no database
    connection is held across that (`AppContext.outside_transaction`)."""

    @functools.wraps(handler)
    def run(*args, **kwargs):
        # FastAPI passes the caller by keyword; a direct call may pass it
        # by position.
        call = kwargs.get("call") or next(a for a in args if isinstance(a, Peer))
        with call.ctx.outside_transaction():
            return handler(*args, **kwargs)

    return run


def _once(request: Request, attempt):
    """A join or sign-in: no token yet, so failures are counted."""
    _attempts.check(request)
    try:
        return attempt()
    except SyncError as e:
        _attempts.failed(request)
        # The reason as a header: `detail` stays the sentence older clients
        # print; a newer client reads the code.
        raise HTTPException(
            e.status,
            detail=str(e),
            headers={"X-Civex-Code": e.code} if e.code else None,
        )


@router.post("/join", response_model=SyncJoinResponse)
def join(
    body: SyncJoinRequest,
    request: Request,
    # A dependency, so a server that isn't serving says nothing more than 404,
    # whatever the body.
    _protocol: int = Depends(_serving),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Join with an invite: the device's public key is kept, the invite is
    used up, and the answer carries the authority's key."""
    joined = _once(
        request,
        lambda: ctx.device_keys.join(body.invite, body.device_id, body.public_key),
    )
    return SyncJoinResponse(**joined.to_dict())


@router.post("/device-login", response_model=SyncLoginStartedResponse)
def request_login(
    body: SyncLoginRequest,
    request: Request,
    _protocol: int = Depends(_serving),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Ask to join without an invite (capability `device_login`): the answer
    carries a short code for a person to approve on the authority, and what to
    poll with meanwhile (`GET /device-login/{device_code}`)."""
    started = _once(
        request,
        lambda: ctx.device_keys.request_login(body.device_id, body.public_key),
    )
    return SyncLoginStartedResponse(**started.to_dict())


@router.get(
    "/device-login/{device_code}",
    response_model=SyncJoinResponse,
    responses={202: {"model": SyncLoginPendingResponse}},
)
def poll_login(
    device_code: str,
    request: Request,
    _protocol: int = Depends(_serving),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Whether the request was approved: 202 while it waits, the same answer
    as a join once a person approved it, 410 once it was denied or expired."""
    joined = _once(request, lambda: ctx.device_keys.poll_login(device_code))
    if joined is None:
        return JSONResponse(status_code=202, content={"status": "pending"})
    return SyncJoinResponse(**joined.to_dict())


@router.post("/session", response_model=SyncSessionResponse)
def session(
    body: SyncSessionRequest,
    request: Request,
    # A dependency, so a server that isn't serving says nothing more than 404,
    # whatever the body.
    _protocol: int = Depends(_serving),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Sign in: a request signed with the device's key, for a token that
    expires in minutes."""
    grant = _once(
        request,
        lambda: ctx.device_keys.start_session(body.device_id, body.at, body.signature),
    )
    return SyncSessionResponse(**grant.to_dict())


@router.get("/hello", response_model=SyncHelloResponse)
def hello(call: Peer = Depends(peer)):
    """Say who this server is: its project, its latest number, whether it holds
    data. A device asks first, to decide whether to join, fill it, or stop."""
    hello = call.ctx.authority_svc.hello(call.who, call.protocol)
    return SyncHelloResponse(**hello.to_dict())


@router.post(
    "/push",
    response_model=SyncPushResponse,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/SyncPushRequest"}
                }
            },
        }
    },
)
async def push(request: Request, call: Peer = Depends(peer)):
    """Settle the changes a device made. Each is merged with what the authority
    holds, numbered, and answered; the answer is remembered, so a repeat (the
    device never heard) is answered the same way and nothing is done twice.

    The body (`SyncPushRequest`, optionally `Content-Encoding: gzip`) is read
    here, once the caller is known, so an anonymous caller never has anything
    inflated for it."""
    raw = await read_json_body(request)
    try:
        body = SyncPushRequest.model_validate_json(raw)
    except PydanticValidationError as e:
        raise HTTPException(
            422, detail=f"The push is malformed: {e.error_count()} errors"
        )
    return await run_in_threadpool(_settle_push, call, body)


def _settle_push(call: Peer, body: SyncPushRequest) -> SyncPushResponse:
    try:
        entries = [SyncEntry.from_dict(e) for e in body.entries]
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(422, detail=f"A change is malformed: {e}")
    try:
        result = call.ctx.authority_svc.push(call.who, entries)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    _tell_the_host(call, entries, result)
    return SyncPushResponse(**result.to_dict())


def _tell_the_host(call: Peer, entries: list[SyncEntry], result: PushResult) -> None:
    """`Project.push_accepted`, once the push is committed (the commit is
    forced here, ahead of the response, so the host is never told of a push
    that then fails to commit), and only when the push took something."""
    tell = call.ctx.project.push_accepted
    if tell is None:
        return
    report = PushAccepted.of(call.who, call.ctx.project.actor, entries, result)
    if report is None:
        return
    call.ctx.commit()
    try:
        tell(report)
    except Exception:  # a host's bookkeeping never fails a push that went in
        log.exception("push_accepted callback failed")


@router.get("/feed", response_model=SyncFeedResponse)
def feed(
    after: int = Query(default=0, ge=0, description="The last number the device has."),
    limit: int = Query(default=200, ge=1, le=500),
    mark: str | None = Query(
        default=None, max_length=32, description="`mark` of the page before."
    ),
    call: Peer = Depends(peer),
):
    """Everyone's changes past `after`, in the order the authority numbered them."""
    return SyncFeedResponse(**_feed_for(call, after, limit, mark).to_dict())


def _feed_for(call: Peer, after: int, limit: int, mark: str | None) -> FeedPage:
    """The feed as a device on the agreed protocol can read it (`entry_for`):
    on an older one, entries about a kind it doesn't know are left out and
    fields it doesn't know are cut. A page left empty while there is more is
    read past, so a run of such entries can't hold the device in place."""
    svc = call.ctx.authority_svc
    page = svc.feed(after, limit, mark)
    reset = page.reset
    if call.protocol >= PROTOCOL_MAX:
        return page
    while True:
        kept = [
            e
            for entry in page.entries
            if (e := entry_for(call.protocol, entry)) is not None
        ]
        if kept or not page.more or not page.entries:
            # (`mark` is of the last change read, sent or not: so is `through`)
            read = page.entries[-1].hub_seq if page.entries else None
            return FeedPage(
                kept, page.head_seq, page.more, page.through or read, page.mark, reset
            )
        page = svc.feed(page.entries[-1].hub_seq or after, limit)


@router.get("/snapshot/{kind}", response_model=SyncSnapshotResponse)
def snapshot(
    kind: str,
    after: str | None = Query(
        default=None, description="The previous page's `next`; omit for the first."
    ),
    limit: int = Query(default=200, ge=1, le=SNAPSHOT_PAGE_MAX),
    dataset: str | None = Query(
        default=None,
        description="Only this collection's own things (the collection, its "
        "records, their notes): how a device catches up on a collection it "
        "has been given access to since it last synced (protocol 5).",
    ),
    left_after: int | None = Query(
        default=None,
        ge=0,
        description="With `dataset`, for `record` and `note`: instead of the "
        "collection's own things, those of its records that left it after this "
        "feed number and that the caller can read where they are now (a device "
        "given the collection reads them, or it would never hold a record "
        "moved out of it while it could not read it; protocol 5).",
    ),
    call: Peer = Depends(peer),
):
    """One kind of thing as it is now, a page at a time, for a device joining
    the project: schema, field, dataset, view, dashboard, record (in that
    order). Only what the caller may read."""
    if kind not in kinds_for(call.protocol) and not (
        kind in NOT_SYNCED_KINDS and call.protocol <= NOT_SYNCED_AFTER
    ):
        raise HTTPException(422, detail=f"Unknown kind '{kind}'")
    try:
        wanted = None
        if dataset is not None:
            try:
                wanted = uuid.UUID(dataset)
            except ValueError:
                raise HTTPException(422, detail="Not a collection id")
        if left_after is not None and wanted is None:
            raise HTTPException(422, detail="`left_after` needs `dataset`")
        page = call.ctx.authority_svc.snapshot(kind, after, limit, wanted, left_after)
        page.items = [snapshot_for(call.protocol, kind, i) or {} for i in page.items]
        return SyncSnapshotResponse(**page.to_dict())
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.post("/files/missing", response_model=SyncFilesResponse)
def files_missing(body: SyncFilesRequest, call: Peer = Depends(peer)):
    """Which of these files the authority does not have: what a device uploads
    before the changes that cite them."""
    return SyncFilesResponse(missing=call.ctx.authority_svc.missing_files(body.sha256))


def _a_sha(sha256: str) -> None:
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise HTTPException(422, detail="Not a sha256")


def _stored_here(sha256: str, call: Peer) -> None:
    """Refuse a file of a kind this authority doesn't store ("Files this repo
    stores"), told by the names the records citing it give it (415, code
    `file_not_stored`: the device keeps it, and its records still sync)."""
    why = call.ctx.authority_svc.refuses_file(sha256)
    if why is not None:
        raise HTTPException(415, detail=why, headers={"X-Civex-Code": FILE_NOT_STORED})


def _check_stored_here(sha256: str, call: Peer) -> None:
    """`_stored_here`, with the transaction it opened ended before the body is
    read."""
    _stored_here(sha256, call)
    call.ctx.commit()


@router.put("/files/{sha256}", status_code=204)
async def upload_file(sha256: str, request: Request, call: Peer = Depends(peer)):
    """Store a file under its content hash. The bytes are hashed as they arrive;
    ones that don't match `sha256` are refused."""
    _a_sha(sha256)
    await run_in_threadpool(_check_stored_here, sha256, call)
    size = request.headers.get("content-length")
    try:
        # No transaction is open while the body arrives and the bucket is
        # called; the file is recorded in a short one of its own.
        with call.ctx.outside_transaction():
            ref = await call.ctx.file_svc.store_stream(
                request.stream(), sha256, int(size) if size and size.isdigit() else None
            )
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    # Committed now, not after the answer: a write lock held across the wait
    # for the next request would block a second upload (on SQLite, the loop).
    await run_in_threadpool(call.ctx.commit)
    if ref.sha256 != sha256:
        raise HTTPException(422, detail="The content does not match that hash")


# Files stored between commits of a pack (where the database has many writers).
PACK_COMMIT_FILES = 25


class _PackStream:
    """A pack's bytes read as framed files: `<sha256> <size>\n` and then that
    many bytes, again and again. Nothing is held but the chunk in hand, and a
    file's bytes are passed on as the slices of the chunks they arrived in (no
    copy)."""

    def __init__(
        self, stream: AsyncIterator[bytes], before_wait: Callable[[], Awaitable[None]]
    ) -> None:
        # `before_wait` is called before every wait for more bytes: what was
        # stored so far is committed there, so no write lock is held while
        # other requests run (on SQLite, a second pack waiting for it would
        # block the whole event loop, and with it the first).
        self._before_wait = before_wait
        self._it = stream.__aiter__()
        self._rest = memoryview(b"")
        self._left = 0
        self._eof = False

    async def _more(self) -> bool:
        """Make `_rest` non-empty; False at the end of the pack."""
        while not len(self._rest):
            if self._eof:
                return False
            await self._before_wait()
            try:
                self._rest = memoryview(await self._it.__anext__())
            except StopAsyncIteration:
                self._eof = True
        return True

    async def header(self) -> tuple[str, int] | None:
        """The next file's hash and size; None at the end of the pack."""
        line = bytearray()
        while True:
            if not await self._more():
                if line:
                    raise HTTPException(422, detail="The pack was cut short")
                return None
            at = bytes(self._rest[:129]).find(b"\n")
            if at >= 0:
                line += self._rest[:at]
                self._rest = self._rest[at + 1 :]
                break
            line += self._rest[:129]
            self._rest = self._rest[129:]
            if len(line) > 128:
                raise HTTPException(422, detail="Not a pack")
        sha, _, size = line.decode("ascii", "replace").partition(" ")
        if not size.isdigit():
            raise HTTPException(422, detail="Not a pack")
        self._left = int(size)
        return sha, int(size)

    async def body(self) -> AsyncIterator[bytes]:
        """The current file's bytes, exactly as many as its header said."""
        while self._left:
            if not await self._more():
                raise HTTPException(422, detail="The pack was cut short")
            chunk = self._rest[: self._left]
            self._rest = self._rest[len(chunk) :]
            self._left -= len(chunk)
            # A view, not a copy: hashing and writing take it as bytes.
            yield cast(bytes, chunk)

    async def skip(self) -> None:
        """Read past what is left of the current file."""
        async for _ in self.body():
            pass


@router.post("/files/pack", response_model=SyncPackResponse)
async def upload_pack(request: Request, call: Peer = Depends(peer)):
    """Many small files in one request (capability `file_packs`): the body is
    `<sha256> <size>\n` and the bytes, for each file in turn, read as it
    arrives. Every file is hashed and stored, and the answer says per file
    whether it went in, so one that fails (its bytes do not match its hash, a
    full drive) leaves the others stored."""
    files = call.ctx.file_svc
    # No transaction is held while the next bytes are awaited: before every
    # wait, what is stored is recorded where the batch is due, and whatever
    # transaction a lookup opened is ended (on SQLite the lock would also block
    # the event loop). Registrations are batched in memory, and written at the
    # latest every PACK_COMMIT_FILES files, and at the end. The database is
    # used on worker threads, one step at a time.
    one_writer = str(call.ctx.project.config.db.url).startswith("sqlite")
    stored = [0]

    def settle_now(force: bool) -> None:
        if stored[0] and (force or one_writer or stored[0] >= PACK_COMMIT_FILES):
            files.flush()
            stored[0] = 0
        if call.ctx.in_transaction():
            call.ctx.commit()

    async def settle(force: bool = False) -> None:
        due = stored[0] and (force or one_writer or stored[0] >= PACK_COMMIT_FILES)
        if due or call.ctx.in_transaction():
            await run_in_threadpool(settle_now, force)

    pack = _PackStream(request.stream(), settle)
    results: list[SyncPackedFile] = []
    lane = files.put_lane()
    with files.batched(), call.ctx.outside_transaction():
        try:
            if lane is not None:
                await _send_pack(pack, call, results, stored, lane, settle)
            else:
                await _store_pack(pack, call, results, stored)
        except VolumeUnavailableError as e:
            await settle(force=True)  # what was stored stays; the sender backs off
            raise volume_unavailable(e)
        await settle(force=True)
    return SyncPackResponse(results=results)


async def _store_pack(
    pack: _PackStream, call: Peer, results: list[SyncPackedFile], stored: list[int]
) -> None:
    total = 0
    while (head := await pack.header()) is not None:
        sha, size = head
        total += size
        if len(results) >= PACK_MAX_FILES or total > PACK_MAX_BYTES:
            raise HTTPException(413, detail="That pack is too big")
        error: str | None = None
        code: str | None = None
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            error = "Not a sha256"
        elif (
            why := await run_in_threadpool(call.ctx.authority_svc.refuses_file, sha)
        ) is not None:
            error, code = why, FILE_NOT_STORED
        elif size > PACK_FILE_MAX:
            error = "That file is too big for a pack"
        else:
            try:
                ref = await call.ctx.file_svc.store_stream(pack.body(), sha, size)
                stored[0] += 1
                if ref.sha256 != sha:
                    error = "The content does not match that hash"
            except VolumeUnavailableError:
                raise  # the drive, not the file: the whole pack is refused
        await pack.skip()  # whatever a refused file left unread
        results.append(
            SyncPackedFile(sha256=sha, stored=error is None, error=error, code=code)
        )


async def _send_pack(
    pack: _PackStream,
    call: Peer,
    results: list[SyncPackedFile],
    stored: list[int],
    lane: PutLane,
    settle: Callable[[], Awaitable[None]],
) -> None:
    """A pack into a bucket: each file is read and hashed here, in order, and
    then sent to its own key while the next is read (`PutLane`: so many at
    once, so many bytes in memory; a big one waits in a temporary file). Only
    bytes that hash to their name are sent. The answer for each is given once
    it has landed; a bucket that can't be reached fails the pack (507) once
    the files on their way have landed and been recorded."""
    total = 0
    waiting: dict[str, list[int]] = {}  # sent, not landed: where to answer

    async def landed() -> None:
        # (recording what landed is a database write: not on the event loop)
        for sha in await run_in_threadpool(lane.settled):
            stored[0] += 1
            for at in waiting.pop(sha, []):
                results[at] = SyncPackedFile(sha256=sha, stored=True)

    async def drain() -> None:
        while (oldest := lane.oldest()) is not None:
            await settle()
            await asyncio.wrap_future(oldest)
            await landed()

    async def make_room(size: int) -> None:
        while not lane.room(size):
            oldest = lane.oldest()
            assert oldest is not None
            await settle()  # nothing written stays open over the wait
            await asyncio.wrap_future(oldest)
            await landed()

    try:
        while (head := await pack.header()) is not None:
            sha, size = head
            total += size
            if len(results) >= PACK_MAX_FILES or total > PACK_MAX_BYTES:
                raise HTTPException(413, detail="That pack is too big")
            error: str | None = None
            code: str | None = None
            if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
                error = "Not a sha256"
            elif (
                why := await run_in_threadpool(call.ctx.authority_svc.refuses_file, sha)
            ) is not None:
                error, code = why, FILE_NOT_STORED
            elif size > PACK_FILE_MAX:
                error = "That file is too big for a pack"
            if error is not None:
                await pack.skip()
                results.append(
                    SyncPackedFile(sha256=sha, stored=False, error=error, code=code)
                )
                continue
            held = lane.holds(sha)
            if not held:
                await make_room(size)
            digest = hashlib.sha256()
            body: bytearray | None = None
            spool: Any = None
            if not held and lane.buffers(size):
                body = bytearray()
            elif not held:
                spool = tempfile.NamedTemporaryFile(
                    prefix="civex-pack-", suffix=".part", delete=False
                )
            try:
                async for chunk in pack.body():
                    digest.update(chunk)
                    if body is not None:
                        body += chunk
                    elif spool is not None:
                        await run_in_threadpool(spool.write, chunk)
            except BaseException:
                if spool is not None:
                    spool.close()
                    Path(spool.name).unlink(missing_ok=True)
                raise
            if spool is not None:
                spool.close()
            at = len(results)
            if digest.hexdigest() != sha:
                if spool is not None:
                    Path(spool.name).unlink(missing_ok=True)
                results.append(
                    SyncPackedFile(
                        sha256=sha,
                        stored=False,
                        error="The content does not match that hash",
                    )
                )
            elif held:
                results.append(SyncPackedFile(sha256=sha, stored=True))
            else:
                # Answered once it lands (a failure fails the whole pack).
                results.append(SyncPackedFile(sha256=sha, stored=False))
                waiting.setdefault(sha, []).append(at)
                lane.send(
                    sha, size, bytes(body) if body is not None else Path(spool.name)
                )
                body = None
            await landed()
            if lane.failed() is not None:
                break
        await drain()
        if (failure := lane.failed()) is not None:
            raise failure
    except BaseException:
        # What is on its way lands and is recorded, waited for without
        # holding the event loop (a cancelled wait falls back to blocking).
        try:
            await drain()
        except BaseException:
            lane.abandon()
            await landed()
        raise


def _direct_ready(call: Peer) -> None:
    if DIRECT_FILES not in call.ctx.features:
        raise FeatureUnavailableError(DIRECT_FILES)
    _needs_staged(call)


@router.post("/files/uploads", response_model=SyncUploadsResponse)
@_outside_transaction
def begin_uploads(body: SyncUploadsRequest, call: Peer = Depends(peer)):
    """Where to send up to FILE_BATCH_MAX files straight into storage, in one
    request (capability `direct_files`): for each, held already, refused, or a
    staging target and its ticket, as `POST /files/{sha256}/upload` answers
    for one. Then `POST /files/uploads/complete`."""
    _direct_ready(call)
    svc = call.ctx.file_svc
    shas = [f.sha256 for f in body.files]
    held = svc.exists_many(shas)
    held &= svc.readable_many(held)  # (one the device may not read: offered)
    out: list[SyncUploadOffer | None] = []
    wanted: list[int] = []
    for f in body.files:
        if f.sha256 in held:
            out.append(SyncUploadOffer(sha256=f.sha256, held=True))
        elif (why := call.ctx.authority_svc.refuses_file(f.sha256)) is not None:
            out.append(
                SyncUploadOffer(sha256=f.sha256, error=why, code=FILE_NOT_STORED)
            )
        else:
            wanted.append(len(out))
            out.append(None)
    asked = [(body.files[i].size, body.files[i].sha256) for i in wanted]
    try:
        offered = svc.upload_targets(asked)
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    for i, given in zip(wanted, offered):
        if given is None:
            raise FeatureUnavailableError(DIRECT_FILES)
        target, ticket = given
        out[i] = SyncUploadOffer(
            sha256=body.files[i].sha256, **target.to_dict(), ticket=ticket
        )
    return SyncUploadsResponse(files=[o for o in out if o is not None])


@router.post("/files/uploads/complete", response_model=SyncPackResponse)
@_outside_transaction
def complete_uploads(body: SyncUploadsCompleteRequest, call: Peer = Depends(peer)):
    """Many direct uploads are done (each named by its ticket): each is
    checked (size, then hash) and only then stored, several at once. The
    answer says per file whether it went in, as a pack's does; one that fails
    leaves the others stored. Asking again answers the same."""
    _direct_ready(call)
    try:
        answers = call.ctx.file_svc.complete_uploads(
            [
                (
                    f.ticket,
                    f.sha256,
                    f.filename or f.sha256,
                    [UploadedPart(p.number, p.etag) for p in f.parts],
                )
                for f in body.files
            ]
        )
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    call.ctx.commit()
    return SyncPackResponse(
        results=[
            SyncPackedFile(sha256=f.sha256, stored=True)
            if not isinstance(answer, Exception)
            else SyncPackedFile(sha256=f.sha256, stored=False, error=str(answer))
            for f, answer in zip(body.files, answers)
        ]
    )


@router.post("/files/downloads", response_model=SyncDownloadsResponse)
@_outside_transaction
def download_links(body: SyncDownloadsRequest, call: Peer = Depends(peer)):
    """Where to fetch up to FILE_BATCH_MAX files straight from storage, in one
    request (capability `direct_files`): a URL and size for each the caller
    may read; none for one the authority has not got or the caller may not
    read (the two look the same, as on `GET /files/{sha}`)."""
    if DIRECT_FILES not in call.ctx.features:
        raise FeatureUnavailableError(DIRECT_FILES)
    svc = call.ctx.file_svc
    wanted = list(dict.fromkeys(body.sha256))
    readable = svc.readable_many(wanted)
    try:
        sizes = svc.sizes_of([sha for sha in wanted if sha in readable])
        urls = svc.download_urls(list(sizes))
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    return SyncDownloadsResponse(
        files=[
            SyncDownloadLink(sha256=sha, size=sizes[sha], url=urls[sha])
            if sha in urls
            else SyncDownloadLink(sha256=sha)
            for sha in body.sha256
        ],
        expires_at=int(time.time()) + DOWNLOAD_LINK_SECONDS,
    )


def _parts_ready(call: Peer) -> None:
    if not call.ctx.file_svc.takes_parts:
        raise FeatureUnavailableError(FILE_PARTS)


@router.post("/files/{sha256}/parts", response_model=SyncPartsResponse)
def begin_parts(sha256: str, body: SyncPartsRequest, call: Peer = Depends(peer)):
    """Begin sending a big file in parts (capability `file_parts`), or pick up
    one begun before: which parts are already held, so only the rest go."""
    _a_sha(sha256)
    _parts_ready(call)
    _stored_here(sha256, call)
    part_size = max(body.part_size or FILE_PART_BYTES, FILE_PART_MIN)
    part_size = max(part_size, -(-body.size // MAX_FILE_PARTS))
    part_size = min(part_size, max(FILE_PART_MAX, -(-body.size // MAX_FILE_PARTS)))
    try:
        size, received = call.ctx.file_svc.begin_parts(sha256, body.size, part_size)
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    return SyncPartsResponse(part_size=size, received=received)


@router.put("/files/{sha256}/parts/{number}", status_code=204)
async def upload_part(
    sha256: str, number: int, request: Request, call: Peer = Depends(peer)
):
    """One part of a file begun with `POST /files/{sha256}/parts`, streamed to
    its place. Sent again, it replaces the one held."""
    _a_sha(sha256)
    _parts_ready(call)
    try:
        with call.ctx.outside_transaction():
            await call.ctx.file_svc.put_part(sha256, number, request.stream())
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)


@router.post("/files/{sha256}/parts/complete", status_code=204)
def complete_parts(
    sha256: str, body: SyncPartsCompleteRequest, call: Peer = Depends(peer)
):
    """Every part has gone: the authority checks they are all held and that
    the whole hashes to `sha256`, then stores it."""
    _a_sha(sha256)
    _parts_ready(call)
    try:
        call.ctx.file_svc.finish_parts(sha256, body.size, sha256)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    return Response(status_code=204)


@router.post(
    "/files/{sha256}/upload",
    response_model=SyncUploadTargetResponse,
    responses={204: {"description": "The authority has this file already."}},
)
@_outside_transaction
def upload_target(
    sha256: str, body: SyncUploadTargetRequest, call: Peer = Depends(peer)
):
    """Where to send a file's bytes so they go straight into the authority's
    storage, never through it (capability `direct_files`). 204 when it holds
    the file already; 501 when this authority streams files instead."""
    _a_sha(sha256)
    if DIRECT_FILES not in call.ctx.features:
        raise FeatureUnavailableError(DIRECT_FILES)
    _needs_staged(call)
    # (A file this device may not read is offered an upload like a missing one.)
    if call.ctx.file_svc.exists(sha256) and call.ctx.file_svc.readable(sha256):
        return Response(status_code=204)
    _stored_here(sha256, call)
    offered = call.ctx.file_svc.upload_target(body.size, sha256)
    if offered is None:
        raise FeatureUnavailableError(DIRECT_FILES)
    target, ticket = offered
    return SyncUploadTargetResponse(**target.to_dict(), ticket=ticket)


@router.post(
    "/files/{sha256}/upload/resume",
    response_model=SyncResumeUploadResponse,
    responses={410: {"description": "Storage no longer has the upload."}},
)
@_outside_transaction
def resume_upload(
    sha256: str, body: SyncResumeUploadRequest, call: Peer = Depends(peer)
):
    """Pick an upload in parts up again after it was interrupted or its URLs
    expired: which parts storage holds (send those no more) and fresh URLs
    for the rest, under the same ticket. 410 when storage has dropped the
    upload (or it was not in parts): ask for a new target instead."""
    _a_sha(sha256)
    if DIRECT_FILES not in call.ctx.features:
        raise FeatureUnavailableError(DIRECT_FILES)
    _needs_staged(call)
    try:
        resumed = call.ctx.file_svc.resume_upload(body.ticket, sha256)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    if resumed is None:
        raise HTTPException(410, detail="That upload is gone: send the file again")
    return SyncResumeUploadResponse(**resumed.to_dict())


def _needs_staged(call: Peer) -> None:
    """A device too old to finish an upload with its ticket is refused before
    it sends a byte (its upload could never be finished)."""
    if call.protocol < STAGED_PROTOCOL:
        raise HTTPException(
            426,
            detail={
                "message": "Sending files to this server needs a newer Civex "
                "Desktop on this computer: update it.",
                "protocol_min": STAGED_PROTOCOL,
                "protocol_max": PROTOCOL_MAX,
            },
        )


@router.post("/files/{sha256}/complete", status_code=204)
@_outside_transaction
def complete_upload(
    sha256: str, body: SyncCompleteUploadRequest, call: Peer = Depends(peer)
):
    """Tell the authority a direct upload is done: it checks what was staged
    against the ticket's size and the file's hash (storage's checksum, else a
    read back), and only then stores it. Asking again answers the same."""
    _a_sha(sha256)
    if DIRECT_FILES not in call.ctx.features:
        raise FeatureUnavailableError(DIRECT_FILES)
    _needs_staged(call)
    if not body.ticket:
        raise HTTPException(422, detail="An upload is finished with its ticket")
    try:
        call.ctx.file_svc.complete_upload(
            body.ticket,
            sha256,
            body.filename or sha256,
            [UploadedPart(p.number, p.etag) for p in body.parts],
        )
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    return Response(status_code=204)


@router.get("/files/{sha256}")
def download_file(sha256: str, call: Peer = Depends(peer)):
    """The bytes of a file the authority holds, for a device that was sent only
    the record that cites it: a 307 to storage when the authority offers
    `direct_files`, else the bytes."""
    svc = call.ctx.file_svc
    # Content only a collection this device may not read uses is not its to
    # have, however it learned the hash.
    svc.check_readable(sha256)
    if DIRECT_FILES in call.ctx.features:
        url = svc.download_url(sha256)
        if url:
            return RedirectResponse(url, status_code=307)
    try:
        path = svc.local_path(sha256)
        if path is not None:
            return FileResponse(path, media_type="application/octet-stream")
        chunks = svc.open_stream(sha256)  # (the lookups are made here)
    except (FileNotFoundError, VolumeUnavailableError):
        raise HTTPException(404, detail="That file is not here")
    # Nothing but the bytes is read from here on: no connection is held while
    # a slow device takes them.
    call.ctx.commit()
    return StreamingResponse(chunks, media_type="application/octet-stream")


class SyncSuspectResponse(BaseModel):
    held: bool = Field(description="The authority holds the file.")
    intact: bool = Field(
        description="Its copy hashes to its name (false: it was damaged and has "
        "been dropped; the devices that hold the file send it again)."
    )


# One check at a time per process, and a file once in a while: a check reads
# the whole file.
_suspect_lock = threading.Lock()
_suspected: dict[tuple[str, str], tuple[float, bool | None]] = {}
SUSPECT_RECHECK_SECONDS = 600.0


@router.post("/files/{sha256}/suspect", response_model=SyncSuspectResponse)
@_outside_transaction
def suspect_file(sha256: str, call: Peer = Depends(peer)):
    """A device downloaded this file and got bytes that do not hash to its
    name: the authority reads its own copy back, drops it if it is damaged (a
    device that holds the file then sends it again) and says what it found.
    One check at a time, and a file already checked in the last ten minutes
    answers as before."""
    _a_sha(sha256)
    now = time.monotonic()
    memo = (call.ctx.file_svc.project_key(), sha256)
    seen = _suspected.get(memo)
    if seen is not None and now - seen[0] < SUSPECT_RECHECK_SECONDS:
        found = seen[1]
    else:
        if not _suspect_lock.acquire(blocking=False):
            raise HTTPException(
                429,
                detail="Another file is being checked",
                headers={"Retry-After": "5"},
            )
        try:
            try:
                found = call.ctx.file_svc.recheck(sha256)
            except VolumeUnavailableError as e:
                raise volume_unavailable(e)
        finally:
            _suspect_lock.release()
        if len(_suspected) > 1000:
            _suspected.clear()
        _suspected[memo] = (now, found)
    return SyncSuspectResponse(held=found is not None, intact=found is not False)


@router.post(
    "/files/pack/download",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
@_outside_transaction
def download_pack(body: SyncPackAsk, call: Peer = Depends(peer)):
    """Many small files in one answer (capability `file_pack_downloads`). The
    answer is, for each hash asked (once), `<sha256> <size>\\n` and the bytes;
    `<sha256> absent\\n` when the authority has no such file or the caller may
    not read it (the two look the same, as they do on `GET /files/{sha}`); or
    `<sha256> big <size>\\n` when it is too big for a pack (or the pack is
    full), to be asked for alone, in ranges. A file only the caller's hidden
    collections use is never in a pack."""
    if DIRECT_FILES in call.ctx.features:
        # Bucket bytes never go through the host: each is a presigned download.
        raise FeatureUnavailableError(FILE_PACK_DOWNLOADS)
    svc = call.ctx.file_svc
    wanted = list(dict.fromkeys(body.sha256))
    held = list(svc.readable_many(wanted))
    try:
        sizes = svc.sizes_of(held)
    except VolumeUnavailableError as e:
        raise volume_unavailable(e)
    # Planned here, where the database is: the stream below touches only files.
    plan: list[tuple[str, int | None, Path | None, bool]] = []
    total = 0
    for sha in wanted:
        size = sizes.get(sha)
        if size is None:
            plan.append((sha, None, None, False))
        elif size > PACK_DOWNLOAD_FILE_MAX or total + size > PACK_DOWNLOAD_MAX_BYTES:
            plan.append((sha, size, None, False))
        else:
            total += size
            try:
                path = svc.local_path(sha)
            except (FileNotFoundError, VolumeUnavailableError):
                plan.append((sha, None, None, False))
                continue
            plan.append((sha, size, path, True))

    def head(sha: str, size: int | None, packed: bool) -> bytes:
        if size is None:
            return f"{sha} absent\n".encode("ascii")
        return f"{sha} {size if packed else f'big {size}'}\n".encode("ascii")

    # From a bucket the files are read ahead, several at once, within a byte
    # budget (`read_many`), and sent in order: one at a time, each would cost
    # the bucket's whole answer time.
    ahead = svc.read_many(
        [
            (sha, size)
            for sha, size, path, packed in plan
            if packed and size and not path
        ]
    )

    def frames():
        # File by file in small blocks: what is held is one block (or the
        # read-ahead's budget), whatever the size of the pack or of its files.
        try:
            for sha, size, path, packed in plan:
                yield head(sha, size, packed)
                if not (packed and size):
                    continue
                sent = 0
                if path is not None:
                    with path.open("rb") as f:
                        while block := f.read(PACK_BLOCK):
                            sent += len(block)
                            yield block
                elif ahead is not None:
                    got, reader = next(ahead)
                    if got != sha or reader is None:
                        raise OSError(f"{sha} could not be read")
                    with reader:
                        while block := reader.read(PACK_BLOCK):
                            sent += len(block)
                            yield block
                else:
                    for block in svc.stream(sha):
                        sent += len(block)
                        yield block
                if sent != size:  # it changed under us: cut the stream, not lie
                    raise OSError(f"{sha} is not {size} bytes here")
        finally:
            if ahead is not None:
                ahead.close()

    length = sum(
        len(head(sha, size, packed)) + (size or 0) * packed
        for sha, size, _, packed in plan
    )
    return StreamingResponse(
        frames(),
        media_type="application/octet-stream",
        headers={"Content-Length": str(length)},
    )


# -- the library: workflows shared through this authority ----------
# Kept as text and never loaded here (`domain/library.py`): a device publishes,
# a person on another computer installs. Reading needs only being a device;
# publishing needs the admin's leave and the `[sync] library` setting.


class LibraryItemBody(BaseModel):
    kind: str = Field(description="workflow.")
    name: str = Field(description="The file's name without its extension.")
    sha256: str = Field(description="The hash of `content`, as UTF-8.")
    size: int = Field(default=0, description="Its size in bytes.")
    binary: bool = Field(
        default=False,
        description="Not text: the bytes were sent by hash first "
        "(`PUT /files/{sha256}`), so there is no `content`.",
    )
    content: str | None = Field(
        default=None,
        description="The file's text. Absent for a file that is not text.",
        max_length=MAX_BYTES,
    )


class LibraryPublishRequest(BaseModel):
    items: list[LibraryItemBody] = Field(
        description="A workflow with the files of its own folder. Taken whole "
        "or not at all; new text becomes the next version.",
        max_length=MAX_BUNDLE,
    )


class LibraryListResponse(BaseModel):
    items: list[dict[str, Any]] = Field(
        description="The newest version of each item, without its text: kind, "
        "name, sha256, size, version, title, description, "
        "triggers, pins, published_by, published_at, and its history "
        "(every version)."
    )


class LibraryPublishResponse(LibraryListResponse):
    warnings: list[str] = Field(
        default_factory=list,
        description="What to know about what was stored.",
    )


def _library_call(call):
    try:
        return call()
    except NotAllowedError as e:
        raise HTTPException(403, detail=str(e))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


# -- reviews: what waits for the person behind this device -----------------


def _reviews_host(call: Peer):
    """The host's reviews (`workflows.hosted_runs.ListsReviews`), or None."""
    from civex.domain.features import HOSTED_RUNS
    from civex.workflows.hosted_runs import ListsReviews

    hosted = call.ctx.project.hosted_runs
    if HOSTED_RUNS in call.ctx.project.features and isinstance(hosted, ListsReviews):
        return hosted
    return None


class ReviewsResponse(BaseModel):
    items: list[WorkflowRunResponse] = Field(default_factory=list)


@router.get("/reviews", response_model=ReviewsResponse)
def reviews(call: Peer = Depends(peer)):
    """The runs waiting for the person this device belongs to: to be approved
    before they run, or to have their changes saved. Empty where the server
    keeps none."""
    hosted = _reviews_host(call)
    if hosted is None:
        return ReviewsResponse()
    return ReviewsResponse(
        items=[WorkflowRunResponse.from_host(r) for r in _library_call(hosted.reviews)]
    )


@router.post("/reviews/{run_id}/{decision}", response_model=WorkflowRunResponse)
def decide_review(run_id: str, decision: str, call: Peer = Depends(peer)):
    """Approve or reject one of `GET /reviews`."""
    if decision not in ("approve", "reject"):
        raise HTTPException(404, detail="Not found")
    hosted = _reviews_host(call)
    if hosted is None:
        raise HTTPException(404, detail="Nothing waits for review here.")
    act = hosted.approve if decision == "approve" else hosted.reject
    return WorkflowRunResponse.from_host(_library_call(lambda: act(run_id)))


@router.get("/library", response_model=LibraryListResponse)
def library(call: Peer = Depends(peer)):
    """The workflows shared through this server: the newest version
    of each, with its history, without its text."""
    items = call.ctx.library_svc.listing()
    return LibraryListResponse(items=[i.to_dict(with_content=False) for i in items])


@router.get("/library/{kind}/{name:path}")
def library_item(
    kind: str,
    name: str,
    version: int | None = Query(default=None, description="Omit for the newest."),
    call: Peer = Depends(peer),
) -> dict[str, Any]:
    """One version of a shared workflow, with its text."""
    return _library_call(
        lambda: call.ctx.library_svc.item(kind, name, version)
    ).to_dict()


_CODE_KINDS = (WORKFLOW, SCRIPT)


def _on_host(call: Peer) -> bool:
    """A host that keeps workflows in its library judges a publish by the
    person the device acts for (`EDIT_WORKFLOWS`), not by the device's own
    allowance, which is for a server with no people of its own."""
    from civex.domain.features import workflows_in_library

    return workflows_in_library(call.ctx.project.features)


def _require_edit_workflows(call: Peer) -> None:
    """On a host that keeps workflows in its library (`WORKFLOW_LIBRARY`), what
    a device publishes or withdraws changes what the host runs: the person the
    device acts for needs `EDIT_WORKFLOWS`, as saving in the editor does."""
    from civex.domain.features import workflows_in_library
    from civex.domain.permissions import EDIT_WORKFLOWS

    if workflows_in_library(call.ctx.project.features):
        call.ctx.project.permissions.require(EDIT_WORKFLOWS)


def _hosted_library_items(
    call: Peer, items: list[LibraryItemDTO]
) -> list[LibraryItemDTO]:
    """On such a host: refuse workflows and scripts without `EDIT_WORKFLOWS`."""
    if any(i.kind in _CODE_KINDS for i in items):
        _require_edit_workflows(call)
    return items


def _adopt_workflows(call: Peer, items: list[LibraryItemDTO]) -> None:
    """On a host that keeps workflows in its library, what a device publishes
    is a new version that waits for a person there to use it; a workflow new
    to the host arrives installed and off."""
    from civex.domain.features import workflows_in_library

    if not workflows_in_library(call.ctx.project.features):
        return
    for i in items:
        if i.kind == WORKFLOW:
            call.ctx.library_svc.adopt(i.name, call.who.name if call.who else None)


@router.post("/library", response_model=LibraryPublishResponse)
def publish(body: LibraryPublishRequest, call: Peer = Depends(peer)):
    """Publish to the library. Refused (403) unless the admin allowed this
    device (on a host: unless its person may edit workflows), and for a workflow's own files unless the server takes them; checked
    without being run, and taken whole or not at all."""
    items = [
        LibraryItemDTO(
            kind=i.kind,
            name=i.name,
            sha256=i.sha256,
            size=i.size,
            content=i.content,
            binary=i.binary,
        )
        for i in body.items
    ]
    items = _hosted_library_items(call, items)
    hosted = _on_host(call)
    if hosted:
        _require_edit_workflows(call)
    result = _library_call(
        lambda: call.ctx.library_svc.accept(call.who, items, by_person=hosted)
    )
    _adopt_workflows(call, items)
    return LibraryPublishResponse(**result.to_dict())


@router.delete("/library/{kind}/{name:path}", status_code=204)
def unpublish(
    kind: str,
    name: str,
    version: int | None = Query(
        default=None, description="One version; omit to remove every version."
    ),
    force: bool = Query(
        default=False,
        description="Kept for the CLI; a version is removed either way.",
    ),
    call: Peer = Depends(peer),
):
    """Take something out of the library. Copies already installed stay."""
    hosted = _on_host(call)
    if kind in _CODE_KINDS or hosted:
        _require_edit_workflows(call)
    _library_call(
        lambda: call.ctx.library_svc.withdraw(
            call.who, kind, name, version, force, by_person=hosted
        )
    )


__all__ = ["router"]
