from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException, Query

from civex.context import AppContext
from civex.domain.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from civex.domain.query import RecordQuery
from civex.server.routers.file_access import report_progress
from civex.services.progress import Progress
from civex.server.deps import get_ctx, get_read_ctx
from civex.server.query_params import record_query
from civex.server.routers.audit import AuditView, audit_page
from civex.server.models import (
    CreateDatasetRequest,
    DatasetResponse,
    PaginatedAuditLogResponse,
    RestorePlanResponse,
    UpdateDatasetRequest,
)

router = APIRouter(prefix="/collections", tags=["collections"])


@router.get("", response_model=list[DatasetResponse])
def list_datasets(ctx: AppContext = Depends(get_read_ctx)):
    return [DatasetResponse.from_dto(d) for d in ctx.collection_svc.list_all()]


@router.get("/deleted", response_model=list[DatasetResponse])
def list_deleted_datasets(ctx: AppContext = Depends(get_ctx)):
    """Collections currently in Recently Deleted, most recently deleted first."""
    return [DatasetResponse.from_dto(d) for d in ctx.collection_svc.list_deleted()]


@router.post("", response_model=DatasetResponse, status_code=201)
def create_dataset(body: CreateDatasetRequest, ctx: AppContext = Depends(get_ctx)):
    try:
        dto = ctx.collection_svc.create(
            body.name,
            description=body.description,
            timezone=body.timezone,
            scope=body.scope,
        )
    except AlreadyExistsError as e:
        raise HTTPException(409, detail=str(e))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return DatasetResponse.from_dto(dto)


@router.get("/{name_or_id}", response_model=DatasetResponse)
def get_dataset(name_or_id: str, ctx: AppContext = Depends(get_read_ctx)):
    try:
        return DatasetResponse.from_dto(ctx.collection_svc.lookup(name_or_id))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))


@router.get("/{name_or_id}/record-counts")
def record_counts(
    name_or_id: str,
    query: RecordQuery = Depends(record_query),
    ctx: AppContext = Depends(get_read_ctx),
):
    """Record counts grouped by schema name — single SQL GROUP BY, no record
    loading. Takes the list endpoint's filters (except 'schema', which is the
    grouping), so e.g. 'within' counts what sits under one record."""
    try:
        dataset = ctx.collection_svc.lookup(name_or_id)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    query.collection = dataset.name
    query.schema = None
    query.sort = None
    try:
        return ctx.record_svc.schema_counts(query)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.get("/{name_or_id}/audit", response_model=PaginatedAuditLogResponse)
def list_dataset_audit(
    name_or_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, le=1000),
    view: AuditView = Depends(),
    ctx: AppContext = Depends(get_ctx),
):
    """Audit entries for a collection — renames, description changes,
    delete/restore/purge — most recent first."""
    scope = ctx.history_svc.scope_of("collection", name_or_id)
    return audit_page(ctx, view, offset, limit, **scope)


@router.patch("/{name_or_id}", response_model=DatasetResponse)
def update_dataset(
    name_or_id: str, body: UpdateDatasetRequest, ctx: AppContext = Depends(get_ctx)
):
    # Resolve by UUID or name
    try:
        dataset = ctx.collection_svc.lookup(name_or_id)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    try:
        updated = ctx.collection_svc.update(
            dataset.name,
            new_name=body.rename,
            description=body.description,
            timezone=body.timezone,
            scope=body.scope,
        )
        ctx.commit()
    except AlreadyExistsError as e:
        raise HTTPException(409, detail=str(e))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return DatasetResponse.from_dto(updated)


@router.delete("/{name}", status_code=204)
def delete_dataset(
    name: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    try:
        with ctx.unlimited():
            ctx.collection_svc.delete(name, progress=progress)
            ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))


@router.get("/{name}/restore-plan", response_model=RestorePlanResponse)
def restore_dataset_plan(name: str, ctx: AppContext = Depends(get_ctx)):
    """What restoring a deleted collection would bring back: it and the records
    deleted with it, not records deleted on their own earlier."""
    try:
        return RestorePlanResponse.from_dto(ctx.collection_svc.restore_plan(name))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.post("/{name}/restore", response_model=DatasetResponse)
def restore_dataset(
    name: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    try:
        with ctx.unlimited():
            dto = ctx.collection_svc.restore(name, progress=progress)
            ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return DatasetResponse.from_dto(dto)


@router.delete("/{name}/purge", status_code=204)
def purge_dataset(
    name: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    try:
        if progress:
            progress.phase("Deleting for good")
        with ctx.unlimited():
            ctx.collection_svc.purge(name)
            ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
