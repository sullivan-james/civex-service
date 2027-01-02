"""Releases: frozen, citable copies of the data (`domain/release.py`).

Make one (after a plan of what it would hold), list them, read one's manifest
and citation, check it still holds what it was made with, see what changed
since, correct its citation details, withdraw it or yank it (give its data
up), get its files out the way any selection's are (a folder on a drive, a
move onto one drive, a zip while it is small), and download it as one bundle
with its files (read into a new project with `POST /bundle/import`). Only a
host offers these (`features.RELEASES`): a release is published on a civex
hub, never made on a personal device."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from civex import fs_open
from civex.context import AppContext
from civex.domain import release as rules
from civex.domain import release_views
from civex.domain.deposit import left_out_code
from civex.domain.dtos import ReleaseDTO
from civex.domain.exceptions import CivexError, ValidationError
from civex.domain.file_access import (
    FilesUnavailableError,
    LinksNotPossibleError,
    safe_segment,
)
from civex.domain.features import OPEN_FOLDER, SERVER_PATH_EXPORT, VOLUMES
from civex.server.errors import unprocessable
from civex.server.deps import get_ctx, reads_whole_project, requires
from civex.server.downloads import new_temp_dir, serve, temp_paths
from civex.domain import citation as citing
from civex.server.models import (
    CitationListsResponse,
    CitationModel,
    CitationUpdate,
    ReleaseCaptureResponse,
    ReleaseScopeRequest,
)
from civex.server.routers.file_access import (
    _from_this_machine,
    _unreachable,
    report_progress,
)
from civex.services import release_package
from civex.services.archive import build_download
from civex.services.file_access_service import MISSING_NOTE
from civex.services.progress import Progress
from civex.services.record_service import MAX_ZIP_FILE_COUNT, MAX_ZIP_TOTAL_SIZE
from civex.services.release_service import COMPARE_INLINE_MAX, ReleaseService
from civex.services.transfer_jobs import jobs

router = APIRouter(tags=["releases"], dependencies=[reads_whole_project()])


class ReleaseMetadata(BaseModel):
    title: str | None = Field(default=None, description="What the data is.")
    description: str | None = Field(default=None, description="A longer account.")
    doi: str | None = Field(default=None, description="A DOI, e.g. 10.1234/abcd.")
    citation: CitationUpdate | None = Field(
        default=None,
        description="Corrections to the release's frozen copy of the project's citation (the parts sent change; never its title or description). Not taken when a release is made: it freezes the project's.",
    )
    views: list[str] | None = Field(
        default=None,
        description="The views it offers (see `view_options`): what every download and deposit of it gives. Not part of its content.",
    )
    descriptions: bool | None = Field(
        default=None,
        description="Whether kinds' and fields' descriptions and terms go with every view of it, its Civex copy and a deposit.",
    )

    def values(self) -> dict[str, Any]:
        out = self.model_dump(exclude_unset=True)
        if self.citation is not None:
            out["citation"] = self.citation.values()
        return out


class ReleaseCreateRequest(ReleaseScopeRequest):
    name: str = Field(description="The version people cite, e.g. v1 or 2026-thesis.")
    title: str | None = Field(
        default=None,
        description="What the data is; the project's citation's title when not given.",
    )
    description: str | None = Field(
        default=None,
        description="A longer account; the project's citation's when not given.",
    )
    doi: str | None = Field(default=None, description="A DOI, e.g. 10.1234/abcd.")
    publish: bool = Field(
        default=True,
        description="False holds it back, frozen but not citable, downloadable or copyable, until published; it can be discarded meanwhile.",
    )
    capture: str | None = Field(
        default=None,
        description="Make it from this capture (POST /releases/captures): the data as it was when taken, which is also its date. Give no scope with it.",
    )
    views: list[str] | None = Field(
        default=None,
        description="The views it offers (civex, bagit, datapackage, datacite); all of them when not given.",
    )
    descriptions: bool = Field(
        default=True,
        description="Whether kinds' and fields' descriptions and terms go with every view of it.",
    )

    def chosen_scope(self) -> Any:
        """The scope asked for; None beside a capture when none was given (a
        capture brings its own)."""
        given = [
            name
            for name in ReleaseScopeRequest.model_fields
            # Neither says what is chosen (`below` only widens chosen records).
            if name not in ("include_workflows", "below")
            and getattr(self, name) is not None
        ]
        return None if self.capture is not None and not given else self.scope()


class CitationPreviewRequest(BaseModel):
    name: str = Field(default="", description="The version it would have.")
    title: str | None = Field(default=None, description="What the data is.")
    description: str | None = Field(default=None, description="A longer account.")
    doi: str | None = Field(default=None, description="A DOI, e.g. 10.1234/abcd.")

    def values(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True, exclude={"name"})


class ReasonRequest(BaseModel):
    reason: str = Field(description="Why, in plain words.")


class CodeFile(BaseModel):
    name: str = Field(description="Its path in the release (workflows/..., steps/...).")
    size: int = Field(default=0, description="Its size in bytes.")
    checked: bool = Field(
        default=True,
        description="Whether the secret check read it (not when it is not text or over 1 MiB).",
    )
    flag: str | None = Field(
        description="What the check found that looks like a secret; None when nothing."
    )
    line: int | None = Field(default=None, description="The line it was found on.")
    included: bool = Field(
        default=False,
        description="A flagged file its maker said holds no secret: it goes with every copy (any other flagged file is left out).",
    )


class CodeFileText(BaseModel):
    """One workflow file of a release, for its maker to read."""

    file: CodeFile
    text: str | None = Field(
        description="Its text; None when it is not text or over 1 MiB."
    )


class CodeReview(BaseModel):
    """The workflow code a release holds, for the person making it to look at
    before it is published."""

    hash: str = Field(
        description="Name it when confirming (POST .../code-review); empty until the files of a release made before they were listed are read (GET the release)."
    )
    files: list[CodeFile] = Field(description="Those the check flagged first.")
    needed: bool = Field(description="Whether it still waits to be looked at.")
    confirmed_by: str | None = None
    confirmed_at: str | None = None


class CodeReviewRequest(BaseModel):
    hash: str = Field(description="The `code.hash` of the list that was looked at.")
    include: list[str] = Field(
        default_factory=list,
        description="Flagged files that hold no secret: they go with every copy. Every other flagged file is left out.",
    )


class ViewOption(BaseModel):
    key: str = Field(description="What it is called in `views`.")
    label: str
    line: str = Field(description="What it is for, in one line.")
    version: str = Field(description="The version of the standard it is written in.")
    default: bool = Field(description="Whether a new release offers it.")


class ReleaseResponse(BaseModel):
    id: str
    name: str = Field(description="The version, e.g. v1.")
    title: str
    description: str | None
    citation: CitationModel = Field(
        description="The project's citation as it was when the release was made (its title and description are the release's own, above)."
    )
    doi: str | None
    scope: dict[str, Any] = Field(
        description="{} the whole project, {collections: [...]}, {query: {...}} or {records: [...]}."
    )
    content_hash: str = Field(
        description="sha256 over the records and the hashes of the files they cite (no file is read): identical data, identical hash."
    )
    bundle_sha256: str = Field(
        description="The bundle of records' own hash: where it is kept, and its download address under /files/."
    )
    bundle_size: int
    counts: dict[str, Any] = Field(
        description="What it holds: schemas, collections, records, files, bytes, workflows."
    )
    local_seq: int | None = Field(
        description="This copy's history position when it was made (None on a copy it was not made on)."
    )
    feed_seq: int | None = Field(
        description="The server's feed number it was made at, on a synced project."
    )
    civex_version: str
    created_at: str
    created_by: str | None
    updated_at: str | None
    withdrawn_at: str | None
    withdrawn_by: str | None
    withdrawn_reason: str | None
    published_at: str | None = Field(
        description="When it was published; None while a host holds it back (it can then be discarded)."
    )
    yanked_at: str | None = Field(
        description="When its data was given up; what is left is this record of it."
    )
    yanked_by: str | None
    yanked_reason: str | None
    views: list[str] = Field(
        description="The views it offers: what every download and deposit of it gives, besides release.json and CITATION.cff."
    )
    descriptions: bool = Field(
        default=True,
        description="Whether kinds' and fields' descriptions and terms go with every view.",
    )
    view_options: list[ViewOption] = Field(
        description="Every view a release can offer, in order."
    )
    view_problems: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Why a view it offers can't be made now (DataCite without a publisher), by view.",
    )
    code: CodeReview | None = Field(
        default=None,
        description="The workflow code it holds (None: none). Held back until someone confirms looking at it.",
    )
    file_name: str = Field(description="The name the bundle is saved under.")
    compare_in_background: bool = Field(
        default=False,
        description="Comparing it with the data now is long: run it as a job.",
    )

    @classmethod
    def from_dto(
        cls, r: ReleaseDTO, view_problems: dict[str, list[str]] | None = None
    ) -> "ReleaseResponse":
        d = r.to_dict()
        d.setdefault("local_seq", None)
        code, seen = d.pop("code", None), d.pop("code_confirmed", None) or {}
        left = set(left_out_code(code, seen))
        review = (
            CodeReview(
                hash=code.get("hash") or "",
                files=[
                    CodeFile(
                        **_file_fields(f),
                        included=bool(f.get("flag")) and f["name"] not in left,
                    )
                    for f in code.get("files") or []
                ],
                needed=ReleaseService.code_needs_a_look(r),
                confirmed_by=seen.get("by"),
                confirmed_at=seen.get("at"),
            )
            if code
            else None
        )
        return cls(
            **d,
            code=review,
            view_options=[
                ViewOption(
                    key=v.key,
                    label=v.label,
                    line=v.line,
                    version=v.version,
                    default=v.key in release_views.DEFAULT,
                )
                for v in release_views.VIEWS
            ],
            view_problems=view_problems or {},
            file_name=f"release-{r.name}.civex.zip",
            compare_in_background=int(r.counts.get("records") or 0)
            > COMPARE_INLINE_MAX,
        )


class CitationResponse(BaseModel):
    text: str = Field(description="One paragraph for a reference list.")
    bibtex: str = Field(description="A BibTeX @misc entry.")
    cff: str = Field(description="CITATION.cff (Citation File Format 1.2.0).")


class VerifyResponse(BaseModel):
    name: str
    matches: bool = Field(description="It holds exactly what it was made with.")
    expected: str = Field(description="The content hash recorded when it was made.")
    actual: str | None = Field(description="The content hash found now.")
    bundle_intact: bool = Field(
        description="The bundle's bytes match the hash it is kept under."
    )
    files: int = Field(description="Files its records cite.")
    files_not_here: int = Field(description="Of those, recorded on no drive here.")
    files_unchecked: int = Field(
        description="Of those here, never read back against their hash."
    )
    files_read: int = Field(description="Deep: files read back.")
    files_bad: list[str] = Field(description="Deep: files whose bytes didn't match.")
    deep: bool
    problems: list[str] = Field(description="What is wrong, in plain words.")
    notes: list[str] = Field(description="What is worth knowing, in plain words.")


class ReleasePlanResponse(BaseModel):
    records: int
    collections: dict[str, int] = Field(description="Records per collection.")
    schemas: int
    files: int = Field(description="Files the records cite (not copied: owned).")
    file_bytes: int
    by_drive: list[dict[str, Any]] = Field(
        description="Where those files are: {volume (None: not here), files, bytes}."
    )
    workflows: int
    feed_seq: int | None = Field(description="The server's feed number now.")
    local_seq: int = Field(description="This copy's history position now.")
    unsent: int = Field(
        description="Changes the server hasn't got: a release waits for none."
    )
    omitted_files: int = Field(default=0, description="Files the rules leave out.")
    omitted_bytes: int = 0
    omitted_by_kind: dict[str, KindTotals] = Field(
        default_factory=dict, description="Left out, by kind of file (extension)."
    )
    omitted_by_reason: dict[str, int] = Field(
        default_factory=dict, description="Left out, by reason: kind, too large, field."
    )
    kept_by_kind: dict[str, KindTotals] = Field(
        default_factory=dict,
        description="What stays, by kind of file: to choose what to leave out.",
    )
    fit: ReleaseFitResponse | None = Field(
        default=None, description="Against the target's limits, when given."
    )


class ReleasePlanRequest(ReleaseScopeRequest):
    target: str | None = Field(
        default=None,
        description="A repository to check the release against: `zenodo`. Or give the limits below.",
    )
    max_bytes: int | None = Field(
        default=None, ge=0, description="Most bytes of files the target takes in all."
    )
    max_file_bytes: int | None = Field(
        default=None, ge=0, description="Most bytes in one file the target takes."
    )


class KindTotals(BaseModel):
    files: int
    bytes: int


class ReleaseFitResponse(BaseModel):
    fits: bool
    bytes: int = Field(description="Bytes of files the release would carry.")
    over_bytes: int = Field(description="How far over the target's total it is.")
    largest_file_too_big: bool
    drop: list[dict[str, Any]] = Field(
        description="Kinds of file to leave out, largest first: {kind, files, bytes, accept}; `accept` goes in `rules.not_kinds`."
    )
    enough: bool = Field(description="Whether leaving those out is enough.")


class ReleaseEstimateRequest(ReleasePlanRequest):
    sample: int = Field(
        default=20_000,
        ge=1,
        le=100_000,
        description="How many records to read; the figures are scaled from them.",
    )


class ReleaseEstimateResponse(BaseModel):
    estimated: bool = Field(
        description="True when the figures are scaled from a sample; false when every record in scope was read."
    )
    sampled: int = Field(description="Records read.")
    records: int = Field(
        description="Records in scope (the records above chosen ones not counted)."
    )
    collections: dict[str, int] = Field(description="Records per collection.")
    files: int = Field(description="About how many files the release would carry.")
    file_bytes: int
    omitted_files: int = Field(
        description="About how many files the rules leave out (and list)."
    )
    omitted_bytes: int
    omitted_by_kind: dict[str, KindTotals]
    omitted_by_reason: dict[str, int]
    kept_by_kind: dict[str, KindTotals]
    kept_by_field: dict[str, KindTotals] = Field(
        description="What each file field carries, by `kind.field`."
    )
    omitted_by_field: dict[str, KindTotals] = Field(
        description="What the rules leave out of each file field, by `kind.field` (a field left out altogether too)."
    )
    largest_file: int = Field(description="The largest file seen in the sample.")
    fit: ReleaseFitResponse | None = Field(
        default=None,
        description="Against the target's limits, when given (from the sample: a single file too big may be missed).",
    )


class YankPlanResponse(BaseModel):
    name: str
    files: int = Field(description="Files the release keeps now.")
    unused_files: int = Field(
        description="Of those, used by nothing else: a clean-up then removes them."
    )
    unused_bytes: int
    kept_files: int = Field(description="Of those, still used by something else.")


class ReleaseExportRequest(BaseModel):
    mode: str = Field(
        default="link",
        description="link: a folder on the drive holding most of the files; copy: copies on `volume`.",
    )
    volume: str | None = Field(default=None, description="Where copies go (copy).")
    name: str | None = Field(default=None, description="The folder's name.")
    folder: str | None = Field(
        default=None,
        description="Any folder of this computer to make it in (as "
        "`<folder>/<name>`), instead of a drive's exports folder. With `link` "
        "the files are linked where that is possible there and copied where "
        "it is not.",
    )
    allow_partial: bool = Field(
        default=False, description="Make it with what can be reached."
    )
    open: bool = Field(default=False, description="Open the folder when made.")


class ReleaseGatherRequest(BaseModel):
    volume: str = Field(description="The drive to put the release's files on.")


class CollectionComparisonResponse(BaseModel):
    collection_id: str
    collection: str | None = Field(
        description="The collection's name now (or as it was, when it is gone)."
    )
    added: int = Field(description="In the release's scope now, not in it.")
    changed: int = Field(description="In both; its values or place differ.")
    removed: int = Field(description="In it, and not live now (deleted or purged).")
    in_scope: bool = Field(description="The collection is one the release covers.")


class StructureChangeResponse(BaseModel):
    kind: str = Field(description="schema or field.")
    change: str = Field(description="added, removed or changed.")
    name: str | None = Field(description="Its name now (or as it was, if removed).")
    schema_name: str | None = Field(
        default=None, alias="schema", description="For a field: its schema."
    )
    what: list[str] = Field(description="For a change: the attributes that differ.")


class ComparisonResponse(BaseModel):
    name: str
    records: int = Field(description="Records the release holds.")
    unchanged: int = Field(description="Of those, the same now.")
    added: int = Field(description="Records in its scope now that it doesn't hold.")
    changed: int = Field(description="Records it holds whose values or place differ.")
    removed: int = Field(description="Records it holds that are not live now.")
    collections: list[CollectionComparisonResponse]
    structure: list[StructureChangeResponse] = Field(
        description="Schemas and fields added, removed or changed since (a rename is a change)."
    )
    at: int = Field(description="The history position it was worked out at.")


class ComparedRecordResponse(BaseModel):
    id: str
    name: str | None = Field(description="The record's name (as it was, if removed).")
    collection: str | None
    schema_name: str | None = Field(alias="schema")
    live: bool = Field(description="False for a removed record, read from the release.")


class ComparedRecordsResponse(BaseModel):
    total: int = Field(description="How many records this kind of difference means.")
    items: list[ComparedRecordResponse]


class RecordDifferenceResponse(BaseModel):
    field: str = Field(description="The field's id, or dataset_id / parent_record_id.")
    label: str | None = Field(description="The field's name now.")
    dtype: str | None
    before: Any = Field(description="The value in the release.")
    after: Any = Field(description="The value now.")


def _limits(body: ReleasePlanRequest) -> tuple[int | None, int | None]:
    """The limits a plan is checked against: the target's, unless given."""
    from civex.domain.deposit_targets import ZENODO_LIMITS

    max_bytes, max_file = body.max_bytes, body.max_file_bytes
    if body.target:
        if body.target.lower() != "zenodo":
            raise ValidationError("The only target known is zenodo")
        max_bytes = ZENODO_LIMITS.max_bytes if max_bytes is None else max_bytes
        max_file = ZENODO_LIMITS.max_file_bytes if max_file is None else max_file
    return max_bytes, max_file


@router.get("/releases", response_model=list[ReleaseResponse])
def list_releases(ctx: AppContext = Depends(get_ctx, scope="function")):
    """Every release, newest first."""
    return [ReleaseResponse.from_dto(r) for r in ctx.release_svc.list_all()]


@router.post("/releases/plan", response_model=ReleasePlanResponse)
def plan_release(
    body: ReleasePlanRequest, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """What a release of this scope and rules would hold, without making it:
    records per collection, the files they cite (after the rules) and what the
    rules leave out, by kind; with a target (or its limits) whether it fits and
    what to leave out if it does not."""
    max_bytes, max_file = _limits(body)
    plan = ctx.release_svc.plan(
        body.scope(),
        body.include_workflows,
        max_bytes=max_bytes,
        max_file_bytes=max_file,
        check_fit=bool(body.target or max_bytes is not None or max_file is not None),
    )
    return ReleasePlanResponse(**plan.to_dict())


@router.post("/releases/estimate", response_model=ReleaseEstimateResponse)
def estimate_release(
    body: ReleaseEstimateRequest, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """About what a release of this scope and rules would hold, from a sample
    of its records (fast however large the project): records per collection,
    the files kept and left out by kind and by file field (`kind.field`),
    scaled to the whole scope. `estimated` is false when every record in
    scope was read. Same body as `/releases/plan`, which stays the exact
    count a release is made by."""
    max_bytes, max_file = _limits(body)
    est = ctx.release_svc.estimate(
        body.scope(),
        sample=body.sample,
        max_bytes=max_bytes,
        max_file_bytes=max_file,
        check_fit=bool(body.target or max_bytes is not None or max_file is not None),
    )
    return ReleaseEstimateResponse(**est.to_dict())


@router.get("/citation", response_model=CitationModel)
def get_citation(ctx: AppContext = Depends(get_ctx, scope="function")):
    """The project's citation: who made the data, its licence, funding and
    related works. Each release made from now on freezes a copy of it; a host
    keeps it, and it is never synced to a device."""
    return CitationModel.from_citation(ctx.release_svc.project_citation())


@router.patch("/citation", response_model=CitationModel)
def update_citation(
    body: CitationUpdate, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """Change the parts of the project's citation sent; the rest stay.
    Releases already made keep their own copy. Needs `release`."""
    changed = ctx.release_svc.update_project_citation(body.values())
    ctx.commit()
    return CitationModel.from_citation(changed)


@router.get("/citation/lists", response_model=CitationListsResponse)
def citation_lists():
    """The words a citation takes from DataCite (roles, relations, kinds of
    identifier, resource types) and a few common licences for data."""
    return CitationListsResponse(
        roles=list(citing.CONTRIBUTOR_TYPES),
        relations=list(citing.RELATION_TYPES),
        schemes=list(citing.IDENTIFIER_TYPES),
        resource_types=list(citing.RESOURCE_TYPES),
        licences=dict(citing.COMMON_LICENCES),
    )


@router.post("/releases/citation-preview", response_model=CitationResponse)
def preview_citation(
    body: CitationPreviewRequest, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """How a release with these details would be cited, before it is made."""
    values = body.values()
    return CitationResponse(
        **{
            form: ctx.release_svc.preview(values, body.name, form)
            for form in rules.CITATION_FORMATS
        }
    )


@router.post("/releases", response_model=ReleaseResponse, status_code=201)
def create_release(
    body: ReleaseCreateRequest,
    progress: Progress | None = Depends(report_progress),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Freeze the scope as a release: write the bundle of its records, hash
    it (the hash covers each cited file by its sha256), add a CITATION.cff
    (and a datacite.json when the citation names a publisher),
    keep it in the project's storage and own the files the records cite
    (where they are: nothing is copied, and no drive is asked). Needs
    permission to change the project's structure. Refused on a synced copy
    with changes the server hasn't got yet (sync first)."""
    with ctx.unlimited():
        made = ctx.release_svc.create(
            body.name,
            body.title,
            body.chosen_scope(),
            description=body.description,
            doi=body.doi,
            include_workflows=body.include_workflows,
            progress=progress,
            publish=body.publish,
            capture=body.capture,
            views=body.views,
            descriptions=body.descriptions,
        )
    ctx.commit()
    return ReleaseResponse.from_dto(made)


@router.post(
    "/releases/captures", response_model=ReleaseCaptureResponse, status_code=201
)
def capture_release(
    body: ReleaseScopeRequest, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """Take what a release of this scope would hold, as it is now, to make
    the release from later (`POST /releases` with `capture`): a host that
    makes releases in the background takes one when a release is asked for,
    so the release is the data as it was then. Its records are copied in the
    database (none goes through the server's memory), so taking a large one
    takes a while. Kept until the release is made from it or it is
    discarded. Needs `release` and the right to read every collection; code
    is not part of a capture."""
    if body.include_workflows:
        raise ValidationError("A capture can't include code")
    with ctx.unlimited():
        taken = ctx.release_svc.capture(body.scope())
    ctx.commit()
    return ReleaseCaptureResponse.from_dto(taken)


@router.delete("/releases/captures/{capture_id}", status_code=204)
def discard_capture(
    capture_id: str, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """Give up a capture no release will be made from; what it holds is
    freed."""
    with ctx.unlimited():
        ctx.release_svc.discard_capture(capture_id)
    ctx.commit()


def _file_fields(f: dict[str, Any]) -> dict[str, Any]:
    return {k: f[k] for k in ("name", "size", "checked", "flag", "line") if k in f}


@router.get("/releases/{name}", response_model=ReleaseResponse)
def get_release(name: str, ctx: AppContext = Depends(get_ctx, scope="function")):
    """One release's citation details and manifest, by name or id."""
    release = ctx.release_svc.get(name)
    release = dataclasses.replace(release, code=ctx.release_svc.code_of(release))
    return ReleaseResponse.from_dto(release, ctx.release_svc.view_problems(release))


@router.get("/releases/{name}/code/{path:path}", response_model=CodeFileText)
def release_code_file(
    name: str, path: str, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """One workflow file the release holds, for whoever makes releases to
    read before confirming its code: only the files its code listing names;
    the text of one over 1 MiB or not text is not given."""
    entry, text = ctx.release_svc.code_file(name, path)
    return CodeFileText(file=CodeFile(**_file_fields(entry)), text=text)


@router.patch("/releases/{name}", response_model=ReleaseResponse)
def correct_release(
    name: str,
    body: ReleaseMetadata,
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Correct a release's citation details: its title, description and DOI,
    and its frozen copy of the project's citation (`citation`: the parts
    sent). The project's citation is not changed. Its content never changes;
    the correction is in history."""
    release = ctx.release_svc.correct(name, **body.values())
    problems = ctx.release_svc.view_problems(release)
    ctx.commit()
    return ReleaseResponse.from_dto(release, problems)


@router.post("/releases/{name}/withdraw", response_model=ReleaseResponse)
def withdraw_release(
    name: str, body: ReasonRequest, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """Mark a release withdrawn, saying why. It keeps its data."""
    release = ctx.release_svc.withdraw(name, body.reason)
    ctx.commit()
    return ReleaseResponse.from_dto(release)


@router.post("/releases/{name}/publish", response_model=ReleaseResponse)
def publish_release(name: str, ctx: AppContext = Depends(get_ctx, scope="function")):
    """Make a release a host held back available to cite, download and copy."""
    release = ctx.release_svc.publish(name)
    ctx.commit()
    return ReleaseResponse.from_dto(release)


@router.post("/releases/{name}/code-review", response_model=ReleaseResponse)
def confirm_release_code(
    name: str,
    body: CodeReviewRequest,
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Confirm the workflow code the release holds has been looked at (the
    list named by `hash`) and holds no password, key or token: until then it
    can't be published or deposited. Flagged files are left out of every
    copy unless named in `include`. 422 when the list is not what it holds."""
    release = ctx.release_svc.confirm_code(name, body.hash, body.include)
    ctx.commit()
    return ReleaseResponse.from_dto(release, ctx.release_svc.view_problems(release))


@router.post("/releases/{name}/discard", status_code=204)
def discard_release(name: str, ctx: AppContext = Depends(get_ctx, scope="function")):
    """Remove a release that was never published, so its name can be used
    again; its files and bundle are let go. Answered 409 for one that was
    published (withdrawn or yanked too): yank it instead."""
    ctx.release_svc.discard(name)
    ctx.commit()


@router.get("/releases/{name}/yank", response_model=YankPlanResponse)
def plan_yank(name: str, ctx: AppContext = Depends(get_ctx, scope="function")):
    """What yanking the release would give up: how many of its files (and
    bytes) nothing else uses, so a clean-up then removes them, and how many
    stay for their other users. Counted from the catalog by the clean-up's
    own rule; nothing changes."""
    return YankPlanResponse(**ctx.release_svc.plan_yank(name).to_dict())


@router.post("/releases/{name}/yank", response_model=ReleaseResponse)
def yank_release(
    name: str,
    body: ReasonRequest,
    confirm: str | None = None,
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Give the release's data up for good, saying why: it stops keeping its
    files and its bundle (a clean-up removes what nothing else uses), and what
    is left is a record of it (name, hash, citation, who, when and why) that a
    citation still finds. It is withdrawn too. Can't be undone, so `confirm`
    must be the release's name (422 otherwise)."""
    rules.require_typed_name(ctx.release_svc.get(name).name, confirm)
    release = ctx.release_svc.yank(name, body.reason)
    ctx.commit()
    return ReleaseResponse.from_dto(release)


@router.get("/releases/{name}/citation", response_model=CitationResponse)
def cite_release(name: str, ctx: AppContext = Depends(get_ctx, scope="function")):
    """How to cite a release: a paragraph, BibTeX and CITATION.cff."""
    release = ctx.release_svc.get(name)
    ctx.release_svc.require_published(release)
    facts = ctx.release_svc.facts(release)
    return CitationResponse(
        text=rules.citation_text(facts),
        bibtex=rules.bibtex(facts),
        cff=rules.citation_cff(facts),
    )


@router.post("/releases/{name}/verify", response_model=VerifyResponse)
def verify_release(
    name: str,
    deep: bool = False,
    progress: Progress | None = Depends(report_progress),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Whether the release still holds what it was made with: its bundle read
    back and its content hash recomputed, and every file it cites recorded on
    a drive here (no file is read). With `deep`, every file here is read back
    against its hash too: a long job for a large release, reporting its
    progress like an export (`X-Civex-Progress`)."""
    result = ctx.release_svc.verify(name, deep=deep, progress=progress)
    if deep:
        ctx.commit()  # the copies read back are marked checked
    return VerifyResponse(**result.to_dict())


@router.post("/releases/{name}/files/plan")
def plan_release_files(
    name: str,
    progress: Progress | None = Depends(report_progress),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Every file the release cites at its path in the record hierarchy (the
    same paths as any export), whether each can be reached now (what can't,
    grouped by drive, with what to do), and whether it is small enough to
    download as a zip (`zip_allowed`). Who may make
    releases can plan one held back too, to see which files it cites and how
    many are here (`total` cited, `available` present, `missing.files`);
    others get 404."""
    plan = ctx.release_svc.file_plan(name, progress)
    out = plan.to_dict(False)
    out["zip_allowed"] = _zip_allowed(plan)
    return out


@router.post(
    "/releases/{name}/files/export", dependencies=[requires(SERVER_PATH_EXPORT)]
)
def export_release_files(
    name: str,
    body: ReleaseExportRequest,
    request: Request,
    progress: Progress | None = Depends(report_progress),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Make a folder of the release's files, as any export makes one (`link`:
    on the drive holding most of them, hard links where it can; `copy`: copies
    on `volume`; or in any `folder` of this computer): the files under
    `data/files/`, beside them in `data/` the views the release offers (its
    records as `POST /bundle/import` reads them back, the tables and
    `datapackage.json`, `datacite.json`), `release.json` and `CITATION.cff`,
    and with BagIt ticked the folder made a bag. 409 as an export when files are
    out of reach or the drive can't be written to."""
    try:
        with ctx.release_svc.whole_plan(name, progress) as (access, selection, plan):
            folder_name = body.name or f"release-{name}"
            # The files go under data/files/; the tables are the bag's own.
            files_only = dataclasses.replace(plan, tables=[])
            if body.folder:
                result = access.export(
                    selection,
                    Path(body.folder) / safe_segment(folder_name, "release"),
                    body.mode,
                    allow_partial=body.allow_partial,
                    plan=files_only,
                    progress=progress,
                    prefix=release_package.FILES,
                )
            else:
                result = access.export_managed(
                    selection,
                    folder_name,
                    body.mode,
                    body.volume,
                    allow_partial=body.allow_partial,
                    plan=files_only,
                    progress=progress,
                    prefix=release_package.FILES,
                )
            dest = Path(result.dest)
            ctx.release_svc.write_bag(
                name,
                dest,
                plan,
                access=access,
                selection=selection,
                # Into the marker before the tag manifest lists it.
                record=lambda made: access.add_to_export(dest, made),
            )
    except FilesUnavailableError as e:
        return _unreachable(e)
    except LinksNotPossibleError as e:
        return JSONResponse(
            status_code=409, content={"detail": str(e), "code": "links_not_possible"}
        )
    except CivexError as e:
        raise unprocessable(e)
    opened = (
        body.open
        and OPEN_FOLDER in ctx.features
        and _from_this_machine(request)
        and fs_open.open_folder(Path(result.dest))
    )
    return {**result.to_dict(), "opened": bool(opened)}


@router.post("/releases/{name}/files/zip")
def zip_release_files(
    name: str,
    allow_partial: bool = False,
    progress: Progress | None = Depends(report_progress),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """The release's files (with its manifest and citation) as one zip, for a
    release small enough to download (at most the zip limit); a larger one is
    made into a folder on a drive instead (422)."""
    with ctx.release_svc.whole_plan(name, progress) as (access, selection, plan):
        if not _zip_allowed(plan):
            raise HTTPException(
                422,
                detail="This release is too large to download as one zip: make "
                "a folder of it on a drive instead.",
            )
        if not plan.complete and not allow_partial:
            return _unreachable(FilesUnavailableError(plan))
        with temp_paths() as tmp:
            scratch = new_temp_dir()
            tmp.append(scratch)
            bag = scratch / "bag"
            bag.mkdir()
            # The note of files that couldn't be reached is the bag's, so its
            # tag manifest lists it.
            note = access.missing_note(plan)
            if note:
                (bag / MISSING_NOTE).write_text(note, "utf-8")
            beside = ctx.release_svc.write_bag(
                name, bag, plan, access=access, selection=selection
            )
            try:
                download = build_download(
                    access,
                    ctx.file_svc,
                    selection,
                    dataclasses.replace(plan, tables=[]),
                    scratch,
                    name=f"release-{name}",
                    beside=beside
                    + ([(MISSING_NOTE, bag / MISSING_NOTE)] if note else []),
                    progress=progress,
                    prefix=release_package.FILES,
                    missing_note=False,
                    fixed_date=True,
                )
            except FileNotFoundError as e:
                raise HTTPException(404, detail=f"A file is no longer stored: {e}")
            tmp.remove(scratch)
            return serve(download.path, download.media_type, download.filename, scratch)


@router.post(
    "/releases/{name}/files/gather",
    status_code=202,
    dependencies=[requires(VOLUMES)],
)
def gather_release_files(
    name: str,
    body: ReleaseGatherRequest,
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Put the release's files on one drive, as any move does (one at a time,
    safe to pause, cancel or lose power; see /store/transfers). Only the
    release's own copies move: a copy its records use elsewhere stays, so it
    is copied."""
    record = jobs.start(ctx.release_svc.gather_spec(name, body.volume))
    return {
        "transfer_id": record.id,
        "volume": body.volume,
        "files": record.plan.files if record.plan else 0,
        "bytes": record.plan.bytes if record.plan else 0,
    }


def _zip_allowed(plan: Any) -> bool:
    return (
        len(plan.items) <= MAX_ZIP_FILE_COUNT
        and sum(i.size for i in plan.items) <= MAX_ZIP_TOTAL_SIZE
    )


@router.post("/releases/{name}/compare", response_model=ComparisonResponse)
def compare_release(
    name: str,
    progress: Progress | None = Depends(report_progress),
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """The release compared with the data now, record by record (never from
    history, so every copy answers the same): records added to its scope,
    changed and removed, per collection, and the schemas and fields added,
    removed or changed since. A large release reports its progress
    (`X-Civex-Progress`); the answer is kept until the data changes."""
    return ComparisonResponse(**ctx.release_svc.compare(name, progress).to_dict())


@router.get("/releases/{name}/compare/records", response_model=ComparedRecordsResponse)
def compared_records(
    name: str,
    kind: str,
    offset: int = 0,
    limit: int = 50,
    collection: str | None = None,
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """A page of the records one kind of difference (`added`, `changed`,
    `removed`) means, in one collection (by id) when given. Removed records
    are read from the release itself."""
    total, items = ctx.release_svc.compared_records(
        name, kind, offset, min(limit, 500), collection
    )
    return ComparedRecordsResponse(
        total=total, items=[ComparedRecordResponse(**i) for i in items]
    )


@router.get(
    "/releases/{name}/compare/records/{record_id}",
    response_model=list[RecordDifferenceResponse],
)
def record_differences(
    name: str, record_id: str, ctx: AppContext = Depends(get_ctx, scope="function")
):
    """How one record differs from the release's copy of it, field by field
    (value in the release, value now), and its place when it moved."""
    return [
        RecordDifferenceResponse(**dataclasses.asdict(c))
        for c in ctx.release_svc.record_differences(name, record_id)
    ]


class ReleaseSaveRequest(BaseModel):
    folder: str | None = Field(
        default=None,
        description="The folder on this computer to put it in (any folder: an "
        "external drive, a shared folder); none: the project's own exports "
        "folder.",
    )
    open: bool = Field(
        default=True, description="Open the folder it is in when done (this machine)."
    )


class ReleaseSavedResponse(BaseModel):
    path: str = Field(description="Where the file was written.")
    opened: bool = Field(description="Whether its folder was opened.")


@router.post(
    "/releases/{name}/save",
    response_model=ReleaseSavedResponse,
    dependencies=[requires(SERVER_PATH_EXPORT)],
)
def save_release(
    name: str,
    body: ReleaseSaveRequest,
    request: Request,
    ctx: AppContext = Depends(get_ctx, scope="function"),
):
    """Write a release's bundle of records straight into a folder of this
    computer, instead of downloading it through the browser. 404 when it
    can't be had (or it was yanked) or there is no such folder; 422 when the
    folder can't be written to."""
    try:
        dest = ctx.file_access_svc.save_to(
            body.folder,
            ctx.release_svc.file_name_for(name),
            lambda path: ctx.release_svc.write_copy(name, path),
        )
    except CivexError as e:
        raise unprocessable(e)
    opened = (
        body.open
        and OPEN_FOLDER in ctx.features
        and _from_this_machine(request)
        and fs_open.open_folder(dest.parent)
    )
    return ReleaseSavedResponse(path=str(dest), opened=bool(opened))


@router.get(
    "/releases/{name}/bundle",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/zip": {}}}},
)
def download_release(name: str, ctx: AppContext = Depends(get_ctx)):
    """Download a release as one bundle that carries its files: the frozen
    records, `release.json` and `CITATION.cff`, and every file the records cite.
    Read it into a new project with `civex clone <repo-url> --release NAME` or
    `civex bundle import`. It is built on disk and streamed from there, so its
    size is bounded by disk, not memory. A file that can't be read is named in
    its `bundle.json`. 404 when the bundle can't be had (or the release was
    yanked)."""
    try:
        bundle = ctx.release_svc.full_bundle(name)
    except FileNotFoundError:
        raise HTTPException(
            404,
            detail="The bundle is not on this computer and the server couldn't send it",
        )
    file_name = quote(ctx.release_svc.file_name_for(bundle.release.name))

    def chunks() -> Iterator[bytes]:
        # Each file is looked up as its turn comes, so the context lives as long
        # as the answer does; its connection is given back before every chunk,
        # which a slow reader may take long over.
        for chunk in bundle:
            if ctx.in_transaction():
                ctx.commit()
            yield chunk

    return StreamingResponse(
        chunks(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="release.civex.zip"; '
            f"filename*=UTF-8''{file_name}"
        },
    )
