from __future__ import annotations

from dataclasses import asdict
from typing import Generator, Optional, TypeVar

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from civex.context import AppContext, context_factory
from civex.domain.dtos import (
    RecordBulkEditResultDTO,
    RecordMoveResultDTO,
    RestoreSetResultDTO,
)
from civex.domain.exceptions import NotFoundError, ValidationError
from civex.domain.query import RecordQuery
from civex.domain.summary import (
    SummaryRequest,
    parse_group_by,
    parse_measure,
    table_of,
)
from civex.domain.tables import check_format, extension, media_type
from civex.server.background import run_pending_jobs
from civex.server.deps import get_ctx, get_read_ctx
from civex.server.downloads import new_temp_path, serve, temp_paths
from civex.server.models import (
    RecordSyncResponse,
    BulkEditPlanResponse,
    BulkEditRequest,
    BulkEditResponse,
    CreateRecordRequest,
    MoveRecordsRequest,
    MoveRecordsResponse,
    PaginatedRecordResponse,
    QualityFindingResponse,
    RecordsCountResponse,
    QualityRecordsRequest,
    QualityRecordsResponse,
    QualityReportResponse,
    RecordQueryRequest,
    RecordDeletePreviewResponse,
    RecordMovePlanResponse,
    RecordLabelResponse,
    RecordLabelsRequest,
    RestoreSelectedRequest,
    RestoreSelectedResponse,
    OrphanResponse,
    OrphansResponse,
    RecordRef,
    RecordResponse,
    RecordSelectionRequest,
    RecordPointsRequest,
    RecordPointsResponse,
    RecordSummaryRequest,
    RecordSummaryResponse,
    RestorePlanResponse,
    ReferrerGroupResponse,
    UpdateRecordRequest,
)
from civex.server.query_params import record_query
from civex.server.routers.file_access import report_progress
from civex.services.archive import write_zip
from civex.services.progress import Progress
from civex.domain.geo import is_geometry
from civex.services.table_files import write_table

T = TypeVar("T")


def _in_chunks(
    ctx: AppContext,
    chunks: Generator[T, None, None],
    progress: Progress | None,
    empty: T,
) -> tuple[T, bool, str | None]:
    """Drive work done a chunk at a time: commit after each (so other saves go
    in between two and nothing holds the database for the whole job), and stop
    before the next when the person asked to. What was committed stays.

    Returns what the last chunk said; whether it ended with work left (stopped
    by the person, or by something that changed meanwhile: `progress` knows how
    many steps there were); and, when a later chunk failed (a record added that
    now blocks it, say), why. A failure before any chunk was done is raised as
    it always was; after that the answer says how far it got, since what is
    done stays done."""
    last, problem = empty, None
    done_any = False
    try:
        with ctx.chunked_writes() as turn:
            for last in chunks:
                done_any = True
                # Give way to other writers only when there is more to write.
                if ctx.record_svc.chunks_left:
                    turn()
                else:
                    ctx.commit()
                if progress is not None and progress.cancelled:
                    chunks.close()
                    break
    except Exception as e:
        if not done_any:
            raise
        ctx.rollback()
        problem = (
            str(e)
            if isinstance(e, (ValidationError, NotFoundError, ValueError))
            else "Something changed while it ran."
        )
    return last, progress is not None and progress.unfinished, problem


router = APIRouter(tags=["records"])


@router.get("/records", response_model=list[RecordResponse])
def search_records_global(
    schema: str = Query(..., description="Schema name to search within"),
    search: Optional[str] = Query(
        default=None,
        description="Text to look for in the records' values, as for "
        "listing records; a record id prefix matches too.",
    ),
    search_field: list[str] = Query(
        default=[],
        description="Repeatable field name of 'schema': look for 'search' "
        "only in these. Omitted, every searchable field.",
    ),
    limit: int = Query(default=20, le=100),
    reachable_from: Optional[str] = Query(
        default=None,
        description="Collection name: only records a record in that "
        "collection may reference -- its own collection's and those of "
        "global collections. What a reference picker should pass.",
    ),
    ctx: AppContext = Depends(get_read_ctx),
):
    try:
        items = ctx.record_svc.find_by_schema(
            schema,
            search=search or None,
            limit=limit,
            reachable_from=reachable_from or None,
            search_fields=search_field or None,
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    return [RecordResponse.from_dto(r) for r in items]


@router.get("/records/search", response_model=list[RecordResponse])
def search_records(
    q: str = Query(
        ...,
        min_length=1,
        description="Text to find in a record's values, or the start of its id.",
    ),
    limit: int = Query(default=20, ge=1, le=100),
    collection: Optional[str] = Query(
        default=None,
        description="Collection name: only search records in it. Omitted, "
        "every collection is searched.",
    ),
    ctx: AppContext = Depends(get_read_ctx),
):
    """Search records of every schema in one query, best match first -- what
    the web UI's jump-to box uses. Each result's `collection` says where it
    lives. Records that are deleted, or in a deleted collection or schema,
    are never returned."""
    try:
        items = ctx.record_svc.search(q, limit=limit, collection=collection or None)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    return [RecordResponse.from_dto(r) for r in items]


def _page(
    ctx: AppContext,
    query: RecordQuery,
    columns: list[str],
    child_counts: bool,
    limit: int,
    offset: int,
    cursor: str | None = None,
    estimate: bool = False,
) -> PaginatedRecordResponse:
    if cursor and offset:
        raise HTTPException(422, detail="Give 'cursor' or 'offset', not both")
    try:
        next_cursor: str | None = None
        if cursor or not offset:
            # Keyset: the first page too, so it can hand out the cursor.
            page = ctx.record_svc.query_records_page(
                query,
                limit=limit,
                cursor=cursor,
                columns=columns or None,
                child_counts=child_counts,
            )
            items, next_cursor = page.items, page.next_cursor
        else:
            items = ctx.record_svc.query_records(
                query,
                limit=limit,
                offset=offset,
                columns=columns or None,
                child_counts=child_counts,
            )
        if estimate:
            total, estimated = ctx.record_svc.estimate_records(query)
        else:
            total, estimated = ctx.record_svc.count_records(query), False
    except (NotFoundError, ValueError, ValidationError) as e:
        raise HTTPException(404 if isinstance(e, NotFoundError) else 422, detail=str(e))
    return PaginatedRecordResponse(
        items=[RecordResponse.from_dto(r) for r in items],
        total=total,
        offset=offset,
        limit=limit,
        total_estimated=estimated,
        next_cursor=next_cursor,
    )


_COLUMNS = Query(
    default=[],
    description="Repeatable column names whose values aren't in a record's "
    "own 'data' -- inherited fields and 'ref_field.target_field' joins -- "
    "returned under each record's 'derived'.",
)
_CURSOR = Query(
    default=None,
    description="Opaque 'next_cursor' of the previous page: continue strictly "
    "after its last record. Costs the same at any depth and is stable while "
    "records are added or removed, unlike 'offset' (which it replaces; give "
    "one or the other). Sorted and searched lists page by it too.",
)
_ESTIMATE = Query(
    default=False,
    description="Take 'total' from the query planner's estimate instead of "
    "counting (PostgreSQL; elsewhere the count is exact). 'total_estimated' "
    "says which it is.",
)
_CHILD_COUNTS = Query(
    default=False,
    description="Attach each record's live child count per child schema.",
)


@router.get(
    "/collections/{dataset_name}/records", response_model=PaginatedRecordResponse
)
def list_records(
    dataset_name: str,
    query: RecordQuery = Depends(record_query),
    columns: list[str] = _COLUMNS,
    child_counts: bool = _CHILD_COUNTS,
    limit: int = Query(default=50, le=1000),
    offset: int = Query(default=0, ge=0),
    cursor: Optional[str] = _CURSOR,
    estimate: bool = _ESTIMATE,
    ctx: AppContext = Depends(get_read_ctx),
):
    """List records in a collection, paginated, filtered and sorted.

    'where' and 'filter' can be combined -- the equality checks from 'where'
    are AND-combined with the 'filter' tree, if both are given.
    """
    query.collection = dataset_name
    return _page(ctx, query, columns, child_counts, limit, offset, cursor, estimate)


@router.get("/records/all", response_model=PaginatedRecordResponse)
def list_all_records(
    query: RecordQuery = Depends(record_query),
    columns: list[str] = _COLUMNS,
    child_counts: bool = _CHILD_COUNTS,
    limit: int = Query(default=50, le=1000),
    offset: int = Query(default=0, ge=0),
    cursor: Optional[str] = _CURSOR,
    estimate: bool = _ESTIMATE,
    ctx: AppContext = Depends(get_read_ctx),
):
    """List records in every collection, paginated: of one schema, or with
    no 'schema' of every kind at once (with 'within', everything beneath that
    record). A list of every kind can be searched, filtered by '@open_notes'
    and sorted by '@kind', '@collection', '@updated_at' or '@created_at'; a
    filter or sort on a field needs a 'schema' and is refused without one."""
    query.collection = None
    return _page(ctx, query, columns, child_counts, limit, offset, cursor, estimate)


def _count(ctx: AppContext, query: RecordQuery, estimate: bool) -> RecordsCountResponse:
    try:
        if estimate:
            count, estimated = ctx.record_svc.estimate_records(query)
        else:
            count, estimated = ctx.record_svc.count_records(query), False
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    return RecordsCountResponse(count=count, estimated=estimated)


@router.get("/records/count", response_model=RecordsCountResponse)
def count_all_records(
    query: RecordQuery = Depends(record_query),
    estimate: bool = _ESTIMATE,
    ctx: AppContext = Depends(get_read_ctx),
):
    """How many records match, in every collection. `estimate=true` answers
    from the planner on PostgreSQL (no scan: the same at a billion records as
    at a thousand); `estimated` says whether the count is exact."""
    query.collection = None
    query.sort = None
    return _count(ctx, query, estimate)


@router.get(
    "/collections/{dataset_name}/records/count", response_model=RecordsCountResponse
)
def count_collection_records(
    dataset_name: str,
    query: RecordQuery = Depends(record_query),
    estimate: bool = _ESTIMATE,
    ctx: AppContext = Depends(get_read_ctx),
):
    """How many records of a collection match (see `/records/count`)."""
    query.collection = dataset_name
    query.sort = None
    return _count(ctx, query, estimate)


@router.get("/records/counts")
def record_counts_everywhere(
    query: RecordQuery = Depends(record_query),
    ctx: AppContext = Depends(get_read_ctx),
):
    """Record counts grouped by schema name across every collection: a
    collection's `record-counts`, for the explorer browsing all of them."""
    query.collection = None
    query.schema = None
    query.sort = None
    try:
        return ctx.record_svc.schema_counts(query)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.get("/schemas/{schema_name}/records", response_model=PaginatedRecordResponse)
def list_schema_records(
    schema_name: str,
    query: RecordQuery = Depends(record_query),
    columns: list[str] = _COLUMNS,
    child_counts: bool = _CHILD_COUNTS,
    limit: int = Query(default=50, le=1000),
    offset: int = Query(default=0, ge=0),
    cursor: Optional[str] = _CURSOR,
    estimate: bool = _ESTIMATE,
    ctx: AppContext = Depends(get_read_ctx),
):
    """List a schema's records across every collection -- the same query as
    a collection's list, just not scoped to one collection (what a saved view
    browses)."""
    query.schema = schema_name
    return _page(ctx, query, columns, child_counts, limit, offset, cursor, estimate)


@router.post(
    "/collections/{dataset_name}/records",
    response_model=RecordResponse,
    status_code=201,
)
def create_record(
    dataset_name: str,
    body: CreateRecordRequest,
    background_tasks: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
):
    try:
        dto = ctx.record_svc.add(
            dataset_name,
            body.schema_name,
            body.data,
            parent_record_id=body.parent_record_id,
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    ctx.commit()
    background_tasks.add_task(run_pending_jobs, context_factory(ctx.project))
    return RecordResponse.from_dto(dto)


@router.get("/records/deleted", response_model=list[RecordResponse])
def list_deleted_records(
    dataset: Optional[str] = Query(
        default=None, description="Limit to records from this collection"
    ),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    ctx: AppContext = Depends(get_ctx),
):
    """Records currently in Recently Deleted, most recently deleted first.
    Paginated: `limit` defaults to 200 and is capped at 1000."""
    try:
        items = ctx.record_svc.list_deleted(
            collection_name=dataset or None, offset=offset, limit=limit
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    return [RecordResponse.from_dto(r) for r in items]


@router.post("/records/labels", response_model=list[RecordLabelResponse])
def record_labels(body: RecordLabelsRequest, ctx: AppContext = Depends(get_ctx)):
    """Names for a batch of record ids, as they are now.

    Anywhere that kept only a record's id (a workflow run's records, a pinned
    record, a link) asks here for its name instead of keeping a copy that would
    go stale when the record or its schema's name template changes. One call
    resolves any number of ids (up to 200); ids that aren't records, or whose
    record no longer exists, are omitted. Read-only: it is a POST only so the
    ids travel in the body rather than a long address.
    """
    return [
        RecordLabelResponse(
            id=str(r.id),
            schema_name=r.schema_name,
            natural_name=r.natural_name,
            deleted=r.deleted_at is not None,
            deleted_at=r.deleted_at,
        )
        for r in ctx.record_svc.labels(body.ids)
    ]


def _ref(r) -> RecordRef:
    return RecordRef(
        id=str(r.id), schema_name=r.schema_name, natural_name=r.natural_name
    )


@router.get("/records/orphans", response_model=OrphansResponse)
def list_orphans(
    limit: int = Query(default=200, ge=1, le=1000),
    ctx: AppContext = Depends(get_ctx),
):
    """Live records that sit under a deleted record, so nothing above them lists
    them: each with what it sits under. Restore that with
    POST /records/{id}/restore-above, or delete the record."""
    found, total = ctx.record_svc.orphans(limit)
    return OrphansResponse(
        total=total,
        items=[
            OrphanResponse(
                record=_ref(o.record),
                collection=o.record.dataset_name,
                above=[_ref(a) for a in o.above],
            )
            for o in found
        ],
    )


@router.get("/records/{record_id}", response_model=RecordResponse)
def get_record(record_id: str, ctx: AppContext = Depends(get_read_ctx)):
    try:
        record = ctx.record_svc.get(record_id)
        ancestors = ctx.record_svc.ancestors(record)
        above = ctx.record_svc.deleted_above(str(record.id))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    response = RecordResponse.from_dto(record)
    response.ancestors = [_ref(a) for a in ancestors]
    response.deleted_above = [_ref(a) for a in above]
    return response


@router.get("/records/{record_id}/sync", response_model=RecordSyncResponse)
def get_record_sync(record_id: str, ctx: AppContext = Depends(get_read_ctx)):
    """Where this record stands with the authority this project follows."""
    try:
        record = ctx.record_svc.get(record_id)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    return RecordSyncResponse(**asdict(ctx.sync_svc.record_sync(record.id)))


@router.post("/records/{record_id}/restore-above", response_model=list[RecordResponse])
def restore_above(
    record_id: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Bring back what a live record sits under that is deleted: each deleted
    record directly above it, by itself, so their other children stay deleted.
    Refused (422) while the collection or schema of the topmost is deleted, or
    when one would clash with a live record's unique key."""
    try:
        above = [a.id for a in ctx.record_svc.deleted_above(record_id)]
        _in_chunks(
            ctx,
            ctx.record_svc.restore_above_chunks(record_id, progress=progress),
            None,
            0,
        )
        ctx.commit()
        restored = [ctx.record_svc.get(str(i)) for i in above]
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return [RecordResponse.from_dto(r) for r in restored]


@router.get(
    "/records/{record_id}/referrers", response_model=list[ReferrerGroupResponse]
)
def get_record_referrers(record_id: str, ctx: AppContext = Depends(get_ctx)):
    """What points at this record: live records referencing it through a
    `reference` or `reference_list` field, counted per (collection, schema,
    field) -- the reverse of the record's own reference values."""
    try:
        groups = ctx.record_svc.referrer_counts(record_id)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    return [ReferrerGroupResponse.from_dto(g) for g in groups]


@router.get("/records/{record_id}/files.zip")
def export_record_files_zip(
    record_id: str,
    field: Optional[str] = Query(
        default=None,
        description="Limit the export to a single file/file_list field; omit for every file on the record",
    ),
    ctx: AppContext = Depends(get_ctx),
):
    """Bundle a record's files into a zip, one entry per file, named with the
    same `resolved_filename` used for single-file download. Entries that
    would collide (e.g. two files resolving to the same template output) get
    a numeric suffix rather than overwriting each other in the archive."""
    try:
        entries = ctx.record_svc.files_for_zip(record_id, field_name=field or None)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))

    zip_name = f"{record_id}-{field}.zip" if field else f"{record_id}-files.zip"
    with temp_paths() as tmp:
        zip_path = new_temp_path(".zip")
        tmp.append(zip_path)
        try:
            write_zip(zip_path, ctx.file_svc, entries)
        except FileNotFoundError as e:
            raise HTTPException(
                404, detail=f"Object not found locally or on remote: {e}"
            )
        tmp.remove(zip_path)
        return serve(zip_path, "application/zip", zip_name)


@router.patch("/records/{record_id}", response_model=RecordResponse)
def update_record(
    record_id: str,
    body: UpdateRecordRequest,
    background_tasks: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
):
    try:
        if body.base is not None and not body.merge:
            raise ValidationError("A base is only taken with merge")
        if body.merge:
            dto = ctx.record_svc.patch(record_id, body.data, base=body.base)
        else:
            dto = ctx.record_svc.update(record_id, body.data)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    ctx.commit()
    background_tasks.add_task(run_pending_jobs, context_factory(ctx.project))
    return RecordResponse.from_dto(dto)


@router.delete("/records/{record_id}", status_code=204)
def delete_record(
    record_id: str,
    force: bool = Query(default=False),
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Delete a record with everything beneath it. The record and its subtree
    are one action, so the whole of it goes in one commit: tag the request
    with `X-Civex-Progress` to follow it (records of records), but it cannot
    be stopped part way."""
    try:
        _in_chunks(
            ctx,
            ctx.record_svc.delete_chunks(record_id, force=force, progress=progress),
            None,
            (0, 0),
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    ctx.commit()


@router.get("/records/{record_id}/restore-plan", response_model=RestorePlanResponse)
def restore_record_plan(record_id: str, ctx: AppContext = Depends(get_ctx)):
    """What restoring a deleted record would do, without doing it: how many
    records come back with it (those deleted together with it), the collection
    it will be in, and `blocked_by` when its collection, schema or a parent
    record is still deleted and must be restored first."""
    try:
        return RestorePlanResponse.from_dto(ctx.record_svc.restore_plan(record_id))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.post("/records/{record_id}/restore", response_model=RecordResponse)
def restore_record(
    record_id: str,
    only_this: bool = Query(
        default=False,
        description="Restore just this record, not what was deleted alongside "
        "it (its children).",
    ),
    with_parents: bool = Query(
        default=False,
        description="When only deleted records above this one hold it back, "
        "restore them too, each by itself, so its deleted siblings stay "
        "deleted.",
    ),
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Restore a deleted record with what was deleted alongside it. Refused while
    its collection or schema is deleted, or a record above it is (unless
    `with_parents`)."""
    try:
        _in_chunks(
            ctx,
            ctx.record_svc.restore_chunks(
                record_id,
                only_this=only_this,
                with_parents=with_parents,
                progress=progress,
            ),
            None,
            0,
        )
        ctx.commit()
        dto = ctx.record_svc.get(record_id)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return RecordResponse.from_dto(dto)


@router.post("/records/restore-selected", response_model=RestoreSelectedResponse)
def restore_selected_records(
    body: RestoreSelectedRequest,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Restore exactly these deleted records, not what was deleted alongside
    them: for taking back three of the sixty records one delete took. The
    deleted records above a chosen one come back too (each by itself) unless
    `with_parents` is false, in which case such a record is left.

    It is written a chunk of whole trees at a time, each chunk committed on its
    own. Tag the request with `X-Civex-Progress` to follow it (records of
    records) and to stop it (`POST /file-access/progress/{id}/cancel`): a
    stopped restore keeps what has come back (`stopped` in the answer)."""
    result, stopped, problem = _in_chunks(
        ctx,
        ctx.record_svc.restore_records_chunks(
            body.ids, body.with_parents, progress=progress
        ),
        progress,
        RestoreSetResultDTO(restored=0, came_back=0, left=[]),
    )
    ctx.commit()
    return RestoreSelectedResponse(
        restored=result.restored,
        came_back=result.came_back,
        left=len(result.left),
        stopped=stopped,
        problem=problem,
    )


@router.get("/records/{record_id}/purge-plan")
def purge_plan(record_id: str, ctx: AppContext = Depends(get_ctx)):
    """What permanently deleting this record removes: how many records (it and
    everything beneath it), and, of the files they cite, how many each release
    keeps (`kept_by_releases`, by release name): those stay on the drives
    until the release is yanked."""
    try:
        ids = ctx.record_svc.subtree_ids(record_id)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    return {"records": len(ids), "kept_by_releases": ctx.release_svc.kept_for(ids)}


@router.delete("/records/{record_id}/purge", status_code=204)
def purge_record(
    record_id: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Permanently remove a deleted record and everything beneath it, deepest
    first and a chunk at a time (each committed on its own), so a stop leaves
    the rest in Recently Deleted whole. Tag the request with `X-Civex-Progress`
    to follow it and to stop it; a stopped purge answers 200 with
    `{"stopped": true, "purged": n}` instead of 204."""
    try:
        done, stopped, problem = _in_chunks(
            ctx,
            ctx.record_svc.purge_chunks(record_id, progress=progress),
            progress,
            0,
        )
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    if stopped or problem:
        return JSONResponse({"stopped": True, "purged": done, "problem": problem})


@router.post("/records/bulk-delete")
def bulk_delete_records(
    ids: list[str] = Body(..., embed=True),
    force: bool = Body(default=False, embed=True),
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Delete these records, each with everything beneath it. Written a chunk
    of whole trees at a time, each committed on its own, so other saves go in
    between two. Tag the request with `X-Civex-Progress` to follow it (records
    of records) and to stop it (`POST /file-access/progress/{id}/cancel`): a
    stopped delete keeps what it deleted (`stopped` in the answer; `deleted`
    counts the chosen records gone, `records` all of them with what sat under
    them)."""
    (deleted, records), stopped, problem = _in_chunks(
        ctx,
        ctx.record_svc.delete_many_chunks(ids, force=force, progress=progress),
        progress,
        (0, 0),
    )
    ctx.commit()
    return {
        "deleted": deleted,
        "records": records,
        "stopped": stopped,
        "problem": problem,
    }


@router.post("/records/delete-preview", response_model=RecordDeletePreviewResponse)
def preview_delete_records(
    body: RecordSelectionRequest,
    ctx: AppContext = Depends(get_read_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """What deleting these records would take (each with everything beneath
    it). Nothing is changed. Tag the request with `X-Civex-Progress` to follow it."""
    try:
        chosen, total = ctx.record_svc.delete_preview(
            progress=progress, **_selection(body, "delete")
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    return RecordDeletePreviewResponse(
        chosen=chosen,
        records=total,
        cascading=max(total - chosen, 0),
    )


def _selection(body: RecordSelectionRequest, verb: str) -> dict:
    """The `ids` or `query` a request's selection is, for the service."""
    if body.ids is not None:
        return {"ids": body.ids}
    if not body.collection:
        raise HTTPException(
            422,
            detail=f"Choose the records to {verb}: 'ids', or a query with "
            "'collection'.",
        )
    return {"query": body.to_query()}


@router.post("/records/summary", response_model=RecordSummaryResponse)
def summarise_records(
    body: RecordSummaryRequest,
    format: Optional[str] = Query(
        default=None,
        description="Answer with the summary as a table file instead: csv, tsv, "
        "xlsx, json or jsonl. A last row holds the totals.",
    ),
    ctx: AppContext = Depends(get_read_ctx),
):
    """Summarise the records a query lists (the same selectors as listing
    them): group them by field values, of their own kind or of a kind above
    it, and work out measures over each group and over them all. Dates group
    by year, month, week or day (a date known only to the year keeps a group
    of its own), numbers by value or in ranges, a list field by each item.
    Each group carries the filter condition that lists exactly its records.
    Worked out in the database in one statement, however many records."""
    try:
        request = SummaryRequest(
            group_by=[parse_group_by(g) for g in body.group_by],
            measures=[parse_measure(m) for m in body.measures],
            limit=body.limit,
        )
        result = ctx.record_svc.summarise(body.to_query(), request)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    if format is None:
        return RecordSummaryResponse.from_dto(result)
    try:
        check_format(format)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    columns, rows = table_of(result)
    with temp_paths() as tmp:
        path = new_temp_path(extension(format))
        tmp.append(path)
        write_table(path, format, columns, [rows], sheet="Summary")
        tmp.remove(path)
        return serve(
            path, media_type(format), f"{result.schema}-summary{extension(format)}"
        )


@router.post("/records/quality", response_model=QualityReportResponse)
def check_records(body: RecordQueryRequest, ctx: AppContext = Depends(get_ctx)):
    """Check the records a query lists (the same selectors as listing them)
    for what needs a look, per kind and field: values their field's rules now
    refuse (a rule tightened after they were entered), required fields left
    empty, records sharing a unique key, links to records that are gone, and
    files that are nowhere. Each line counts exactly and names a few records;
    every field's empty count is given too. Nothing is changed."""
    try:
        report = ctx.quality_svc.check(body.to_query())
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    return QualityReportResponse.from_dto(report)


@router.post("/records/quality/records", response_model=QualityRecordsResponse)
def records_with_issue(body: QualityRecordsRequest, ctx: AppContext = Depends(get_ctx)):
    """The records a query lists that have one issue (on one field, of one
    kind, when given), a page at a time, each with what is wrong: what a line
    of the check opens, to look at the records or tick them and edit them."""
    try:
        found, total = ctx.quality_svc.records_with(
            body.to_query(),
            body.issue,
            field=body.field,
            schema=body.kind,
            limit=body.limit,
            offset=body.offset,
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    return QualityRecordsResponse(
        items=[
            QualityFindingResponse(
                record_id=f.record_id,
                record_name=f.record_name,
                schema_name=f.schema,
                field=f.field,
                message=f.message,
            )
            for f in found
        ],
        total=total,
        offset=body.offset,
        limit=body.limit,
    )


@router.post("/records/points", response_model=RecordPointsResponse)
def record_points(body: RecordPointsRequest, ctx: AppContext = Depends(get_read_ctx)):
    """Where the records a query lists are, for a map (the same selectors as
    listing them): each record with a value in the location field `field`,
    with its id, its name and the geometry. The field may be of a kind above
    the one listed (`field_schema`): each record is then placed where the
    record above it is. Oldest first, at most `limit`; `total` counts them
    all. A fixed number of statements, however many records."""
    try:
        result = ctx.record_svc.points(
            body.to_query(), body.field, body.field_schema, body.limit
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return RecordPointsResponse.from_dto(result)


@router.post("/records/move/plan", response_model=RecordMovePlanResponse)
def plan_move_records(body: MoveRecordsRequest, ctx: AppContext = Depends(get_ctx)):
    """What moving these records to another collection would do, without
    doing it: how many go (each with everything beneath it) and anything in
    the way, such as references that would break or a uniqueness key already
    taken there. The same rule as the move itself."""
    try:
        plan = ctx.record_svc.plan_move(
            body.to, body.parent, **_selection(body, "move")
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    return RecordMovePlanResponse.from_dto(plan)


@router.post("/records/move", response_model=MoveRecordsResponse)
def move_records(
    body: MoveRecordsRequest,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Move records to another collection, or inside another record, with
    everything beneath them. A record keeps its id, values and history; the
    move is logged as an edit of each record (one event), so it is undoable
    from Activity. Files are not copied: they are stored by content. Refused
    whole (422, saying why) when anything is in the way; `POST
    /records/move/plan` says so beforehand.

    Moved a chunk of whole trees at a time, each committed on its own. Tag the
    request with `X-Civex-Progress` to follow it and to stop it: a stopped move
    keeps the trees already moved (`stopped` in the answer)."""
    try:
        result, stopped, problem = _in_chunks(
            ctx,
            ctx.record_svc.move_chunks(
                body.to, body.parent, progress=progress, **_selection(body, "move")
            ),
            progress,
            RecordMoveResultDTO(roots=0, records=0, collection=""),
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    ctx.commit()
    return MoveRecordsResponse(
        roots=result.roots,
        records=result.records,
        collection=result.collection,
        stopped=stopped,
        problem=problem,
    )


@router.post("/records/bulk-edit/plan", response_model=BulkEditPlanResponse)
def plan_bulk_edit(
    body: BulkEditRequest,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """What setting (or clearing) these fields on the chosen records would do,
    without doing it: how many would change, how many already hold the values,
    which can't take them and why (a value its field won't take, a uniqueness
    key taken, a field the record hasn't got of its own), and how many
    workflow runs it would start. The same rule as the edit itself."""
    try:
        plan = ctx.record_svc.plan_bulk_edit(
            body.changes, progress=progress, **_selection(body, "edit")
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    return BulkEditPlanResponse.from_dto(plan)


@router.post("/records/bulk-edit", response_model=BulkEditResponse)
def bulk_edit_records(
    body: BulkEditRequest,
    background_tasks: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Set (or, with null, clear) these fields on every chosen record. Each
    record is saved as an edit of just those fields, held to the same rules
    as any edit and logged in its history; the lot is one event in Activity.
    A record that can't take the change is left as it is and named in the
    answer, and the others go ahead (`POST /records/bulk-edit/plan` says so
    beforehand).

    It is saved a chunk of records at a time, each chunk whole and on its own,
    so other saves go in between two and a long edit never holds the database.
    Tag the request with `X-Civex-Progress` to follow it (how many records of
    how many, after each chunk) and to stop it
    (`POST /file-access/progress/{id}/cancel`): a stopped edit keeps the
    records it changed (`stopped` in the answer) and is finished by sending it
    again."""
    result = RecordBulkEditResultDTO(0, 0, 0, [], 0)
    stopped = False
    try:
        with ctx.chunked_writes() as turn:
            chunks = ctx.record_svc.bulk_edit_chunks(
                body.changes, progress=progress, **_selection(body, "edit")
            )
            for result in chunks:
                turn()
                if progress is not None and progress.cancelled:
                    stopped = True
                    chunks.close()
                    break
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    ctx.commit()
    if result.runs:
        background_tasks.add_task(run_pending_jobs, context_factory(ctx.project))
    return BulkEditResponse.from_dto(result, stopped)


@router.delete("/collections/{dataset_name}/records")
def delete_all_records(
    dataset_name: str,
    query: RecordQuery = Depends(record_query),
    force: bool = Query(default=False),
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    """Delete every record the query matches -- with no filters, all of the
    collection's records (of 'schema', if given). The same filters as the
    list endpoint, so "delete all N matching" deletes exactly what a list
    with those filters shows. Chunked, followed and stopped as
    `POST /records/bulk-delete`."""
    query.collection = dataset_name
    try:
        (deleted, records), stopped, problem = _in_chunks(
            ctx,
            ctx.record_svc.delete_matching_chunks(
                query, force=force, progress=progress
            ),
            progress,
            (0, 0),
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))
    ctx.commit()
    return {
        "deleted": deleted,
        "records": records,
        "stopped": stopped,
        "problem": problem,
    }


@router.get("/collections/{collection_name}/export.csv")
def export_records_csv(
    collection_name: str,
    query: RecordQuery = Depends(record_query),
    ctx: AppContext = Depends(get_read_ctx),
):
    """Export records in a collection as a CSV file, honoring the same
    filters as the record list endpoint. One table for everything listed; to
    choose the columns and format, or to take the files too, use
    POST /file-access/zip with a `table`."""
    query.collection = collection_name

    def pages():
        return ctx.record_svc.stream_records(query)

    try:
        # First pass: only the set of column names is kept (in encounter
        # order), never the records themselves.
        field_names: list[str] = []
        seen: set[str] = set()
        points: set[str] = set()  # locations: each gets `_lat`/`_lon` columns
        for page in pages():
            for r in page:
                for k, v in r.data.items():
                    if k not in seen:
                        seen.add(k)
                        field_names.append(k)
                    if is_geometry(v):
                        points.add(k)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, detail=str(e))

    columns = ["id", "schema", "created_at", "updated_at"] + field_names

    # Second pass: rows go page by page into a temp file that is then served
    # from disk, so the export's size is bounded by disk, not memory.
    def rows():
        for page in pages():
            yield [
                {
                    "id": str(r.id),
                    "schema": r.schema_name,
                    "created_at": r.created_at.isoformat(),
                    "updated_at": r.updated_at.isoformat(),
                    **r.data,
                }
                for r in page
            ]

    with temp_paths() as tmp:
        path = new_temp_path(".csv")
        tmp.append(path)
        write_table(path, "csv", columns, rows(), points=points)
        tmp.remove(path)
        return serve(path, "text/csv", f"{collection_name}.csv")
