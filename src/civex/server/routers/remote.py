"""Following an authority, from this project's side: connect, see how it is
going, sync now, pause, and settle conflicts. (What an authority offers to devices
is `/sync/v1`; this is for people.)"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any, Literal

from civex import __version__
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from civex import keys
from civex.context import AppContext
from civex.domain.exceptions import NotAllowedError, NotFoundError, ValidationError
from civex.domain.library import InstallPlan, LibraryItemDTO
from civex.domain.rates import eta_seconds
from civex.domain.sync import INVITE_HOURS, SENDING, SyncError, SyncProgress
from civex.domain.features import REMOTE_DIAL
from civex.domain.permissions import MANAGE_DEVICES
from civex.server.deps import allows, get_ctx, requires
from civex.server.models import WorkflowRunResponse
from civex.services import link_state
from civex.services.sync_jobs import sync_jobs
from civex.services.sync_service import HoldChange

router = APIRouter(prefix="/remote", tags=["sync"])


class SyncProgressResponse(BaseModel):
    phase: str = Field(description="copying, filling or history.")
    done: int = Field(description="Things (or history entries) done so far.")
    total: int | None = Field(description="Out of how many; null when not known.")
    kind: str | None = Field(
        default=None, description="The kind of thing it is on (schema, record...)."
    )
    bytes_done: int = Field(default=0, description="Downloading files: bytes so far.")
    rate: float = Field(
        default=0.0, description="Bytes over the wire per second, lately."
    )
    bytes_total: int | None = Field(
        default=None, description="Out of how many bytes, when that is known."
    )
    eta: float | None = Field(
        default=None, description="Seconds left at this rate; null when not known."
    )
    note: str | None = Field(
        default=None,
        description="One plain sentence on what is holding it up: a wait before "
        "trying again, a big file being finished, or uploads kept to a share of "
        "the connection.",
    )


class RemoteStatusResponse(BaseModel):
    configured: bool = Field(description="Whether this project follows an authority.")
    remote: str | None = Field(description="The authority's address.")
    project_id: str
    paused: bool = Field(description="The schedule is stopped; Sync now still works.")
    interval_seconds: int = Field(
        description="How often it looks for changes; 0 means only when asked."
    )
    upload_limit: str = Field(
        default="auto",
        description="How fast files go up in the background: auto, off, or "
        "megabytes per second.",
    )
    serving: bool = Field(description="This project is itself an authority.")
    pending: int = Field(description="Changes made here that have not been sent.")
    seeding: int = Field(
        description="Changes of a first upload that was interrupted and is still "
        "to be finished (it resumes on the next sync); 0 when none."
    )
    open_conflicts: int = Field(description="Values that did not go in as made.")
    last_synced_at: str | None
    last_error: str | None = Field(
        description="Why the last attempt failed, if it did."
    )
    last_error_at: str | None
    running: bool = Field(description="A sync is in progress right now.")
    download_files: str = Field(
        description="Which files this device keeps a copy of: all, or opened."
    )
    files_to_fetch: int = Field(
        description="Files records here cite that aren't on this computer yet."
    )
    files_missing: int = Field(
        default=0,
        description="Files records here cite that no drive here holds and the "
        "server said it hasn't got either (less any ignored), past the wait "
        "for the device that added them to upload them (`sync.arriving_hours`): "
        "missing everywhere, so not downloading. Never this computer's to "
        "send. `civex files missing` lists them.",
    )
    files_damaged: int = Field(
        default=0,
        description="Files the server sent with the wrong content: not stored, "
        "asked for again later (an hour, six hours, then daily) while the "
        "server checks its own copy.",
    )
    files_arriving: int = Field(
        default=0,
        description="Like `files_missing`, but a record citing them changed "
        "within `sync.arriving_hours`: the device that added them may still be "
        "uploading them.",
    )
    files_kept: int = Field(
        default=0,
        description="Files no drive here holds that the server hasn't got "
        "because their field is set not to upload to the host: kept on the "
        "devices that hold them, so neither missing nor arriving.",
    )
    files_not_here: int = Field(
        default=0,
        description="Files records here cite that no drive here holds and the "
        "server hasn't said it lacks: what keeping every file would download.",
    )
    earlier_history: bool = Field(
        default=False,
        description="This project was copied from a server that held history "
        "before it: Activity can read further back from the server "
        "(`GET /audit/earlier`), nothing of it is stored here.",
    )
    files_to_send: int = Field(
        default=0,
        description="Files records here cite that the server hasn't said it "
        "holds yet: still to be sent (or not sent yet because they can't be read "
        "here).",
    )
    files_waiting: FilesWaitingResponse | None = Field(
        default=None,
        description="Why files not on the server yet haven't gone; null when "
        "there are none.",
    )
    files_cancelled_up: int = Field(
        default=0,
        description="Uploads a person cancelled (`POST /remote/files/cancel`): "
        "the files stay here until sent again (`POST /remote/files/send`). Not "
        "in `files_to_send`.",
    )
    files_cancelled_down: int = Field(
        default=0,
        description="Downloads a person cancelled: the files stay on the server "
        "until fetched again (`POST /remote/files/fetch`) or opened.",
    )
    last_result: SyncResultResponse | None = Field(
        default=None,
        description="What the last sync run by this server did; null after a "
        "restart or before the first one.",
    )
    progress: SyncProgressResponse | None = Field(
        default=None,
        description="How far a long step has got while one runs here: copying "
        "the project from the authority or filling an empty one.",
    )
    files_progress: SyncProgressResponse | None = Field(
        default=None,
        description="Files going up to the server or coming down from it, which "
        "happens beside syncing, while it runs here.",
    )
    connecting: bool = Field(
        default=False, description="A connect started here is still running."
    )
    connect_error: str | None = Field(
        default=None, description="Why the last connect started here failed."
    )
    connect_error_kind: str | None = Field(
        default=None,
        description="`no_access` when the authority refused this computer; a person "
        "there has to let it in.",
    )
    connect_error_detail: str | None = Field(
        default=None,
        description="The technical text behind `connect_error`, for whoever needs it.",
    )
    version: str = Field(description="The civex this computer runs.")
    awaiting_approval: AwaitingApprovalResponse | None = Field(
        default=None,
        description="This computer asked to join and waits for a person to approve "
        "the code on the server.",
    )


class AwaitingApprovalResponse(BaseModel):
    code: str = Field(description="The code to approve on the server.")
    expires_at: int = Field(
        description="Unix seconds; the code stops working after it."
    )
    verify_url: str | None = Field(
        default=None,
        description="Where a person approves the code, when the server has a page "
        "for that.",
    )
    address: str | None = Field(
        default=None,
        description="The address being joined: an app opens `verify_url` only "
        "when it is on this address's origin.",
    )


class OfflineDriveFiles(BaseModel):
    volume: str = Field(description="The drive holding them.")
    files: int
    reason: str = Field(description="Why the drive can't be read, in its own words.")


class MissingFileGroupResponse(BaseModel):
    collection: str | None
    schema_name: str = Field(description="The kind of record.")
    field: str
    records: int
    files: int


class MissingFilesResponse(BaseModel):
    shas: list[str] = Field(
        description="Files records cite that this project never stored and "
        "nothing can supply (no copy here, none on the server)."
    )
    ignored: list[str] = Field(
        description="Those a person chose to stop hearing about."
    )
    groups: list[MissingFileGroupResponse] = Field(
        description="Where records cite them, by collection and field."
    )
    server_checked: bool = Field(
        description="False when the server could not be asked whether it has them."
    )


class MissingFilesRequest(BaseModel):
    shas: list[str] | None = Field(
        default=None, description="Which files; leave out for every one."
    )
    dry_run: bool = Field(default=False, description="Remove only: change nothing.")


class MissingFilesDone(BaseModel):
    count: int = Field(description="Files ignored or forgotten.")


class SkippedRecord(BaseModel):
    record_id: str
    name: str | None
    reason: str


class MissingFilesRemoved(BaseModel):
    changed: int = Field(description="Records the files were cleared from.")
    groups: list[MissingFileGroupResponse]
    skipped: list[SkippedRecord] = Field(
        description="Records left as they are (a required field would be empty)."
    )
    skipped_count: int


class FilesWaitingResponse(BaseModel):
    ready: int = Field(description="Files sending can move now.")
    offline: list[OfflineDriveFiles] = Field(
        description="Files only on drives that can't be read right now."
    )
    staying: int = Field(
        default=0,
        description="Files that stay on this computer because the server doesn't "
        "store files of their kind (their records sync).",
    )
    staying_kinds: list[str] = Field(
        default_factory=list,
        description="Those kinds, by extension (`.raw`; empty: no extension).",
    )


class SyncResultResponse(BaseModel):
    pulled: int = Field(description="Changes from others brought in.")
    pushed: int = Field(description="Changes of this project's that were sent.")
    conflicts: int = Field(description="Values that did not go in as made.")
    rejected: int = Field(description="Changes the authority refused.")
    server_version: str | None = Field(
        default=None, description="The civex the server runs, as it said."
    )
    notice: str | None = Field(
        default=None,
        description="What a person should know about the server: that it will stop "
        "accepting this civex at its next update.",
    )


class RemoteConnectRequest(BaseModel):
    url: str = Field(description="The authority's address.")
    invite: str | None = Field(
        default=None,
        description="The invite the authority's admin gave. Leave out when this "
        "computer has joined that address before (trying a connect again).",
    )


class RemoteConnectResponse(BaseModel):
    mode: str = Field(
        description="joined (became a copy), seeded (filled an empty authority), "
        "empty (both empty), resumed (already the same project), or approval: "
        "this computer asked to join and waits for a person to approve `code` "
        "on the server; connecting goes on by itself once they do."
    )
    code: str | None = Field(
        default=None, description="The code to approve on the server (mode approval)."
    )
    expires_at: int | None = Field(
        default=None, description="Unix seconds; the code stops working after it."
    )
    verify_url: str | None = Field(
        default=None,
        description="Where a person approves the code, when the server has a page "
        "for that (mode approval).",
    )


class RemoteUpdateRequest(BaseModel):
    paused: bool | None = Field(default=None, description="Stop or start the schedule.")
    interval_seconds: int | None = Field(
        default=None,
        ge=0,
        description="Seconds between looks for changes; 0 = never (only when asked).",
    )
    download_files: str | None = Field(
        default=None,
        description="Keep a copy of every file (all), or only of files opened "
        "or exported (opened).",
    )
    upload_limit: str | None = Field(
        default=None,
        description="How fast files go up in the background: auto (about 85% of "
        "what the connection carries), off, or megabytes per second.",
    )


class ConflictResponse(BaseModel):
    id: str
    kind: str = Field(description="conflict, rejected, edit_vs_delete or unfit.")
    entity_type: str
    entity_id: str
    field: str | None
    yours: Any = Field(description="The value this device set.")
    theirs: Any = Field(description="The value the authority kept.")
    base: Any = Field(
        default=None, description="What the value was before either side changed it."
    )
    theirs_actor: str | None = Field(
        default=None, description="Who wrote the value that stayed."
    )
    theirs_device: str | None = Field(
        default=None,
        description="The device their change came through (verified by the "
        "authority), when it came through one.",
    )
    theirs_at: str | None = Field(default=None, description="When they wrote it.")
    device_name: str | None
    message: str | None
    status: str = Field(description="open or resolved.")
    created_at: str
    resolved_at: str | None
    resolution: str | None = Field(
        description="mine, theirs, value, edited, delete or retry, once resolved."
    )
    record_name: str | None = Field(
        default=None, description="The record's name as it is now (records only)."
    )
    dataset_name: str | None = Field(default=None, description="Its collection.")
    schema_name: str | None = Field(default=None, description="Its schema.")
    field_label: str | None = Field(
        default=None, description="The field's label now; null if the field is gone."
    )
    dtype: str | None = Field(default=None, description="The field's type.")
    current: Any = Field(default=None, description="The value on the record now.")
    stale: bool = Field(
        default=False,
        description="The record's value is no longer the one that stayed: it changed "
        "again since, so putting yours back would overwrite something newer.",
    )
    record_deleted: bool = Field(
        default=False, description="The record is deleted (restore it first)."
    )
    takes: list[str] = Field(
        default_factory=list,
        description="What this can be settled with: theirs, mine, value, delete, retry "
        "(`edited` is also accepted for a clash, but is not a choice to offer).",
    )
    also_saved: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Other values the same edit set that did go in: field_label, value.",
    )
    attempted: str | None = Field(
        default=None,
        description="For a refused change or an edit that met a delete: what was "
        "tried (create, update or delete).",
    )
    changes: list[dict[str, Any]] = Field(
        default_factory=list,
        description="The fields that attempt set, for showing it on the record: "
        "field_id, field_name, field_label, dtype, before, after and current.",
    )
    sits_under: list[dict[str, Any]] = Field(
        default_factory=list,
        description="For a refused record that sits under deleted records here: "
        "those records (id, schema_name, name), topmost first. `restore_above` "
        "brings them back and sends the record again.",
    )


class ResolveRequest(BaseModel):
    take: str = Field(
        description="`theirs` keeps what the authority has (or lets a refused change "
        "go); `mine` puts your value back as a new edit; `value` puts the one in "
        "`value`; `delete` deletes a record that was deleted there; `retry` sends a "
        "refused change again from the record as it is now; `restore_above` brings back "
        "the deleted records a refused record sits under, then sends it again; "
        "`edited` closes a clash "
        "because the field was just set by hand on the record."
    )
    value: Any = Field(default=None, description="The value, for `take: value`.")
    force: bool = Field(
        default=False,
        description="Put the value back even though the record's value changed "
        "since the conflict was recorded.",
    )


class ResolveManyRequest(BaseModel):
    take: str = Field(
        description="How to settle each one: `theirs`, `mine`, `delete` or `retry` "
        "(see the single resolve). `value` is not offered: it needs a value each."
    )
    ids: list[str] | None = Field(
        default=None, description="Only these conflicts. Omit for all that match."
    )
    kind: str | None = Field(
        default=None,
        description="Only this kind: conflict, rejected, edit_vs_delete or unfit.",
    )
    record_id: str | None = Field(
        default=None, description="Only conflicts about this record."
    )
    force: bool = Field(
        default=False,
        description="For `mine`: put values back even where the record's value "
        "changed since.",
    )
    dry_run: bool = Field(
        default=False,
        description="Only count what would be settled; change nothing.",
    )


class ResolveFailure(BaseModel):
    id: str
    message: str


class ResolveManyResponse(BaseModel):
    done: int = Field(description="Settled (with `dry_run`, how many would be).")
    settled_ids: list[str] = Field(
        description="Which were settled (empty for `dry_run`); `reopen` takes them "
        "back if the way was `theirs`."
    )
    not_offered: int = Field(
        description="Left open because they don't offer that way of settling."
    )
    failed: list[ResolveFailure] = Field(
        description="Left open because they failed their checks; the rest were settled."
    )


class ReopenRequest(BaseModel):
    ids: list[str] = Field(description="Conflicts to open again.")


class ReopenResponse(BaseModel):
    reopened: int = Field(
        description="How many were opened again. Only conflicts settled with "
        "`theirs` can be: that changed nothing, so it can be taken back."
    )


def _uuids(values: list[str]) -> list[uuid.UUID]:
    try:
        return [uuid.UUID(v) for v in values]
    except ValueError:
        raise HTTPException(422, detail="Not a conflict id")


def _last_result() -> SyncResultResponse | None:
    r = sync_jobs.worker.last_report
    if r is None:
        return None
    return SyncResultResponse(
        pulled=r.pulled,
        pushed=r.pushed,
        conflicts=r.conflicts,
        rejected=r.rejected,
        server_version=r.server_version,
        notice=r.notice,
    )


def _progress_out(p: SyncProgress) -> SyncProgressResponse:
    """A step's progress with the time left and, in a sentence, what is holding
    it up (`link_state`)."""
    out = p.to_dict()
    out["eta"] = eta_seconds(p.rate, p.bytes_done, p.bytes_total)
    out["note"] = link_state.note(
        p.phase == SENDING, p.rate, p.bytes_done, p.bytes_total
    )
    return SyncProgressResponse(**out)


def _status(ctx: AppContext) -> RemoteStatusResponse:
    s = ctx.sync_svc.status()
    return RemoteStatusResponse(
        configured=s.configured,
        remote=s.remote,
        project_id=s.project_id,
        paused=s.paused,
        interval_seconds=s.interval_seconds,
        upload_limit=ctx.config.sync.upload_limit,
        serving=s.serving,
        pending=s.pending,
        seeding=s.seeding,
        open_conflicts=s.open_conflicts,
        last_synced_at=s.last_synced_at,
        last_error=s.last_error,
        last_error_at=s.last_error_at,
        running=s.running,
        download_files=s.download_files,
        files_to_fetch=s.files_to_fetch,
        files_missing=s.files_missing,
        files_damaged=s.files_damaged,
        files_arriving=s.files_arriving,
        files_kept=s.files_kept,
        files_not_here=s.files_not_here,
        earlier_history=s.earlier_history,
        files_to_send=s.files_to_send,
        files_cancelled_up=s.files_cancelled_up,
        files_cancelled_down=s.files_cancelled_down,
        files_waiting=(
            FilesWaitingResponse(
                ready=w.ready,
                offline=[
                    OfflineDriveFiles(volume=v, files=n, reason=r)
                    for v, n, r in w.offline
                ],
                staying=w.staying,
                staying_kinds=w.staying_kinds,
            )
            if (w := s.files_waiting)
            else None
        ),
        last_result=_last_result(),
        progress=(_progress_out(p) if (p := sync_jobs.progress) else None),
        files_progress=(_progress_out(f) if (f := sync_jobs.files_progress) else None),
        connecting=sync_jobs.connecting,
        connect_error=sync_jobs.connect_error,
        connect_error_kind=sync_jobs.connect_error_kind,
        connect_error_detail=sync_jobs.connect_error_detail,
        version=__version__,
        awaiting_approval=(
            AwaitingApprovalResponse(
                code=login.user_code,
                expires_at=login.expires_at,
                verify_url=login.verify_url,
                address=sync_jobs.connecting_to,
            )
            if (login := sync_jobs.awaiting) and sync_jobs.connecting
            else None
        ),
    )


def _refuse(e: SyncError) -> HTTPException:
    # Not reachable (try later) is a bad gateway; anything else is the request's.
    return HTTPException(502 if e.retryable else 400, detail=str(e))


@router.get(
    "", dependencies=[requires(REMOTE_DIAL)], response_model=RemoteStatusResponse
)
def status(ctx: AppContext = Depends(get_ctx)):
    """How this project stands with its authority."""
    return _status(ctx)


class RemoteKnownResponse(BaseModel):
    joined: bool | None = Field(
        description="This project's device is known to that address, so connecting "
        "needs no approval. Null when that could not be checked (unreachable, "
        "refused, busy): nothing is promised either way."
    )


@router.get(
    "/known",
    response_model=RemoteKnownResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def known(url: str, ctx: AppContext = Depends(get_ctx)):
    """Whether this project's device is known to the authority at `url`."""
    try:
        return RemoteKnownResponse(joined=not ctx.sync_svc.needs_approval(url, None))
    except SyncError:
        return RemoteKnownResponse(joined=None)  # can't ask: nothing to promise


@router.post(
    "/connect",
    response_model=RemoteConnectResponse,
    status_code=202,
    dependencies=[requires(REMOTE_DIAL)],
)
def connect(body: RemoteConnectRequest, ctx: AppContext = Depends(get_ctx)):
    """Point this project at an authority. An empty project becomes a copy of
    it; a project with data fills an empty authority; two with data are refused.

    The address, the invite and who holds data are checked before this answers
    (an invite is used up here: this computer joins the authority), so a
    mistake is said at once. Copying can take a long time, so it then runs in
    the background: `GET /remote` says how far it has got (`progress`), and why
    it stopped if it did (`connect_error`)."""
    try:
        if ctx.sync_svc.needs_approval(body.url, body.invite):
            # No invite and this project's device is not known there (never
            # joined, joined for another project, revoked): ask to join, wait for a person to
            # approve the code in the background, then connect.
            started = ctx.sync_svc.request_login(body.url)
            sync_jobs.start_connect(body.url, login=started)
            return RemoteConnectResponse(
                mode="approval",
                code=started.user_code,
                expires_at=started.expires_at,
                verify_url=started.verify_url,
            )
        mode = ctx.sync_svc.check_connect(body.url, body.invite)
        sync_jobs.start_connect(body.url)
    except SyncError as e:
        raise _refuse(e)
    return RemoteConnectResponse(mode=mode)


@router.post(
    "/connect/cancel",
    response_model=RemoteStatusResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def cancel_connect(ctx: AppContext = Depends(get_ctx)):
    """Stop a connect under way: waiting for approval ends at once, a copy at
    its next step (what it had copied stays, and connecting again resumes it).
    The remote it set is cleared. Nothing to stop is not an error."""
    sync_jobs.cancel_connect()
    return _status(ctx)


@router.post(
    "/disconnect",
    response_model=RemoteStatusResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def disconnect(ctx: AppContext = Depends(get_ctx)):
    """Stop following the authority. The data here stays."""
    ctx.sync_svc.disconnect()
    ctx.commit()
    return _status(ctx)


@router.post("/sync", status_code=202, dependencies=[requires(REMOTE_DIAL)])
def sync_now(ctx: AppContext = Depends(get_ctx)):
    """Ask for a sync now. It runs in the background; `GET /remote` shows how it went."""
    if not ctx.sync_svc.configured:
        raise HTTPException(400, detail="This project is not following an authority")
    sync_jobs.sync_now()
    return {"requested": True}


class FilesChosenRequest(BaseModel):
    sha256: list[str] | None = Field(
        default=None,
        description="Cancelled files to move again (by hash): their cancel is "
        "lifted. Absent: a cancel stays.",
    )
    cancelled: bool = Field(
        default=False,
        description="Lift every cancel this way (send or fetch the cancelled "
        "files too).",
    )


def _lifted(change: HoldChange) -> dict[str, Any]:
    return {"requested": True, "lifted": change.changed, "unknown": change.unknown}


def _lift(
    lift: Callable[[list[str] | None], HoldChange], body: FilesChosenRequest | None
) -> HoldChange:
    """What the body asks to lift: every cancel, those named, or none."""
    if body is not None and body.cancelled:
        return lift(None)
    if body is not None and body.sha256:
        return lift(body.sha256)
    return lift([])


class CancelFilesRequest(BaseModel):
    sha256: list[str] = Field(description="The files whose transfer to cancel.")
    direction: Literal["up", "down"] | None = Field(
        default=None,
        description="up or down; null: a file on this computer is an upload, "
        "one not here a download.",
    )


@router.post("/files/send", status_code=202, dependencies=[requires(REMOTE_DIAL)])
def send_files_now(
    body: FilesChosenRequest | None = None, ctx: AppContext = Depends(get_ctx)
):
    """Send the files the authority lacks now. A cancelled upload stays
    cancelled unless named in `sha256`, or `cancelled` lifts every one (an
    unknown hash is listed in `unknown`). Files go on their own, beside
    syncing (a sync moves records only); `GET /remote` shows how far it has
    got."""
    if not ctx.sync_svc.fetches_files:
        raise HTTPException(400, detail="This project is not following an authority")
    change = _lift(ctx.sync_svc.send_again, body)
    sync_jobs.send_now()
    return _lifted(change)


@router.post("/files/fetch", status_code=202, dependencies=[requires(REMOTE_DIAL)])
def fetch_files_now(
    body: FilesChosenRequest | None = None, ctx: AppContext = Depends(get_ctx)
):
    """Download the files this computer keeps now. A cancelled download stays
    cancelled unless named in `sha256`, or `cancelled` lifts every one."""
    if not ctx.sync_svc.fetches_files:
        raise HTTPException(400, detail="This project is not following an authority")
    change = _lift(ctx.sync_svc.fetch_again, body)
    sync_jobs.fetch_now(ctx.sync_svc.files_to_try())
    return _lifted(change)


@router.post("/files/cancel", dependencies=[requires(REMOTE_DIAL)])
def cancel_files(body: CancelFilesRequest, ctx: AppContext = Depends(get_ctx)):
    """Cancel these files' transfers: an upload stops at its next part and the
    file stays here, a download stops and the file stays on the server, until
    sent or fetched again. Nothing is deleted."""
    if not ctx.sync_svc.fetches_files:
        raise HTTPException(400, detail="This project is not following an authority")
    change = ctx.sync_svc.cancel_files(body.sha256, body.direction)
    return {"cancelled": change.changed, "unknown": change.unknown}


@router.post("/files/stop", dependencies=[requires(REMOTE_DIAL)])
def stop_all_files(ctx: AppContext = Depends(get_ctx)):
    """Cancel every upload and download queued now (those under way stop at
    their next part). Files added later move as usual."""
    if not ctx.sync_svc.fetches_files:
        raise HTTPException(400, detail="This project is not following an authority")
    up, down = ctx.sync_svc.stop_all_files()
    return {"uploads": up, "downloads": down}


# -- reviews waiting on the server for the person this computer belongs to ---


def _server_reviews(ctx: AppContext, act):  # noqa: ANN001
    """Ask the server this project follows. Not following one, or not
    reachable: None (the page shows nothing)."""
    if not ctx.sync_svc.configured:
        return None
    try:
        transport = ctx.sync_svc.transport()
    except SyncError:
        return None
    try:
        return act(transport)
    except SyncError as e:
        if e.status in (403, 404, 409, 422):
            raise HTTPException(e.status, detail=str(e)) from e
        return None
    finally:
        close = getattr(transport, "close", None)
        if close is not None:
            close()


@router.get(
    "/reviews",
    response_model=list[WorkflowRunResponse],
    dependencies=[requires(REMOTE_DIAL)],
)
def server_reviews(ctx: AppContext = Depends(get_ctx)):
    """Runs on the server waiting for you: to be approved before they run, or
    to have their changes saved. Empty when offline or not connected."""
    try:
        got = _server_reviews(ctx, lambda t: t.reviews())
    except HTTPException:  # not signed in there, say: nothing to show
        got = None
    return [WorkflowRunResponse.model_validate(r) for r in got or []]


@router.post(
    "/reviews/{run_id}/{decision}",
    response_model=WorkflowRunResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def decide_server_review(
    run_id: str, decision: str, ctx: AppContext = Depends(get_ctx)
):
    """Approve or reject one of them on the server."""
    if decision not in ("approve", "reject"):
        raise HTTPException(404, detail="Not found")
    got = _server_reviews(ctx, lambda t: t.decide_review(run_id, decision == "approve"))
    if got is None:
        raise HTTPException(503, detail="The server can't be reached.")
    return WorkflowRunResponse.model_validate(got)


def _missing_response(report) -> MissingFilesResponse:  # noqa: ANN001
    return MissingFilesResponse(
        shas=report.shas,
        ignored=report.ignored,
        groups=[
            MissingFileGroupResponse(
                collection=g.collection,
                schema_name=g.schema,
                field=g.field,
                records=g.records,
                files=g.files,
            )
            for g in report.groups
        ],
        server_checked=report.server_checked,
    )


@router.get(
    "/files/missing",
    response_model=MissingFilesResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def missing_files(ctx: AppContext = Depends(get_ctx)):
    """Files records cite that this project never stored and nothing can supply,
    by collection and field."""
    try:
        return _missing_response(ctx.sync_svc.missing_files())
    except SyncError as e:
        raise _refuse(e)


@router.post(
    "/files/missing/ignore",
    response_model=MissingFilesDone,
    dependencies=[requires(REMOTE_DIAL)],
)
def ignore_missing_files(body: MissingFilesRequest, ctx: AppContext = Depends(get_ctx)):
    """Stop warning about these missing files (the records keep citing them)."""
    try:
        return MissingFilesDone(count=ctx.sync_svc.ignore_missing(body.shas))
    except SyncError as e:
        raise _refuse(e)


@router.post(
    "/files/missing/unignore",
    response_model=MissingFilesDone,
    dependencies=[requires(REMOTE_DIAL)],
)
def unignore_missing_files(
    body: MissingFilesRequest, ctx: AppContext = Depends(get_ctx)
):
    """Warn about ignored files again."""
    shas = (
        body.shas if body.shas is not None else sorted(ctx.sync_svc.ignored_missing())
    )
    return MissingFilesDone(count=ctx.sync_svc.unignore_missing(shas))


@router.post(
    "/files/missing/remove",
    response_model=MissingFilesRemoved,
    dependencies=[requires(REMOTE_DIAL)],
)
def remove_missing_files(body: MissingFilesRequest, ctx: AppContext = Depends(get_ctx)):
    """Clear these missing files from the records citing them: ordinary edits
    (history, sync), one event in Activity. A record whose required field would
    be left empty is left as it is and named."""
    try:
        result = ctx.sync_svc.remove_missing(body.shas, dry_run=body.dry_run)
    except SyncError as e:
        raise _refuse(e)
    return MissingFilesRemoved(
        changed=result.changed,
        groups=[
            MissingFileGroupResponse(
                collection=g.collection,
                schema_name=g.schema,
                field=g.field,
                records=g.records,
                files=g.files,
            )
            for g in result.groups
        ],
        skipped=[
            SkippedRecord(record_id=str(s.record_id), name=s.name, reason=s.reason)
            for s in result.skipped
        ],
        skipped_count=result.skipped_count,
    )


@router.patch(
    "", dependencies=[requires(REMOTE_DIAL)], response_model=RemoteStatusResponse
)
def update(body: RemoteUpdateRequest, ctx: AppContext = Depends(get_ctx)):
    """Pause or resume the schedule, change how often it looks, or choose which
    files this device keeps a copy of."""
    if body.paused is not None:
        ctx.sync_svc.set_paused(body.paused)
    if body.interval_seconds is not None:
        ctx.sync_svc.set_interval(body.interval_seconds)
    if body.upload_limit is not None:
        ctx.sync_svc.set_upload_limit(body.upload_limit)
    if body.download_files is not None:
        ctx.sync_svc.set_download_files(body.download_files)
        if body.download_files == "all" and ctx.sync_svc.fetches_files:
            sync_jobs.fetch_now(ctx.sync_svc.files_to_try())
    return _status(ctx)


@router.get(
    "/conflicts",
    dependencies=[requires(REMOTE_DIAL)],
    response_model=list[ConflictResponse],
)
def conflicts(
    status: str | None = Query(default="open", description="open, resolved, or all."),
    record: str | None = Query(
        default=None, description="Only conflicts about this record or thing."
    ),
    ctx: AppContext = Depends(get_ctx),
):
    """Values that did not go in as made, with both sides."""
    found = ctx.sync_svc.conflicts(
        None if status in (None, "all") else status,
        _uuids([record])[0] if record else None,
    )
    return [ConflictResponse(**c.to_dict()) for c in found]


@router.post(
    "/conflicts/{conflict_id}/resolve",
    dependencies=[requires(REMOTE_DIAL)],
    response_model=RemoteStatusResponse,
)
def resolve(conflict_id: str, body: ResolveRequest, ctx: AppContext = Depends(get_ctx)):
    """Settle a conflict. Putting a value back is an ordinary edit (checked, in the
    history, synced); it answers 409 with what is there now when the record's value
    changed since the conflict was recorded, unless `force`."""
    try:
        cid = uuid.UUID(conflict_id)
    except ValueError:
        raise HTTPException(422, detail="Not a conflict id")
    ctx.sync_svc.resolve_conflict(cid, body.take, body.value, body.force)
    ctx.commit()
    if body.take == "retry":
        sync_jobs.sync_now()  # the answer settles it: ask for it now
    return _status(ctx)


@router.post(
    "/conflicts/resolve-many",
    dependencies=[requires(REMOTE_DIAL)],
    response_model=ResolveManyResponse,
)
def resolve_many(body: ResolveManyRequest, ctx: AppContext = Depends(get_ctx)):
    """Settle every open conflict that matches (the given ids, kind and record; all
    of them if none is given) the same way, in one request. Conflicts that don't
    offer that way, or fail their checks, stay open and are counted or listed: the
    rest are still settled. `dry_run` only counts."""
    if body.take == "value":
        raise HTTPException(422, detail="`value` needs a value for each conflict")
    report = ctx.sync_svc.resolve_many(
        body.take,
        ids=_uuids(body.ids) if body.ids is not None else None,
        kind=body.kind,
        entity_id=_uuids([body.record_id])[0] if body.record_id else None,
        force=body.force,
        dry_run=body.dry_run,
    )
    ctx.commit()
    return ResolveManyResponse(
        done=report.done,
        settled_ids=[str(i) for i in report.settled],
        not_offered=report.not_offered,
        failed=[ResolveFailure(id=str(i), message=m) for i, m in report.failed],
    )


@router.post(
    "/conflicts/reopen",
    dependencies=[requires(REMOTE_DIAL)],
    response_model=ReopenResponse,
)
def reopen(body: ReopenRequest, ctx: AppContext = Depends(get_ctx)):
    """Open conflicts again that were settled with `theirs` (an undo: that choice
    changed nothing). Others are ignored; undo those from Activity."""
    n = ctx.sync_svc.reopen_conflicts(_uuids(body.ids))
    ctx.commit()
    return ReopenResponse(reopened=n)


# -- this project as an authority ------------------------------------------------
# What `civex sync authority` and `civex sync device` do, for the app: the same
# service calls, so the two can't differ.


class DeviceResponse(BaseModel):
    name: str
    device_id: str = Field(
        description="The id the device chose when it joined (what it signs in "
        "as): stable where the name may be reused, so a host can match by it."
    )
    fingerprint: str = Field(
        description="Its key's short code, as `civex sync device list` shows it."
    )
    created_at: str = Field(description="When it joined.")
    last_seen_at: str | None = Field(
        description="When it last signed in; null if never."
    )
    revoked: bool = Field(description="It can no longer sign in.")
    may_publish: bool = Field(
        default=False,
        description="It may publish workflows to the library.",
    )


class InviteResponse(BaseModel):
    name: str = Field(description="The device it is for.")
    created_at: str
    expires_at: str


class LoginResponse(BaseModel):
    code: str = Field(
        description="The code the device shows; approve or deny it by this."
    )
    fingerprint: str = Field(description="The device's key's short code, to compare.")
    requested_at: str
    expires_at: str


class ApproveLoginRequest(BaseModel):
    name: str = Field(description="What to call the device.")


class AuthorityResponse(BaseModel):
    serving: bool = Field(description="This project accepts devices.")
    fingerprint: str | None = Field(
        description="This authority's key's short code; null until it first invites."
    )
    devices: list[DeviceResponse] = Field(description="The devices that joined.")
    invites: list[InviteResponse] = Field(
        description="Invites not used yet and not expired."
    )
    logins: list[LoginResponse] = Field(
        default_factory=list,
        description="Devices asking to join without an invite, waiting for a person "
        "to approve the code they show.",
    )
    library: str = Field(
        default="workflows",
        description="What devices allowed to publish may share through this "
        "server's library: off, workflows, or all (a workflow's own files too, which are code).",
    )
    stores_files: str = Field(
        default="",
        description="Files this repo stores: the kinds of file it keeps, written "
        "as a file field's accepted types are (`.raw,image/*`); empty: every file. "
        "Devices keep files of other kinds to themselves.",
    )


class AuthorityUpdateRequest(BaseModel):
    serving: bool | None = Field(
        default=None, description="Accept devices, or stop accepting them."
    )
    library: str | None = Field(
        default=None, description="off, workflows or all: what the library takes."
    )
    stores_files: str | None = Field(
        default=None,
        description="The kinds of file this repo stores from now on (`.raw,image/*`; "
        "empty: every file). Nothing already stored is removed.",
    )


class DevicePublishRequest(BaseModel):
    allowed: bool = Field(description="May it publish to the library.")


class InviteRequest(BaseModel):
    name: str = Field(description="What to call the device.")
    hours: int = Field(default=INVITE_HOURS, description="How long the invite works.")


class InvitedResponse(AuthorityResponse):
    invite: str = Field(
        description="The invite, for the device to connect with. Shown once: "
        "only its hash is kept. It works once."
    )


def _authority(ctx: AppContext) -> AuthorityResponse:
    keys_svc = ctx.device_keys
    return AuthorityResponse(
        serving=ctx.sync_svc.status().serving,
        fingerprint=keys_svc.fingerprint() if keys_svc.has_key() else None,
        devices=[
            DeviceResponse(
                name=d.name,
                device_id=d.device_id,
                fingerprint=keys.fingerprint(d.public_key),
                created_at=d.created_at,
                last_seen_at=d.last_seen_at,
                revoked=d.revoked_at is not None,
                may_publish=d.may_publish,
            )
            for d in keys_svc.list_devices()
        ],
        invites=[
            InviteResponse(
                name=i.name, created_at=i.created_at, expires_at=i.expires_at
            )
            for i in keys_svc.pending_invites()
        ],
        logins=[
            LoginResponse(
                code=r.user_code,
                fingerprint=keys.fingerprint(r.public_key),
                requested_at=r.created_at,
                expires_at=r.expires_at,
            )
            for r in keys_svc.pending_logins()
        ],
        library=ctx.sync_svc.library_mode,
        stores_files=ctx.sync_svc.file_rule().accept,
    )


@router.get(
    "/authority",
    response_model=AuthorityResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def authority(ctx: AppContext = Depends(get_ctx)):
    """Whether this project accepts devices, the devices that joined, and the
    invites waiting."""
    return _authority(ctx)


@router.patch(
    "/authority",
    response_model=AuthorityResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def update_authority(body: AuthorityUpdateRequest, ctx: AppContext = Depends(get_ctx)):
    """Start or stop accepting devices (the devices stay on record), and say
    what the library takes from them."""
    try:
        if body.library is not None:
            ctx.sync_svc.set_library(body.library)
        if body.stores_files is not None:
            ctx.sync_svc.set_stores_files(body.stores_files)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    if body.serving is not None:
        ctx.sync_svc.set_serving(body.serving)
    return _authority(ctx)


@router.post(
    "/authority/invites",
    response_model=InvitedResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def invite_device(body: InviteRequest, ctx: AppContext = Depends(get_ctx)):
    """Invite a device. The answer is the only time the invite is shown."""
    try:
        _, code = ctx.device_keys.invite(body.name, body.hours)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    ctx.commit()
    return InvitedResponse(**_authority(ctx).model_dump(), invite=code)


@router.post(
    "/authority/invites/{name}/cancel",
    response_model=AuthorityResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def cancel_invite(name: str, ctx: AppContext = Depends(get_ctx)):
    """Cancel a device's invite before it is used."""
    if not ctx.device_keys.cancel_invite(name):
        raise HTTPException(404, detail=f"No invite waiting for {name}")
    ctx.commit()
    return _authority(ctx)


@router.post(
    "/authority/logins/{code}/approve",
    response_model=AuthorityResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def approve_login(
    code: str, body: ApproveLoginRequest, ctx: AppContext = Depends(get_ctx)
):
    """Let in the device showing this code, as `name`. It is a device from now
    on, exactly as if it had joined with an invite."""
    try:
        ctx.device_keys.approve_login(code, body.name)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    ctx.commit()
    return _authority(ctx)


@router.post(
    "/authority/logins/{code}/deny",
    response_model=AuthorityResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def deny_login(code: str, ctx: AppContext = Depends(get_ctx)):
    """Turn away the device showing this code."""
    if not ctx.device_keys.deny_login(code):
        raise HTTPException(404, detail=f"No device is waiting with the code {code}")
    ctx.commit()
    return _authority(ctx)


@router.post(
    "/authority/devices/{name}/revoke",
    response_model=AuthorityResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def revoke_device(name: str, ctx: AppContext = Depends(get_ctx)):
    """Stop a device syncing, at once: its session is refused from now on."""
    if not ctx.device_keys.revoke_device(name):
        raise HTTPException(404, detail=f"No active device named {name}")
    ctx.commit()
    return _authority(ctx)


@router.post(
    "/authority/devices/{name}/publish",
    response_model=AuthorityResponse,
    dependencies=[allows(MANAGE_DEVICES)],
)
def allow_publish(
    name: str, body: DevicePublishRequest, ctx: AppContext = Depends(get_ctx)
):
    """Let a device publish to the library, or stop it."""
    if not ctx.device_keys.allow_publish(name, body.allowed):
        raise HTTPException(404, detail=f"No active device named {name}")
    ctx.commit()
    return _authority(ctx)


# -- the library: shared workflows --------------------------------
# The same calls whether this project is the authority (its own library) or
# follows one (the authority's), so the authority installs like any device.


class LibraryVersionResponse(BaseModel):
    version: int
    sha256: str
    published_by: str | None = None
    published_at: str | None = None
    pins: dict[str, int] = Field(
        default_factory=dict,
        description="A workflow: the version of each of its own files it was published with.",
    )


class LibraryItemResponse(BaseModel):
    kind: str = Field(description="workflow.")
    name: str
    filename: str
    sha256: str
    size: int
    version: int = Field(description="This version's number (the newest in a list).")
    title: str | None = Field(default=None, description="A workflow's own name.")
    description: str | None = None
    pins: dict[str, int] = Field(
        default_factory=dict,
        description="A workflow: the version of each of its own files it was published with.",
    )
    triggers: list[str] = Field(
        default_factory=list, description="A workflow: what starts it by itself."
    )
    published_by: str | None = None
    published_at: str | None = None
    history: list[LibraryVersionResponse] = Field(
        default_factory=list, description="Every version, newest first."
    )
    here: str | None = Field(
        default=None,
        description="On this computer, against this version: absent, same, older "
        "(an earlier version from the library) or different (changed here).",
    )
    local_version: int | None = Field(
        default=None, description="The library version this computer has, if any."
    )
    content: str | None = Field(
        default=None, description="Its text, when asked for one."
    )


class LibraryPublishRequest(BaseModel):
    kind: str = Field(description="workflow.")
    name: str = Field(description="The workflow's name here.")


class LibraryPublishResponse(BaseModel):
    items: list[LibraryItemResponse] = Field(description="The versions stored.")
    warnings: list[str] = Field(
        default_factory=list,
        description="What to know about what was stored.",
    )


class LibraryInstallRequest(BaseModel):
    version: int | None = Field(default=None, description="Omit for the newest.")
    replace: bool = Field(
        default=False, description="Replace files here that were changed here."
    )
    force: bool = Field(
        default=False,
        description="Install even though it doesn't check out against the steps here.",
    )


class InstallStepResponse(BaseModel):
    item: LibraryItemResponse
    path: str = Field(description="Where it is written, in the project.")
    here: str = Field(
        description="absent, same, older or different, before installing."
    )
    local_version: int | None = Field(
        default=None, description="The library version here now, if any."
    )


class InstallPlanResponse(BaseModel):
    steps: list[InstallStepResponse]
    blocked: list[str] = Field(description="Why it can't be installed as asked.")
    warnings: list[str] = Field(
        description="What to know first (what starts a workflow by itself)."
    )


def _item(i: LibraryItemDTO) -> LibraryItemResponse:
    return LibraryItemResponse(
        **i.to_dict(),
        filename=i.filename,
        here=i.here,
        local_version=i.local_version,
    )


def _plan(plan: InstallPlan) -> InstallPlanResponse:
    return InstallPlanResponse(
        steps=[
            InstallStepResponse(
                item=_item(s.item),
                path=s.path,
                here=s.here,
                local_version=s.local_version,
            )
            for s in plan.steps
        ],
        blocked=plan.blocked,
        warnings=plan.warnings,
    )


def _library(call):
    try:
        return call()
    except NotAllowedError as e:
        raise HTTPException(403, detail=str(e))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    except SyncError as e:
        raise _refuse(e)


@router.get(
    "/library",
    response_model=list[LibraryItemResponse],
    dependencies=[requires(REMOTE_DIAL)],
)
def library(ctx: AppContext = Depends(get_ctx)):
    """The workflows shared through the authority (the newest
    version of each, with its history), and where each stands here. Empty when
    this project shares with no server."""
    if not ctx.library_svc.sharing():
        return []
    return [_item(i) for i in _library(ctx.library_svc.browse)]


@router.get(
    "/library/{kind}/{name}",
    response_model=LibraryItemResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def library_item(
    kind: str,
    name: str,
    version: int | None = Query(default=None, description="Omit for the newest."),
    ctx: AppContext = Depends(get_ctx),
):
    """One version of a shared workflow with its text, to read first."""
    return _item(_library(lambda: ctx.library_svc.show(kind, name, version)))


@router.post(
    "/library/publish",
    response_model=LibraryPublishResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def publish_to_library(body: LibraryPublishRequest, ctx: AppContext = Depends(get_ctx)):
    """Publish a workflow from this project to the library. New text is the
    next version."""
    result = _library(lambda: ctx.library_svc.publish(body.kind, body.name))
    ctx.commit()
    return LibraryPublishResponse(
        items=[_item(i) for i in result.items], warnings=result.warnings
    )


@router.get(
    "/library/{kind}/{name}/install",
    response_model=InstallPlanResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def install_plan(
    kind: str,
    name: str,
    version: int | None = Query(default=None),
    replace: bool = Query(default=False),
    force: bool = Query(default=False),
    ctx: AppContext = Depends(get_ctx),
):
    """What installing (a version) would write here and what stops it. Writes
    nothing."""
    return _plan(
        _library(
            lambda: ctx.library_svc.plan_install(kind, name, version, replace, force)
        )
    )


@router.post(
    "/library/{kind}/{name}/install",
    response_model=InstallPlanResponse,
    dependencies=[requires(REMOTE_DIAL)],
)
def install(
    kind: str,
    name: str,
    body: LibraryInstallRequest,
    ctx: AppContext = Depends(get_ctx),
):
    """Install (a version) from the library into this project."""
    return _plan(
        _library(
            lambda: ctx.library_svc.install(
                kind, name, body.version, body.replace, body.force
            )
        )
    )


@router.delete(
    "/library/{kind}/{name}", status_code=204, dependencies=[requires(REMOTE_DIAL)]
)
def unpublish(
    kind: str,
    name: str,
    version: int | None = Query(
        default=None, description="One version; omit to remove every version."
    ),
    force: bool = Query(
        default=False, description="Even if shared workflows are pinned to it."
    ),
    ctx: AppContext = Depends(get_ctx),
):
    """Take something out of the library. Copies already installed stay."""
    _library(lambda: ctx.library_svc.unpublish(kind, name, version, force))
    ctx.commit()


# -- files on this computer -------------------------------------------------


class CollectionFilesResponse(BaseModel):
    id: str
    name: str
    mode: str = Field(
        description="keep: a copy stays on this computer (fetched in the "
        "background); opened: fetched when opened or exported."
    )
    chosen: bool = Field(
        description="Set for this collection, rather than following the "
        "project's setting."
    )
    files_here: int = Field(description="Files its records use that are here.")
    bytes_here: int = Field(description="Their size.")
    files_on_server: int = Field(
        description="Files its records use that are only on the server."
    )


class CollectionModeRequest(BaseModel):
    mode: str | None = Field(
        description="keep, opened, or null to follow the project's setting."
    )


class FreeUpResponse(BaseModel):
    files: int = Field(description="Copies removed (or that would be, counting).")
    bytes: int = Field(description="The space that frees.")
    kept_shared: int = Field(
        description="Kept: also used by a collection kept on this computer."
    )
    not_on_server: int = Field(
        description="Kept: the server hasn't got them yet (never sent)."
    )
    done: bool = Field(description="False when only counted.")


@router.get(
    "/files",
    dependencies=[requires(REMOTE_DIAL)],
    response_model=list[CollectionFilesResponse],
)
def collection_files(ctx: AppContext = Depends(get_ctx)):
    """Each collection's files on this computer: how many are here and their
    size, how many are only on the server, and whether it keeps a copy here."""
    return [CollectionFilesResponse(**vars(c)) for c in ctx.sync_svc.collection_files()]


@router.patch(
    "/files/{collection}",
    dependencies=[requires(REMOTE_DIAL)],
    response_model=list[CollectionFilesResponse],
)
def set_collection_mode(
    collection: str, body: CollectionModeRequest, ctx: AppContext = Depends(get_ctx)
):
    """Keep a collection's files on this computer, fetch them only when
    opened, or follow the project's setting. Keeping starts the background
    download of what is missing."""
    mode = ctx.sync_svc.set_collection_mode(collection, body.mode)
    if mode == "keep" and ctx.sync_svc.fetches_files:
        sync_jobs.fetch_now(ctx.sync_svc.files_to_try())
    return [CollectionFilesResponse(**vars(c)) for c in ctx.sync_svc.collection_files()]


@router.post(
    "/files/{collection}/free-up",
    dependencies=[requires(REMOTE_DIAL)],
    response_model=FreeUpResponse,
)
def free_up(
    collection: str,
    dry_run: bool = Query(default=True, description="Only count (the default)."),
    ctx: AppContext = Depends(get_ctx),
):
    """Remove this computer's copies of a collection's files to free space;
    they are fetched again when opened. Only files the server confirms it
    holds, and never one a collection kept here also uses. Counts first unless
    `dry_run=false`, which also sets the collection to fetch when opened."""
    try:
        report = ctx.sync_svc.free_up(collection, dry_run=dry_run)
    except SyncError as e:
        raise HTTPException(503, detail=f"The server can't be reached to check: {e}")
    ctx.commit()
    return FreeUpResponse(**vars(report), done=not dry_run)
