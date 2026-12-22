from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException

from civex.context import AppContext
from civex.domain import filename_extract
from civex.domain.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from civex.server.routers.file_access import report_progress
from civex.services.progress import Progress
from civex.server.deps import get_ctx
from civex.server.models import (
    AddFieldRequest,
    CreateSchemaRequest,
    FieldCheckRequest,
    FieldCheckResponse,
    FieldResponse,
    FieldTypesResponse,
    FromFilenamePreviewRequest,
    FromFilenamePreviewResponse,
    FromFilenameResult,
    NameIssueResponse,
    PreviewFormulaRequest,
    PreviewFormulaResponse,
    PreviewNameRequest,
    PreviewNameResponse,
    ReorderFieldsRequest,
    RestorePlanResponse,
    SchemaDeleteImpactResponse,
    SchemaResponse,
    SetChartsRequest,
    SetUniqueKeysRequest,
    UpdateFieldRequest,
    UpdateSchemaRequest,
)

router = APIRouter(prefix="/schemas", tags=["schemas"])


@router.get("", response_model=list[SchemaResponse])
def list_schemas(ctx: AppContext = Depends(get_ctx)):
    return [SchemaResponse.from_dto(s) for s in ctx.schema_svc.list_all()]


@router.get("/deleted", response_model=list[SchemaResponse])
def list_deleted_schemas(ctx: AppContext = Depends(get_ctx)):
    """Schemas currently in Recently Deleted, most recently deleted first."""
    return [SchemaResponse.from_dto(s) for s in ctx.schema_svc.list_deleted()]


@router.get("/lint", response_model=list[NameIssueResponse])
def lint_schema_names(ctx: AppContext = Depends(get_ctx)):
    """Schema and field names that predate slug validation -- the same
    report `civex schema lint` prints, exposed for the analytics
    naming-health widget. Nothing is broken; these names still resolve."""
    return [NameIssueResponse.from_dto(i) for i in ctx.schema_svc.lint_names()]


@router.get("/field-types", response_model=FieldTypesResponse)
def field_types():
    """Every field type, the rules each can carry and how to present them,
    plus the field-kind picker. The web UI builds its field editor and its
    record-form guidance from this, so a new type or rule appears there
    without a frontend change."""
    return FieldTypesResponse.build()


@router.post("/from-filename/preview", response_model=FromFilenamePreviewResponse)
def preview_from_filename(body: FromFilenamePreviewRequest):
    """Try a `from_filename` rule's patterns on a file name without saving
    anything: what is wrong with each pattern, and what the name gives. The
    field editor and the new-record form show this as the person types. With
    `filenames`, each is tried too (`results`), so a pattern built from one
    example shows what it makes of all of them."""
    problems, value, error = filename_extract.try_patterns(
        body.filename, body.patterns, body.kind
    )
    results = []
    if not any(problems):
        for name in body.filenames:
            try:
                got = filename_extract.extract(name, body.patterns, body.kind)
                results.append(FromFilenameResult(filename=name, value=got))
            except ValueError as e:
                results.append(FromFilenameResult(filename=name, error=str(e)))
    return FromFilenamePreviewResponse(
        problems=problems, value=value, error=error, results=results
    )


@router.post("/{name}/preview-name", response_model=PreviewNameResponse)
def preview_name(
    name: str, body: PreviewNameRequest, ctx: AppContext = Depends(get_ctx)
):
    """Render a name template against sample values without saving it. An
    invalid template is answered with `error` set, not an HTTP error, so an
    editor can show the problem as the person types."""
    try:
        rendered = ctx.schema_svc.preview_name(
            name, body.template, body.values, body.kind
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        return PreviewNameResponse(name=None, error=str(e))
    return PreviewNameResponse(name=rendered)


@router.post("/{name}/fields/preview-formula", response_model=PreviewFormulaResponse)
def preview_formula(
    name: str, body: PreviewFormulaRequest, ctx: AppContext = Depends(get_ctx)
):
    """What a formula field would give, saving nothing: checked as saving it
    would be, then worked out for a record of the schema (`record_id`, or the
    most recently changed one) or over `values`. A formula that can't be saved
    is answered with `problem`, and one that can't be worked out for that
    record with `error`, not an HTTP error, so the field editor can show
    either as the person types."""
    try:
        dto = ctx.record_svc.preview_formula(
            name,
            body.expression,
            result=body.result,
            decimals=body.decimals,
            field=body.field,
            record_id=body.record_id,
            values=body.values,
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return PreviewFormulaResponse(
        value=dto.value,
        error=dto.error,
        problem=dto.problem,
        result=dto.result,
        record_id=str(dto.record_id) if dto.record_id else None,
        record_name=dto.record_name,
    )


@router.post("", response_model=SchemaResponse, status_code=201)
def create_schema(body: CreateSchemaRequest, ctx: AppContext = Depends(get_ctx)):
    fields = [f.model_dump() for f in body.fields] if body.fields else None
    try:
        dto = ctx.schema_svc.create_with_fields(
            body.name,
            description=body.description,
            parent=body.parent,
            fields=fields,
            label=body.label,
            term=body.term,
        )
    except AlreadyExistsError as e:
        raise HTTPException(409, detail=str(e))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    except ValueError as e:
        raise HTTPException(422, detail=str(e))
    return SchemaResponse.from_dto(dto)


@router.get("/{name_or_id}", response_model=SchemaResponse)
def get_schema(name_or_id: str, ctx: AppContext = Depends(get_ctx)):
    try:
        return SchemaResponse.from_dto(ctx.schema_svc.lookup(name_or_id))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))


@router.patch("/{name}", response_model=SchemaResponse)
def update_schema(
    name: str, body: UpdateSchemaRequest, ctx: AppContext = Depends(get_ctx)
):
    display_template = (
        body.display_template if "display_template" in body.model_fields_set else ...
    )
    label = body.label if "label" in body.model_fields_set else ...
    term = body.term if "term" in body.model_fields_set else ...
    try:
        dto = ctx.schema_svc.update(
            name,
            new_name=body.rename,
            description=body.description,
            display_template=display_template,
            label=label,
            term=term,
        )
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except AlreadyExistsError as e:
        raise HTTPException(409, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return SchemaResponse.from_dto(dto)


@router.get("/{name}/delete-impact", response_model=SchemaDeleteImpactResponse)
def get_schema_delete_impact(name: str, ctx: AppContext = Depends(get_ctx)):
    """What deleting this schema would take with it, so the caller can warn
    before the delete happens rather than after it fails or silently loses data."""
    try:
        impact = ctx.schema_svc.get_delete_impact(name)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    return SchemaDeleteImpactResponse.from_dto(impact)


@router.delete("/{name}", status_code=204)
def delete_schema(
    name: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    try:
        with ctx.unlimited():
            ctx.schema_svc.delete(name, progress=progress)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    ctx.commit()


@router.get("/{name}/restore-plan", response_model=RestorePlanResponse)
def restore_schema_plan(name: str, ctx: AppContext = Depends(get_ctx)):
    """What restoring a deleted schema would bring back: it and the records
    deleted with it, not records deleted on their own earlier."""
    try:
        return RestorePlanResponse.from_dto(ctx.schema_svc.restore_plan(name))
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.post("/{name}/restore", response_model=SchemaResponse)
def restore_schema(
    name: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    try:
        with ctx.unlimited():
            dto = ctx.schema_svc.restore(name, progress=progress)
            ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return SchemaResponse.from_dto(dto)


@router.delete("/{name}/purge", status_code=204)
def purge_schema(
    name: str,
    ctx: AppContext = Depends(get_ctx),
    progress: Progress | None = Depends(report_progress),
):
    try:
        if progress:
            progress.phase("Deleting for good")
        with ctx.unlimited():
            ctx.schema_svc.purge(name)
            ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.post("/{name}/fields", response_model=FieldResponse, status_code=201)
def add_field(name: str, body: AddFieldRequest, ctx: AppContext = Depends(get_ctx)):
    try:
        field = ctx.schema_svc.add_field(
            name,
            body.name,
            body.type,
            required=body.required,
            restrictions=body.restrictions,
            default_value=body.default,
            label=body.label,
            description=body.description,
            term=body.term,
        )
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except (AlreadyExistsError, ValidationError, ValueError) as e:
        raise HTTPException(422, detail=str(e))
    return FieldResponse.from_dto(field)


@router.delete("/{name}/fields/{field_name}", status_code=204)
def delete_field(name: str, field_name: str, ctx: AppContext = Depends(get_ctx)):
    try:
        ctx.schema_svc.delete_field(name, field_name)
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))


@router.get(
    "/{name}/fields/{field_id}/restore-plan", response_model=RestorePlanResponse
)
def restore_field_plan(
    name: str, field_id: uuid.UUID, ctx: AppContext = Depends(get_ctx)
):
    """What restoring a deleted field would do: it returns to the schema with
    the values records still hold for it. Blocked while the schema is deleted,
    or when a live field has since taken its name."""
    try:
        return RestorePlanResponse.from_dto(
            ctx.schema_svc.restore_field_plan(name, field_id)
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.post("/{name}/fields/{field_id}/restore", response_model=FieldResponse)
def restore_field(name: str, field_id: uuid.UUID, ctx: AppContext = Depends(get_ctx)):
    """Bring a deleted field back, with every value records still hold for it."""
    try:
        dto = ctx.schema_svc.restore_field(name, field_id)
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return FieldResponse.from_dto(dto)


@router.post("/{name}/fields/{field_name}/check", response_model=FieldCheckResponse)
def check_field(
    name: str,
    field_name: str,
    body: FieldCheckRequest,
    ctx: AppContext = Depends(get_ctx),
):
    """What the values already stored for a field make of its rules as they
    would be (or as they are, given nothing): how many records' values those
    rules refuse, how many leave it empty if it were required, and a few of
    them named. Changing a rule never re-checks stored values, so the field
    editor asks this before saving. Every collection; nothing is changed."""
    try:
        check = ctx.quality_svc.check_field(
            name,
            field_name,
            restrictions=body.restrictions,
            required=body.required,
            deleting=body.deleting,
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return FieldCheckResponse.from_dto(check)


@router.patch("/{name}/fields/{field_name}", response_model=FieldResponse)
def update_field(
    name: str,
    field_name: str,
    body: UpdateFieldRequest,
    ctx: AppContext = Depends(get_ctx),
):
    if (
        body.rename is None
        and body.required is None
        and body.restrictions is None
        and "default" not in body.model_fields_set
        and not {"label", "description", "term"} & body.model_fields_set
    ):
        raise HTTPException(
            422,
            detail=(
                "Provide at least one of: rename, label, description, term, "
                "required, restrictions, default"
            ),
        )
    # Pass default_value/label/description/term only if explicitly included in
    # the request: an absent key means "leave unchanged", null means "clear".
    optional_kwargs: dict = {}
    if "default" in body.model_fields_set:
        optional_kwargs["default_value"] = body.default
    for key in ("label", "description", "term"):
        if key in body.model_fields_set:
            optional_kwargs[key] = getattr(body, key)
    try:
        field = ctx.schema_svc.update_field(
            name,
            field_name,
            new_name=body.rename,
            required=body.required,
            restrictions=body.restrictions,
            **optional_kwargs,
        )
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except AlreadyExistsError as e:
        raise HTTPException(409, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return FieldResponse.from_dto(field)


@router.put("/{name}/unique-keys", response_model=SchemaResponse)
def set_unique_keys(
    name: str, body: SetUniqueKeysRequest, ctx: AppContext = Depends(get_ctx)
):
    """Replace a schema's uniqueness policies.

    Each key is a set of the schema's own fields that no two records may
    share the values of, within the same parent record (top-level records:
    the same collection). Refused with 422 when existing records already
    break a key being added. Records with a blank in a key's fields are not
    constrained by it.
    """
    try:
        dto = ctx.schema_svc.set_unique_keys(name, body.keys)
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    # A key's fields are indexed (each save looks the key up): in the background.
    from civex.services.index_jobs import index_jobs

    index_jobs.request()
    return SchemaResponse.from_dto(dto)


@router.put("/{name}/charts", response_model=SchemaResponse)
def set_charts(name: str, body: SetChartsRequest, ctx: AppContext = Depends(get_ctx)):
    """Replace the charts a list of this kind opens with, in order. Each is
    bars (groupings and measures over the kind's fields or those of a kind
    above) or a map of a location field. An empty list leaves it with none.
    Needs the right to write records somewhere, like a saved filter; the change is
    in the schema's history and syncs with it."""
    try:
        dto = ctx.schema_svc.set_charts(name, [c.to_dict() for c in body.charts])
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return SchemaResponse.from_dto(dto)


@router.put("/{name}/fields/reorder", response_model=SchemaResponse)
def reorder_fields(
    name: str, body: ReorderFieldsRequest, ctx: AppContext = Depends(get_ctx)
):
    try:
        ctx.schema_svc.reorder_fields(name, [uuid.UUID(i) for i in body.order])
        ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    schema = ctx.schema_svc.get(name)
    return SchemaResponse.from_dto(schema)
