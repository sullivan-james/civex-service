"""Tracked drives: files Civex uses where they are (`TrackingService`).

Only where the host reads disks on its own computer
(`features.SERVER_PATH_IMPORT`, the whole router): a host never reads
people's disks. Folders start being tracked through the importer (an import
that keeps its files where they are, `/file-imports`). Long work (looking
over a drive, picking one by hand, stopping tracking) is a background job,
polled at `/file-imports/jobs/{id}` like the importer's.
"""

from __future__ import annotations

from dataclasses import asdict
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from civex.context import AppContext
from civex.domain.exceptions import ValidationError
from civex.server.deps import get_ctx
from civex.server.routers.file_imports import JobModel, _start
from civex.services.file_import_jobs import (
    ACCEPT,
    CHECK_DRIVE,
    PICK_DRIVE,
    UNTRACK,
)
from civex.services.tracking_service import TrackedDrive

router = APIRouter(prefix="/tracked-drives", tags=["tracked drives"])


class FolderModel(BaseModel):
    path: str = Field(description="The folder, from the drive's root ('' = all of it).")
    files: int = Field(description="Files fingerprinted in it.")
    bytes: int
    changed: int = Field(description="Files not as they were fingerprinted.")
    missing: int = Field(description="Files not there when last looked.")


class DriveModel(BaseModel):
    key: str = Field(description="The drive's key (a volume of kind tracked).")
    label: str = Field(description="What the drive is called.")
    path: str = Field(description="Where the drive is now.")
    state: str = Field(description="readonly (can be read), offline or wrong_drive.")
    reason: str = ""
    fix: str = ""
    marker: bool = Field(
        description="False: the drive took no marker and is known by its path."
    )
    folders: list[FolderModel]
    files: int
    bytes: int
    changed: int
    missing: int


class TrackedFileModel(BaseModel):
    path: str = Field(description="From the drive's root.")
    sha256: str
    size: int
    state: str = Field(description="ok, changed or missing.")


class CandidateModel(BaseModel):
    path: str = Field(description="A drive connected now.")
    label: str
    folders_found: int = Field(description="How many of the tracked folders it holds.")
    marker: str | None = Field(None, description="The Civex marker on it, if any.")


class PathsRequest(BaseModel):
    paths: list[str] = Field(
        description="Files, from the drive's root.", min_length=1, max_length=500
    )


class PickRequest(BaseModel):
    path: str = Field(description="The drive the person picked (from the candidates).")


class UntrackRequest(BaseModel):
    folder: str = Field(description="The tracked folder, from the drive's root.")
    remove_records: bool = Field(
        False,
        description="Also remove the records whose every file was only in this "
        "folder (to Recently deleted).",
    )


class UntrackPlanModel(BaseModel):
    folder: str
    files: int
    bytes: int
    records_only_here: int = Field(
        description="Records whose every file was only in this folder."
    )
    records_removed: int
    done: bool
    examples: list[str]


def _drive(d: TrackedDrive) -> DriveModel:
    return DriveModel(
        key=d.key,
        label=d.label,
        path=d.path,
        state=d.status.state,
        reason=d.status.reason,
        fix=d.status.fix,
        marker=d.marker,
        folders=[FolderModel(**asdict(f)) for f in d.folders],
        files=d.files,
        bytes=d.bytes,
        changed=d.changed,
        missing=d.missing,
    )


@router.get("", response_model=list[DriveModel])
def list_drives(ctx: AppContext = Depends(get_ctx)) -> list[DriveModel]:
    """Every tracked drive, with its folders and how many of their files are
    changed or missing."""
    return [_drive(d) for d in ctx.tracking_svc.drives()]


@router.get("/{key}", response_model=DriveModel)
def get_drive(key: str, ctx: AppContext = Depends(get_ctx)) -> DriveModel:
    """One tracked drive."""
    return _drive(ctx.tracking_svc.drive(key))


@router.get("/{key}/files", response_model=list[TrackedFileModel])
def drive_files(
    key: str,
    state: list[str] = Query(
        default_factory=list, description="Only files in these states."
    ),
    folder: str = Query("", description="Only files in this folder."),
    after: str = Query("", description="Paths after this one (paging)."),
    limit: int = Query(100, ge=1, le=1000),
    ctx: AppContext = Depends(get_ctx),
) -> list[TrackedFileModel]:
    """The drive's tracked files, in path order."""
    return [
        TrackedFileModel(**asdict(r))
        for r in ctx.tracking_svc.files(key, state or None, folder, after, limit)
    ]


@router.post("/{key}/check", response_model=JobModel, status_code=202)
def check_drive(key: str, ctx: AppContext = Depends(get_ctx)) -> JobModel:
    """Look at every tracked file (sizes and times), in the background:
    changed and missing ones are flagged, ones back as they were used again."""
    ctx.tracking_svc.drive(key)
    return _start(
        ctx,
        CHECK_DRIVE,
        lambda c, stop, progress: c.tracking_svc.check(key, stop, progress),
    )


@router.get("/{key}/candidates", response_model=list[CandidateModel])
def drive_candidates(
    key: str, ctx: AppContext = Depends(get_ctx)
) -> list[CandidateModel]:
    """The drives connected now that the person may pick for this one."""
    return [CandidateModel(**asdict(c)) for c in ctx.tracking_svc.candidates(key)]


@router.post("/{key}/pick", response_model=JobModel, status_code=202)
def pick_drive(
    key: str, body: PickRequest, ctx: AppContext = Depends(get_ctx)
) -> JobModel:
    """The person says this connected drive is the tracked one (its marker
    was lost). Checked first (some tracked files there, a sample hashed
    again), then given a marker and looked over, in the background."""
    ctx.tracking_svc.drive(key)
    path = body.path
    return _start(
        ctx,
        PICK_DRIVE,
        lambda c, stop, progress: _drive(c.tracking_svc.pick(key, path)).model_dump(),
    )


@router.post("/{key}/accept", response_model=JobModel, status_code=202)
def accept_changes(
    key: str, body: PathsRequest, ctx: AppContext = Depends(get_ctx)
) -> JobModel:
    """Use these changed files as they are now, in the background: each is
    fingerprinted again, and the records that used its old content follow it
    when that content is held nowhere else (else they keep it)."""
    ctx.tracking_svc.drive(key)
    paths = list(body.paths)
    return _start(
        ctx,
        ACCEPT,
        lambda c, stop, progress: c.tracking_svc.accept(key, paths, stop),
    )


@router.post("/{key}/untrack/preview", response_model=UntrackPlanModel)
def untrack_preview(
    key: str, body: UntrackRequest, ctx: AppContext = Depends(get_ctx)
) -> UntrackPlanModel:
    """What stopping tracking a folder would do: its files, and the records
    whose every file is only there."""
    plan = ctx.tracking_svc.untrack(key, body.folder, dry_run=True)
    return UntrackPlanModel(**asdict(plan))


@router.post("/{key}/untrack", response_model=JobModel, status_code=202)
def untrack(
    key: str, body: UntrackRequest, ctx: AppContext = Depends(get_ctx)
) -> JobModel:
    """Stop tracking a folder, in the background: Civex forgets its files (the
    files stay where they are, untouched), and with `remove_records` the
    records whose every file was only there go to Recently deleted."""
    drive = ctx.tracking_svc.drive(key)
    if body.folder.strip("/") not in [f.path for f in drive.folders]:
        raise ValidationError(f"'{body.folder}' isn't tracked on '{drive.label}'.")
    folder, remove = body.folder, body.remove_records
    return _start(
        ctx,
        UNTRACK,
        lambda c, stop, progress: c.tracking_svc.untrack(
            key, folder, remove_records=remove, should_stop=stop
        ),
    )
