"""Bringing a folder on this computer in as records (`FileImportService`).

Only where the host reads folders on its own computer
(`features.SERVER_PATH_IMPORT`): never a host serving other people's
projects. Long work (a scan, a check, a run, a decision) is a background job
(`file_import_jobs`) polled at `/file-imports/jobs/{id}`.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass, replace
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from civex.context import AppContext, context_factory
from civex.domain import file_import as fi, folder_tree
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.folder_tree import Folder
from civex.pid_lock import held
from civex.services import import_preview
from civex.services.file_import_jobs import (
    BUSY,
    CHECK,
    DECIDE,
    PREVIEW,
    RUN,
    SCAN,
    WRITES,
    ImportJob,
    jobs,
)
from civex.services.file_import_runs import RUNNING, STOPPED, RunInfo
from civex.services.folder_scan import ScanSummary
from civex.server.deps import get_ctx

router = APIRouter(prefix="/file-imports", tags=["file imports"])


class RuleModel(BaseModel):
    field: str = Field(
        description="The field the rule fills; `kind.field` for a record above."
    )
    dtype: str = Field(
        "string", description="string, integer, float, date or datetime."
    )
    patterns: list[str] = Field(
        default_factory=list,
        description="Regular expressions over the file's path relative to the "
        "folder (parts joined by /), tried in order; the first capture group "
        "is the value (a date's named groups year, month, day...).",
    )
    label: str | None = Field(None, description="The field's label when it is made.")
    create: bool = Field(False, description="Make the field when it isn't there.")
    where: str = Field(
        "", description="Where in the path the value is, said to a person."
    )
    shape: str = Field(
        "",
        description="In `names`: the person's own pattern for the file's name "
        "(`sel_{1}_*`); `patterns` is made from it.",
    )
    part: int = Field(0, description="Which part of `shape` it reads, from 0.")


class SortModel(BaseModel):
    kind: str = Field(description="The kind of record (its key).")
    file_field: str = Field(description="The file field each file goes in.")
    rules: list[RuleModel] = Field(
        default_factory=list, description="How fields are read from paths."
    )
    extensions: list[str] = Field(
        default_factory=list, description="Only files with these extensions."
    )
    kind_label: str | None = Field(None, description="Makes the kind, so labelled.")
    create_file_field: bool = Field(False, description="Makes the file field.")
    pattern: str | None = Field(None, description="Only paths this matches.")


class ChoiceModel(BaseModel):
    goes: str = Field(description="field, file (its files go there), folder or skip.")
    kind: str = Field("", description="The kind of record.")
    field: str = Field("", description="Its field.")
    dtype: str = Field("string", description="The field's type.")
    names: bool = Field(False, description="It names the record: each folder is one.")
    create: bool = Field(False, description="Makes the field when it isn't there.")
    label: str | None = Field(None, description="The label of a field it makes.")
    kind_label: str | None = Field(None, description="Makes the kind, so labelled.")
    many: bool = Field(False, description="The file field holds a list of files.")
    ref: str | None = Field(None, description="The kind a reference field refers to.")
    only: list[str] = Field(
        default_factory=list,
        description="The types of file its field takes (`.wav`); none: any. "
        "Others in the folder stay out.",
    )


class RowModel(BaseModel):
    how: str = Field("name", description="Which names it is for: name, pattern or all.")
    match: str = Field(
        "",
        description="The name; or a pattern (`*` anything, `{1}` a part to read, "
        "a regular expression between slashes); or a type of file (`.tif`).",
    )
    file: bool = Field(
        False,
        description="For loose files of the type `match`; with a pattern, for "
        "every file so called, however deep.",
    )
    inside: str = Field(
        "",
        description="With a pattern for files: only those under a folder so "
        "called (a pattern).",
    )
    parts: list[ChoiceModel | None] = Field(
        default_factory=list, description="What the name is, or each part of it."
    )


class SpecModel(BaseModel):
    name: str = Field(description="What the import is called.")
    collection: str = Field(description="The collection the records go in.")
    kind: str = Field("", description="The kind of record (its key).")
    file_field: str = Field("", description="The file field each file goes in.")
    rules: list[RuleModel] = Field(
        default_factory=list, description="How fields are read from paths."
    )
    extensions: list[str] = Field(
        default_factory=list,
        description="Only files with these extensions (.tif); empty: any.",
    )
    folders: list[str] = Field(
        default_factory=list, description="Only these top-level folders; empty: all."
    )
    duplicates: dict[str, str] = Field(
        default_factory=lambda: dict(fi.DEFAULTS),
        description="For each kind of duplicate (same_file_same_values, "
        "same_file_other_values, same_values_other_file), what to do: skip, "
        "add, leave (out, for the person) or replace.",
    )
    keep: str = Field(
        fi.COPY,
        description="copy: into Civex storage. track: left where they are, "
        "fingerprinted and used from there (the folder's drive becomes a "
        "tracked drive).",
    )
    kind_label: str | None = Field(
        None, description="Makes the kind, so labelled, when it isn't there."
    )
    create_file_field: bool = Field(
        False, description="Makes the file field when it isn't there."
    )
    new_collection: bool = Field(
        False, description="Makes the collection: only when the person asked."
    )
    last_folder: str | None = Field(None, description="Where it last ran.")
    pattern: str | None = Field(None, description="Only paths this matches.")
    also: list[SortModel] = Field(
        default_factory=list,
        description="The other sorts of file it takes, each into its own kind "
        "and field. A file is of the first sort that reads its path.",
    )
    given: dict[str, dict[str, dict[str, Any]]] = Field(
        default_factory=dict,
        description="What the paths don't say of the records above: for each "
        "kind, for all its records (the key '') or one (its key in a check), "
        "`values` for a new one, or the `id` of the record it is.",
    )
    tree: dict[str, list[RowModel]] = Field(
        default_factory=dict,
        description="What each folder is, by the group it is in: '' for the "
        "folder chosen, `kind.field` for what is inside a folder that is that "
        "field, and a group's key with `/in` for what is inside one that is "
        "just a folder. With it, `kind`, `file_field`, `rules`, `pattern` and "
        "`also` are made from it.",
    )
    names: dict[str, list[RuleModel]] = Field(
        default_factory=dict,
        description="With `tree`: how each kind whose files are records reads "
        "fields from the files' names.",
    )
    links: dict[str, dict[str, dict[str, Any]]] = Field(
        default_factory=dict,
        description="With `tree`: for a reference field (`kind.field`), each "
        "name read and the record it is: {`id`}, {`new`: true} to make one, or "
        "{} for none. One not here is the record called exactly that.",
    )
    same: dict[str, dict[str, str]] = Field(
        default_factory=dict,
        description="With `tree`: for a text field (`kind.field`), names that "
        "are another name written differently, and that name.",
    )

    edits: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="What the person changed in its preview, by record (as the "
        "preview's answer names them). Not saved with the import.",
    )
    skip: list[str] = Field(
        default_factory=list,
        description="Files left out: their records were deleted in the preview.",
    )

    def spec(self) -> fi.FileImportSpec:
        return fi.FileImportSpec.from_dict(self.model_dump())


class SavedModel(BaseModel):
    key: str = Field(description="The saved import's key.")
    spec: SpecModel
    runs: int = Field(description="How many times it has been run.")
    last_run: dict[str, Any] | None = Field(None, description="Its latest run.")


class FolderRequest(BaseModel):
    folder: str = Field(description="A folder on this computer.")


class ProposedFieldModel(BaseModel):
    rule: RuleModel
    examples: list[Any] = Field(description="Values read from the sample paths.")


class LookRequest(BaseModel):
    scan: str = Field(description="The id of the finished scan of the folder.")
    spec: SpecModel = Field(description="The import so far; its `tree` may be empty.")


class PartModel(BaseModel):
    name: str
    files: int = Field(description="Sample files that have it.")
    readings: list[ProposedFieldModel] = Field(
        description="Each way to read it, one a type; the rules name no field."
    )


class ViewRequest(LookRequest):
    opened: list[str] = Field(
        default_factory=list, description="The folders looked into, by path."
    )
    show: str = Field(
        "",
        description="Only files that go there (`kind.field`, `skip` or `open`), or "
        "that one row of the tree places (`row:<its place>:<group>`).",
    )


class ViewModel(BaseModel):
    lines: list[dict[str, Any]] = Field(
        description="Folders and files in order: `path`, `folder`, `files`, `is_` "
        "(the field a folder's name is), `goes` (where -> files), `open`, `more`."
    )
    files: int = Field(description="Files there are, of those asked for.")
    goes: dict[str, int] = Field(
        description="How many files go where, asked for or not."
    )


class PreviewModel(BaseModel):
    id: str
    url: str = Field(description="The page of the collection as it would be.")
    files: int = Field(description="Files it brought in.")
    limited: bool = Field(description="The folder has more: these are the first.")
    left: dict[str, int] = Field(description="Files left out, by why.")


class PreviewStateModel(BaseModel):
    new: dict[str, int] = Field(description="Records made, by kind.")
    there: dict[str, int] = Field(description="Records there already, given more.")
    missing: list[dict[str, Any]] = Field(
        description="Required fields new records lack: `kind`, `field`, `records`."
    )
    edits: dict[str, dict[str, Any]] = Field(
        description="What was changed in it, to send as the import's `edits`."
    )
    skip: list[str] = Field(description="The import's `skip`.")
    kept: int = Field(
        description="Records deleted in it that were there before: the import "
        "leaves them."
    )


class LookModel(BaseModel):
    found: dict[str, Any] = Field(
        description="`groups` (each with its `items`: the names in it, what "
        "row each is for, its folders, files and records), files `placed`, "
        "`skipped` and `open`, `records` made with no other above them, "
        "`counts` of records by kind, and the names read for references."
    )
    names: dict[str, list[PartModel]] = Field(
        description="What varies in the names of the files that are records, by kind."
    )
    read: dict[str, dict[str, dict[str, Any]]] = Field(
        description="By kind and field, what is read from the names of sample "
        "files: `examples`, and how many it `reads` `of` them."
    )
    links: dict[str, dict[str, dict[str, Any] | None]] = Field(
        description="By reference field, each name read and the record it is; "
        "null: the person must say."
    )
    spelt: dict[str, dict[str, list[Any]]] = Field(
        description="By text field, the `names` read, those of records `there`, "
        "and names `alike`: lists of those that differ only in capitals, "
        "spaces, - or _, the one to keep first."
    )
    unplaced: list[str] = Field(description="Kinds above the files no folder says.")
    naming: dict[str, str] = Field(
        description="By kind, the field that names its records."
    )
    whole: bool = Field(description="False: more folders than are looked at.")


class CheckRequest(BaseModel):
    spec: SpecModel
    folder: str = Field(description="A folder on this computer.")


class RunRequest(BaseModel):
    spec: SpecModel
    folder: str = Field(description="A folder on this computer.")
    confirm_bytes: int | None = Field(
        None,
        description="The size the person was shown; needed above confirm_above bytes.",
    )
    limit: int | None = Field(None, ge=1, description="Only the first files (a try).")
    saved: str | None = Field(
        None, description="The saved import it runs (remembers the folder)."
    )
    read_limit: int | None = Field(
        None,
        ge=1,
        description="Files kept where they are are read at most this many "
        "bytes a second (none: as fast as the drive gives them).",
    )


class ResumeRequest(BaseModel):
    confirm_bytes: int | None = Field(None, description="The bytes left, as shown.")


class DecideRequest(BaseModel):
    case: str = Field(description="same_file_other_values or same_values_other_file.")
    choice: str = Field(description="add, replace, or leave (out for good).")


class JobModel(BaseModel):
    id: str
    kind: str = Field(
        description="scan, check, preview, run or decide; check_drive, pick_drive, "
        "accept_changes or untrack (a tracked drive)."
    )
    run_id: str | None = None
    status: str = Field(description="running, done, failed or stopped.")
    progress: Any = None
    result: Any = None
    error: str | None = None


class FileRowModel(BaseModel):
    path: str
    size: int
    state: str
    case: str | None = None
    reason: str | None = None
    values: dict[str, Any] | None = None
    record_id: str | None = None


def _plain(value: Any) -> Any:
    if isinstance(value, ScanSummary):  # its folders are for `look`
        value = replace(value, tree=Folder())
    if isinstance(value, BaseModel):
        return value.model_dump()
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    return value


def _job(job: ImportJob) -> JobModel:
    return JobModel(
        id=job.id,
        kind=job.kind,
        run_id=job.run_id,
        status=job.status,
        progress=_plain(job.progress),
        result=_plain(job.result),
        error=job.error,
    )


def _project(ctx: AppContext) -> str:
    return str(ctx.config.project_root)


def _shown(ctx: AppContext, info: RunInfo) -> dict[str, Any]:
    """A run as the app shows it: one no job here is about to run and no
    process holds (it was stopped with the server, or crashed) is stopped."""
    out = asdict(info)
    if (
        info.status == RUNNING
        and not any(j.run_id == info.id for j in jobs.running(_project(ctx)))
        and not held(ctx.file_import_svc.runs.lock_path(info.id))
    ):
        out["status"] = STOPPED
    return out


def _saved(ctx: AppContext, s: Any) -> SavedModel:
    return SavedModel(
        key=s.key,
        spec=SpecModel(**s.spec.to_dict()),
        runs=s.runs,
        last_run=_shown(ctx, s.last_run) if s.last_run else None,
    )


@router.get("", response_model=list[SavedModel])
def list_saved(
    ctx: AppContext = Depends(get_ctx, scope="function"),
) -> list[SavedModel]:
    """The saved imports, to run again (on another folder with the same layout)."""
    return [_saved(ctx, s) for s in ctx.file_import_svc.list_saved()]


@router.get("/saved/{key}", response_model=SpecModel)
def get_saved(
    key: str, ctx: AppContext = Depends(get_ctx, scope="function")
) -> SpecModel:
    """One saved import."""
    return SpecModel(**ctx.file_import_svc.get_saved(key).to_dict())


@router.post("/saved", response_model=dict[str, str], status_code=201)
def create_saved(
    body: SpecModel, ctx: AppContext = Depends(get_ctx, scope="function")
) -> dict[str, str]:
    """Save an import to run again; answers its key. Changes nothing in the project."""
    return {"key": ctx.file_import_svc.save(body.spec())}


@router.put("/saved/{key}", response_model=dict[str, str])
def update_saved(
    key: str, body: SpecModel, ctx: AppContext = Depends(get_ctx, scope="function")
) -> dict[str, str]:
    """Change a saved import."""
    ctx.file_import_svc.get_saved(key)
    return {"key": ctx.file_import_svc.save(body.spec(), key)}


@router.delete("/saved/{key}", status_code=204)
def delete_saved(
    key: str, ctx: AppContext = Depends(get_ctx, scope="function")
) -> None:
    """Forget a saved import (its runs and records stay)."""
    ctx.file_import_svc.delete_saved(key)


def _start(
    ctx: AppContext, kind: str, work: Any, run_id: str | None = None
) -> JobModel:
    return _job(
        jobs.start(kind, _project(ctx), context_factory(ctx.project), work, run_id)
    )


@router.post("/scan", response_model=JobModel, status_code=202)
def scan(
    body: FolderRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> JobModel:
    """Look at what a folder holds (names, sizes, counts; nothing is opened),
    in the background: poll the job for its totals and sample paths."""
    ctx.file_import_svc.check_folder(body.folder)
    folder = body.folder
    return _start(
        ctx,
        SCAN,
        lambda c, stop, progress: c.file_import_svc.scan(folder, stop, progress),
    )


@router.post("/look", response_model=LookModel)
def look(
    body: LookRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> LookModel:
    """What the folders said so far make of a scanned folder: the names in
    each group, what they come to, and what is still to be said. Changes nothing."""
    scan = _scan(ctx, body.scan)
    got = ctx.file_import_svc.look(scan, body.spec.spec())
    return LookModel(**asdict(got), whole=scan.whole)


def _scan(ctx: AppContext, job_id: str) -> ScanSummary:
    job = jobs.get(job_id, _project(ctx))
    if job is None or not isinstance(job.result, ScanSummary):
        raise NotFoundError("That scan isn't here any more. Choose the folder again.")
    return job.result


@router.post("/view", response_model=ViewModel)
def view(
    body: ViewRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> ViewModel:
    """The scanned folder itself, to look through: where each file goes, by
    what was said so far. Changes nothing."""
    ctx.file_import_svc.offered()
    scan, spec = _scan(ctx, body.scan), body.spec.spec()
    got = folder_tree.view(
        scan.tree.only(spec.extensions, spec.folders),
        spec.tree,
        body.opened,
        body.show,
    )
    return ViewModel(
        lines=[asdict(x) for x in got["lines"]], files=got["files"], goes=got["goes"]
    )


@router.post("/preview", response_model=JobModel, status_code=202)
def start_preview(
    body: CheckRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> JobModel:
    """Make the collection as the import would leave it, in a copy, in the
    background: the job's result is a `PreviewModel`. It takes the place of the
    project's last preview. Nothing in the project changes and no file is copied."""
    ctx.file_import_svc.check_folder(body.folder)
    spec, folder = body.spec.spec(), body.folder
    for job in jobs.running(_project(ctx)):
        if job.kind == PREVIEW:
            jobs.stop(job.id, job.project)

    def build(c: AppContext, stop: Any, progress: Any) -> PreviewModel:
        got = import_preview.build(c, spec, folder, stop, progress)
        return PreviewModel(
            id=got.id,
            url=f"/previews/{got.id}/collections/{got.collection_id}",
            files=got.run.done_files,
            limited=got.run.done_files >= import_preview.FILES,
            left=got.left,
        )

    return _start(ctx, PREVIEW, build)


@router.get("/preview/{preview_id}", response_model=PreviewStateModel)
def preview_state(
    preview_id: str, ctx: AppContext = Depends(get_ctx, scope="function")
) -> PreviewStateModel:
    """What a preview holds now: its records, what they still need, and what
    was changed in it."""
    found = import_preview.get(preview_id, _project(ctx))
    return PreviewStateModel(**asdict(import_preview.state(found)))


@router.delete("/preview", status_code=204)
def drop_preview(ctx: AppContext = Depends(get_ctx, scope="function")) -> None:
    """Forget the project's preview."""
    ctx.file_import_svc.offered()
    import_preview.drop(_project(ctx))


@router.post("/check", response_model=JobModel, status_code=202)
def check(
    body: CheckRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> JobModel:
    """What running the import on the folder would do (files, bytes, room,
    what goes to the host, about how long), in the background."""
    ctx.file_import_svc.check_folder(body.folder)
    spec, folder = body.spec.spec(), body.folder
    return _start(
        ctx,
        CHECK,
        lambda c, stop, progress: c.file_import_svc.check(
            spec,
            folder,
            stop,
            lambda files, size: progress({"files": files, "bytes": size}),
        ),
    )


def _run_job(ctx: AppContext, run_id: str) -> JobModel:
    return _start(
        ctx,
        RUN,
        lambda c, stop, progress: c.file_import_svc.run(run_id, stop, progress),
        run_id,
    )


@router.post("/runs", response_model=JobModel, status_code=202)
def start_run(
    body: RunRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> JobModel:
    """Copy the folder's files into Civex storage and make their records, in
    the background. Above `confirm_above` bytes (from the check) the size
    must be repeated in `confirm_bytes`."""
    if any(j.kind in WRITES for j in jobs.running(_project(ctx))):
        raise ValidationError(BUSY)
    info = ctx.file_import_svc.start(
        body.spec.spec(),
        body.folder,
        confirm_bytes=body.confirm_bytes,
        limit=body.limit,
        saved=body.saved,
        read_limit=body.read_limit,
    )
    return _run_job(ctx, info.id)


@router.get("/runs", response_model=list[dict[str, Any]])
def list_runs(
    saved: str | None = Query(None, description="Only the runs of this saved import."),
    ctx: AppContext = Depends(get_ctx, scope="function"),
) -> list[dict[str, Any]]:
    """The latest runs first."""
    ctx.file_import_svc.offered()
    return [_shown(ctx, r) for r in ctx.file_import_svc.runs.list(saved=saved)]


@router.get("/runs/{run_id}", response_model=dict[str, Any])
def get_run(
    run_id: str, ctx: AppContext = Depends(get_ctx, scope="function")
) -> dict[str, Any]:
    """One run: how far it got, its counts, how it ended."""
    ctx.file_import_svc.offered()
    return _shown(ctx, ctx.file_import_svc.run_info(run_id))


@router.post("/runs/{run_id}/resume", response_model=JobModel, status_code=202)
def resume_run(
    run_id: str,
    body: ResumeRequest,
    ctx: AppContext = Depends(get_ctx, scope="function"),
) -> JobModel:
    """Carry on a stopped run from where it got to."""
    if any(j.run_id == run_id for j in jobs.running(_project(ctx))):
        raise ValidationError("That run is running.")
    ctx.file_import_svc.resume(run_id, confirm_bytes=body.confirm_bytes)
    return _run_job(ctx, run_id)


@router.get("/runs/{run_id}/files", response_model=list[FileRowModel])
def run_files(
    run_id: str,
    case: str | None = Query(None, description="Only files left out in this case."),
    after: str = Query("", description="Paths after this one (paging)."),
    limit: int = Query(100, ge=1, le=500),
    ctx: AppContext = Depends(get_ctx, scope="function"),
) -> list[FileRowModel]:
    """Files a run left out for the person, or couldn't fit or read."""
    ctx.file_import_svc.offered()
    return [
        FileRowModel(
            **{k: v for k, v in asdict(r).items() if k in FileRowModel.model_fields}
        )
        for r in ctx.file_import_svc.left_out(run_id, case, after, limit)
    ]


@router.post("/runs/{run_id}/decide", response_model=JobModel, status_code=202)
def decide(
    run_id: str,
    body: DecideRequest,
    ctx: AppContext = Depends(get_ctx, scope="function"),
) -> JobModel:
    """Do one thing with every file a run left out in a case, in the background."""
    ctx.file_import_svc.run_info(run_id)
    case, choice = body.case, body.choice
    return _start(
        ctx,
        DECIDE,
        lambda c, stop, progress: c.file_import_svc.decide(run_id, case, choice, stop),
        run_id,
    )


@router.get("/jobs", response_model=list[JobModel])
def running_jobs(
    ctx: AppContext = Depends(get_ctx, scope="function"),
) -> list[JobModel]:
    """The scans, checks and runs going on now (the status bar)."""
    ctx.file_import_svc.offered()
    return [_job(j) for j in jobs.running(_project(ctx))]


@router.get("/jobs/{job_id}", response_model=JobModel)
def get_job(
    job_id: str, ctx: AppContext = Depends(get_ctx, scope="function")
) -> JobModel:
    """A scan, check, run or decision: its progress, then its result."""
    job = jobs.get(job_id, _project(ctx))
    if job is None:
        raise NotFoundError("That job isn't here (the server may have restarted).")
    return _job(job)


@router.post("/jobs/{job_id}/stop", response_model=JobModel)
def stop_job(
    job_id: str, ctx: AppContext = Depends(get_ctx, scope="function")
) -> JobModel:
    """Stop a job at its next chunk. A stopped run carries on later from where it got to."""
    job = jobs.get(job_id, _project(ctx))
    if job is None:
        raise NotFoundError("That job isn't here.")
    jobs.stop(job_id, _project(ctx))
    return _job(job)
