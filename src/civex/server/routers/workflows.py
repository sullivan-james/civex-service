from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Iterator
from typing import Any


from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
)
from starlette.datastructures import UploadFile

from civex.context import AppContext, context_factory
from civex.domain import features
from civex.domain.exceptions import (
    AllVolumesFull,
    FeatureUnavailableError,
    NotFoundError,
    StaleVersionError,
    ValidationError,
    VolumeUnavailableError,
    WorkflowValidationError,
)
from civex.server.errors import volume_unavailable
from civex.server.background import run_pending_jobs
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from civex.domain.features import HOSTED_RUNS, LOCAL_WORKFLOWS
from civex.domain.library import WORKFLOW
from civex.server.deps import (
    current_project,
    edits_workflows,
    get_ctx,
    get_read_ctx,
    reads_whole_project,
    requires_any,
)
from civex.server.models import (
    WorkflowRule,
    WorkflowRuleChoice,
    WorkflowRulesRequest,
    WorkflowRulesResponse,
    SourcesRequest,
    FileRefResponse,
    FilePreviewRequest,
    FilePreviewRow,
    RunManyRequest,
    HostedRunResponse,
    HostedTrialResponse,
    LiveStepResponse,
    TrialLiveResponse,
    WorkflowSecretResponse,
    WorkflowSecretsResponse,
    WorkflowSecretValue,
    RunManyResponse,
    SkippedJob,
    WorkflowChangeRow,
    WorkflowDetailResponse,
    WorkflowHistoryResponse,
    WorkflowInputResponse,
    WorkflowUseRequest,
    WorkflowVersionFile,
    WorkflowVersionResponse,
    WorkflowVersionRow,
    WorkflowJobResponse,
    WorkflowBinaryFile,
    WorkflowFileSaved,
    WorkflowFilesResponse,
    WorkflowScriptResponse,
    WorkflowScriptSave,
    WorkflowResponse,
    WorkflowEnabledRequest,
    WorkflowSaveRequest,
    MadeUpRecord,
    TrialOnRecord,
    TrialRecordChange,
    WorkflowTrialManyRequest,
    WorkflowTrialManyResponse,
    WorkflowTrialRequest,
    RunNotAllowedResponse,
    WorkflowTrialResponse,
    SaveStageResponse,
    WorkflowStepResponse,
    WorkflowTypesResponse,
    WorkflowTriggerResponse,
)
from civex.workflows.hosted_runs import (
    CountsRunsByVersion,
    HostedRuns,
    HostTrial,
    HostTrialRecord,
    KeepsSecrets,
    STAGES,
    RunRequest,
    SetsWorkflowRules,
    StopsWorkflows,
    TriesWorkflows,
    TrialRequest,
)
from civex.workflows.definition import (
    SECRET_NAME,
    WorkflowDef,
    given_values,
    name_in_text,
    run_inputs,
    trigger_summaries,
)
from civex.workflows import live as live_mod
from civex.workflows.selection import count_matching, matching_record_ids, regroup
from civex.workflows.trial import (
    MAX_LOG_CHARS,
    clamp_changes,
    clamp_steps,
    try_workflow,
)

router = APIRouter(prefix="/workflows", tags=["workflows"])


def _tries_here(request: Request) -> None:
    """Refuse a trial in this process where the host tries workflows on its own
    runner (`POST /workflows/trials`): the two would not run a step the same
    way, so only the host's answer is given there."""
    features = current_project(request).features
    if HOSTED_RUNS in features and LOCAL_WORKFLOWS not in features:
        raise HTTPException(
            501, detail="Workflows are tried on the host here: POST /workflows/trials."
        )


def _step_list(wf: WorkflowDef) -> list[WorkflowStepResponse]:
    return [
        WorkflowStepResponse(
            id=s.id,
            plugin=s.plugin,
            config=s.config,
            inputs=s.inputs,
            condition=s.if_,
            run=s.run.model_dump(exclude_none=True) if s.run else None,
        )
        for s in wf.steps
    ]


def _triggers(wf: WorkflowDef) -> dict[str, WorkflowTriggerResponse] | None:
    if wf.triggers is None:
        return None
    triggers = {}
    if wf.triggers.record_created:
        triggers["record_created"] = WorkflowTriggerResponse(
            schema_name=wf.triggers.record_created.schema_name,
            fields=wf.triggers.record_created.fields,
        )
    if wf.triggers.record_updated:
        triggers["record_updated"] = WorkflowTriggerResponse(
            schema_name=wf.triggers.record_updated.schema_name,
            fields=wf.triggers.record_updated.fields,
        )
    if wf.triggers.workflow_finished:
        triggers["workflow_finished"] = WorkflowTriggerResponse(
            workflow=wf.triggers.workflow_finished.workflow,
            when=wf.triggers.workflow_finished.when,
        )
    return triggers or None


def _inputs(wf: WorkflowDef) -> dict[str, WorkflowInputResponse] | None:
    return {
        k: WorkflowInputResponse(
            type=v.type, label=v.label, description=v.description, default=v.default
        )
        for k, v in run_inputs(wf).items()
    } or None


def _detail(
    stem: str,
    filename: str,
    wf: WorkflowDef,
    content: str,
    version: int | None = None,
    newest: int | None = None,
):
    return WorkflowDetailResponse(
        version=version,
        newest_version=newest if newest is not None and newest != version else None,
        name=wf.name,
        description=wf.description,
        steps=len(wf.steps),
        filename=filename,
        stem=stem,
        record_schema=wf.record_schema,
        inputs=_inputs(wf),
        enabled=wf.enabled,
        content=content,
        step_list=_step_list(wf),
        triggers=_triggers(wf),
        places=wf.places,
        batch=wf.batch,
        needs=wf.needs.model_dump(exclude_defaults=True) or None,
    )


def _secrets(ctx: AppContext) -> KeepsSecrets:
    """The host's keeper of secret values, or 501 where there is none (on a
    computer a workflow gets no secrets)."""
    hosted = ctx.project.hosted_runs
    if HOSTED_RUNS not in ctx.project.features or not isinstance(hosted, KeepsSecrets):
        raise HTTPException(
            501, detail="Secrets are kept only where a host runs workflows."
        )
    return hosted


def _secret_name(name: str) -> str:
    if not SECRET_NAME.match(name):
        raise HTTPException(
            422,
            detail="A secret's name is capital letters, digits and underscores, starting with a letter",
        )
    return name


@router.get(
    "/secrets",
    response_model=WorkflowSecretsResponse,
    dependencies=[requires_any(HOSTED_RUNS), edits_workflows()],
)
def list_secrets(ctx: AppContext = Depends(get_read_ctx)):
    """The secrets that have a value (names and when set), for the editor."""
    return WorkflowSecretsResponse(
        secrets=[
            WorkflowSecretResponse(name=s.name, updated_at=s.updated_at)
            for s in _secrets(ctx).secrets()
        ]
    )


@router.put(
    "/secrets/{name}",
    status_code=204,
    dependencies=[requires_any(HOSTED_RUNS), edits_workflows()],
)
def set_secret(
    name: str, body: WorkflowSecretValue, ctx: AppContext = Depends(get_ctx)
):
    """Set or replace a secret's value; it is never shown again."""
    _secrets(ctx).set_secret(_secret_name(name), body.value)


@router.delete(
    "/secrets/{name}",
    status_code=204,
    dependencies=[requires_any(HOSTED_RUNS), edits_workflows()],
)
def delete_secret(name: str, ctx: AppContext = Depends(get_ctx)):
    if not _secrets(ctx).delete_secret(_secret_name(name)):
        raise HTTPException(404, detail=f"No secret {name}")


@router.get(
    "", response_model=list[WorkflowResponse], dependencies=[reads_whole_project()]
)
def list_workflows(ctx: AppContext = Depends(get_ctx)):
    hosted = ctx.project.hosted_runs
    stopped = hosted.stopped() if isinstance(hosted, StopsWorkflows) else {}
    return [
        WorkflowResponse(
            name=wf.name,
            description=wf.description,
            steps=len(wf.steps),
            filename=path.name,
            stem=path.stem,
            record_schema=wf.record_schema,
            inputs=_inputs(wf),
            enabled=wf.enabled,
            runs_on=trigger_summaries(wf),
            stopped=stopped.get(wf.name),
        )
        for path, wf in ctx.workflow_svc.list_defs()
    ] + [
        # Listed, never run: open it to fix it.
        WorkflowResponse(
            name=_name_anyway(ctx, path.stem),
            description=None,
            steps=0,
            filename=path.name,
            stem=path.stem,
            enabled=False,
            cant_read=problem,
        )
        for path, problem in ctx.workflow_svc.unreadable()
    ]


@router.post("/{stem}/start-again", status_code=204, dependencies=[edits_workflows()])
def start_workflow_again(stem: str, ctx: AppContext = Depends(get_ctx)):
    """Let a workflow the host stopped starting by itself (after repeated
    failures) start again. 501 where the host never stops one."""
    hosted = ctx.project.hosted_runs
    if not isinstance(hosted, StopsWorkflows):
        raise HTTPException(501, detail="Workflows are not stopped here.")
    try:
        _, wf_def, _ = ctx.workflow_svc.get(stem)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    hosted.start_again(wf_def.name)


@router.get("/types/{schema}", response_model=WorkflowTypesResponse)
def schema_types(
    schema: str,
    language: str = "python",
    ctx: AppContext = Depends(get_ctx),
):
    """Source typing a record of `schema` (a TypedDict, or a TypeScript
    interface), for the editor's completion while writing step code."""
    from civex.workflows import authoring

    try:
        return WorkflowTypesResponse(
            language=language,
            source=authoring.schema_types(ctx, schema, language),
        )
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


@router.get(
    "/{stem}/files",
    response_model=WorkflowFilesResponse,
    dependencies=[reads_whole_project()],
)
def list_workflow_files(stem: str, ctx: AppContext = Depends(get_ctx)):
    """The files of a workflow's own folder, which each step runs beside."""
    from civex.domain.library import name_problem, workflow_folder, WORKFLOW

    problem = name_problem(WORKFLOW, stem)
    if problem:
        raise HTTPException(422, detail=problem)
    return WorkflowFilesResponse(
        folder=workflow_folder(stem),
        files=ctx.workflow_svc.list_files(stem),
        binaries=[
            WorkflowBinaryFile(**b) for b in ctx.workflow_svc.list_binaries(stem)
        ],
    )


@router.get(
    "/scripts/{path:path}",
    response_model=WorkflowScriptResponse,
    dependencies=[reads_whole_project()],
)
def get_step_script(path: str, ctx: AppContext = Depends(get_ctx)):
    """A step script (`run.script: steps/clean.py`) as the editor shows it."""
    try:
        return WorkflowScriptResponse(
            path=path,
            content=ctx.workflow_svc.read_script(path),
            version=ctx.workflow_svc.script_version_of(path),
        )
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


def _saving(ctx: AppContext):
    """Run a save, answering 409 when another save won (a stale `base_version`,
    or two saves taking the same version at once)."""
    from contextlib import contextmanager

    @contextmanager
    def guard():
        try:
            yield
        except StaleVersionError as e:
            ctx.rollback()
            raise HTTPException(409, detail=str(e))
        except IntegrityError:
            ctx.rollback()
            raise HTTPException(
                409,
                detail="Someone saved at the same moment. Reload it, then make "
                "your change again.",
            )

    return guard()


@router.put(
    "/scripts/{path:path}",
    response_model=WorkflowScriptResponse,
    dependencies=[edits_workflows()],
)
def save_step_script(
    path: str, body: WorkflowScriptSave, ctx: AppContext = Depends(get_ctx)
):
    try:
        with _saving(ctx):
            ctx.workflow_svc.write_script(path, body.content, body.base_version)
            ctx.commit()  # (a library version on a host; nothing on a machine)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return WorkflowScriptResponse(
        path=path,
        content=body.content,
        version=ctx.workflow_svc.script_version_of(path),
    )


@router.put(
    "/files/{path:path}",
    response_model=WorkflowFileSaved,
    dependencies=[edits_workflows()],
)
async def upload_workflow_file(
    path: str,
    request: Request,
    base_version: int | None = None,
    ctx: AppContext = Depends(get_ctx),
):
    """Save a file of a workflow's folder from the request body, streamed: editable text
    (a script) or, by what the file holds, a file that is not text (a JAR, a model), which
    can be downloaded, replaced or deleted but not edited. Over a limit (`[workflows]
    max_file_mb`, `max_files_mb`) it is refused with 413 and the limit in MB; a body longer
    than its `Content-Length` is refused as well."""
    from civex.services.workflow_files import TooLarge

    declared = request.headers.get("content-length")
    try:
        with _saving(ctx):
            saved = await ctx.workflow_svc.write_file(
                path,
                request.stream(),
                int(declared) if declared and declared.isdigit() else None,
                base_version,
            )
            ctx.commit()
    except TooLarge as e:
        ctx.rollback()
        raise HTTPException(413, detail=str(e))
    except ValidationError as e:
        ctx.rollback()
        raise HTTPException(422, detail=str(e))
    return WorkflowFileSaved(**saved)


@router.get(
    "/files/{path:path}",
    dependencies=[reads_whole_project()],
)
def download_workflow_file(path: str, ctx: AppContext = Depends(get_ctx)):
    """A file of a workflow's folder, streamed (never held whole)."""
    from urllib.parse import quote

    from fastapi.responses import StreamingResponse

    try:
        name, size, chunks = ctx.workflow_svc.open_file(path)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return StreamingResponse(
        chunks,
        media_type="application/octet-stream",
        headers={
            "Content-Length": str(size),
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
        },
    )


@router.delete(
    "/scripts/{path:path}",
    status_code=204,
    dependencies=[edits_workflows()],
)
def delete_step_script(path: str, ctx: AppContext = Depends(get_ctx)):
    """Remove a file of a workflow's own folder (or a step script)."""
    try:
        with _saving(ctx):
            ctx.workflow_svc.delete_script(path)
            ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))


def _sample(ctx: AppContext, body: SourcesRequest):
    """The workflow, its sample record and what the last Try kept for it."""
    from civex.workflows import trial_cache

    try:
        wf = ctx.workflow_svc.check(body.content)
    except WorkflowValidationError as e:
        raise HTTPException(422, detail=e.errors)
    scripts = _scripts(body.scripts)
    record: Any = None
    if body.record_id:
        try:
            record = ctx.record_svc.get(body.record_id)
        except (NotFoundError, ValueError):
            raise HTTPException(404, detail="No such record.")
    else:
        found = (
            ctx.record_svc.recently_changed(wf.record_schema, 1)
            if wf.record_schema
            else []
        )
        record = found[0] if found else None
    kept = {}
    info: dict[str, Any] = {}
    if record is not None:
        try:
            values = given_values(wf, body.values)
        except ValueError:
            values = {}
        fps = trial_cache.fingerprints(wf, record, scripts, values)
        kept = trial_cache.seed((wf.name, str(record.id)), wf, fps)
        info = {
            "status": trial_cache.status((wf.name, str(record.id)), wf, fps),
        }
    return wf, record, kept, info


@router.post("/sources", dependencies=[reads_whole_project(), edits_workflows()])
def step_sources(body: SourcesRequest, ctx: AppContext = Depends(get_ctx)):
    """Everything step `step` could refer to, by where it comes from, with the
    last Try's previews (`workflows.sources`): the editor's one chooser."""
    from civex.workflows.builtins import BUILTINS
    from civex.workflows.sources import sources_for

    wf, record, kept, info = _sample(ctx, body)
    schema = ctx.schema_svc.get(wf.record_schema) if wf.record_schema else None
    children = []
    if schema is not None and record is not None:
        for child in ctx.schema_svc.list_all():
            if getattr(child, "parent_id", None) != schema.id or child.deleted_at:
                continue
            found = ctx.record_svc.find(
                record.dataset_name,
                schema_name=child.name,
                parent_record_id=str(record.id),
                limit=1000,
            )
            children.append(
                {
                    "schema": child.name,
                    "name": child.name.lower() + "s",
                    "count": len(found),
                    "columns": [f.name for f in child.fields][:8],
                }
            )
    return sources_for(
        wf,
        body.step,
        record=record,
        schema=schema,
        plugins=BUILTINS,
        kept=kept,
        want=body.want,
        children=children,
        status=info.get("status"),
    )


@router.post("/input-columns", dependencies=[reads_whole_project(), edits_workflows()])
def input_columns(body: SourcesRequest, ctx: AppContext = Depends(get_ctx)):
    """The columns of the table a step gets (`input`, default `rows`) from the
    last Try, with three values of each; `columns` is null when no Try has kept
    that table (the editor then asks for a sample file)."""
    from civex.workflows.sources import sample_columns

    wf, _, kept, _ = _sample(ctx, body)
    if not 0 <= body.step < len(wf.steps):
        raise HTTPException(422, detail="There is no such step.")
    ref = wf.steps[body.step].inputs.get(body.input or "rows", "")
    src, _, name = ref.partition(".")
    got = sample_columns(kept.get(src, {}).get(name)) if ref else None
    return {
        "source": ref or None,
        "rows": got["rows"] if got else None,
        "columns": got["columns"] if got else None,
    }


@router.post(
    "/preview-files",
    response_model=list[FilePreviewRow],
    dependencies=[reads_whole_project(), edits_workflows()],
)
def preview_files(body: FilePreviewRequest, ctx: AppContext = Depends(get_ctx)):
    """Which record each example file name would be attached to by Save as
    records (files), with the save step's own matching: nothing is changed."""
    from civex.workflows.builtins._file_rows import preview_files as preview
    from civex.workflows.workflow_context import WorkflowContext

    found = (
        ctx.record_svc.recently_changed(body.workflow_schema, 1)
        if body.workflow_schema
        else []
    )
    if not found:
        raise HTTPException(422, detail="There is no record to match within yet.")
    record = found[0]
    dataset = ctx.collection_svc._datasets.get_by_id(record.dataset_id)
    wf_ctx = WorkflowContext(record=record, dataset=dataset, _app_ctx=ctx)
    try:
        rows = preview(
            wf_ctx,
            body.names,
            schema_name=body.schema_name,
            match_on=body.match_on,
            pattern=body.pattern,
        )
    except ValueError as e:
        raise HTTPException(422, detail=str(e))
    return [FilePreviewRow(**r) for r in rows]


@router.get(
    "/{stem}",
    response_model=WorkflowDetailResponse,
    dependencies=[reads_whole_project()],
)
def get_workflow(stem: str, ctx: AppContext = Depends(get_ctx)):
    try:
        path, wf, content = ctx.workflow_svc.get(stem)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError:
        # Shown as text, to be fixed and saved; it never runs as it is.
        path, content = ctx.workflow_svc.read_anyway(stem)
        problem = next(
            (p for at, p in ctx.workflow_svc.unreadable() if at.stem == path.stem),
            "This workflow can't be read.",
        )
        return WorkflowDetailResponse(
            name=name_in_text(content, path.stem),
            description=None,
            steps=0,
            filename=path.name,
            stem=path.stem,
            content=content,
            enabled=False,
            cant_read=problem,
            version=ctx.workflow_svc.version_of(stem),
            newest_version=_newest(ctx, stem),
        )
    return _detail(
        path.stem,
        path.name,
        wf,
        content,
        ctx.workflow_svc.version_of(stem),
        _newest(ctx, stem),
    )


def _newest(ctx: AppContext, stem: str) -> int | None:
    """On a host that keeps workflows in its library: the newest version."""
    if not features.workflows_in_library(ctx.project.features):
        return None
    try:
        return ctx.library_svc.item(WORKFLOW, stem).version
    except NotFoundError:
        return None


def _in_library(ctx: AppContext) -> None:
    if not features.workflows_in_library(ctx.project.features):
        raise HTTPException(404, detail="Versions are kept only on a host.")


def _rules_host(stem: str, ctx: AppContext) -> tuple[SetsWorkflowRules, str]:
    hosted = ctx.project.hosted_runs
    if not isinstance(hosted, SetsWorkflowRules):
        raise HTTPException(501, detail="Workflows have no rules here.")
    try:
        _, wf_def, _ = ctx.workflow_svc.get(stem)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError:  # one that can't be read keeps its rules
        return hosted, _name_anyway(ctx, stem)
    return hosted, wf_def.name


def _name_anyway(ctx: AppContext, stem: str) -> str:
    """The name of a workflow that can't be read, from its text if it says."""
    try:
        return name_in_text(ctx.workflow_svc.read_anyway(stem)[1], stem)
    except NotFoundError:
        return stem


def _rules_response(r: Any) -> WorkflowRulesResponse:
    return WorkflowRulesResponse(
        rules=[
            WorkflowRule(key=x.key, label=x.label, help=x.help, chosen=list(x.chosen))
            for x in r.rules
        ],
        choices=[
            WorkflowRuleChoice(id=c.id, name=c.name, count=c.count) for c in r.choices
        ],
        manage_url=r.manage_url,
        can_edit=r.can_edit,
    )


@router.get(
    "/{stem}/rules",
    response_model=WorkflowRulesResponse,
    dependencies=[requires_any(HOSTED_RUNS)],
)
def workflow_rules(stem: str, ctx: AppContext = Depends(get_ctx)):
    """The host's rules for this workflow (who may run it, whose runs wait for
    approval). 501 where the host keeps none."""
    hosted, name = _rules_host(stem, ctx)
    return _rules_response(hosted.workflow_rules(name))


@router.put(
    "/{stem}/rules",
    response_model=WorkflowRulesResponse,
    dependencies=[requires_any(HOSTED_RUNS), edits_workflows()],
)
def set_workflow_rules(
    stem: str, body: WorkflowRulesRequest, ctx: AppContext = Depends(get_ctx)
):
    hosted, name = _rules_host(stem, ctx)
    return _rules_response(hosted.set_workflow_rules(name, body.chosen))


@router.get(
    "/{stem}/history",
    response_model=WorkflowHistoryResponse,
    dependencies=[reads_whole_project()],
)
def workflow_history(stem: str, ctx: AppContext = Depends(get_ctx)):
    """Every saved version (who, when, how many runs used it) and every change
    of which version runs, or of on/off."""
    _in_library(ctx)
    try:
        h = ctx.library_svc.history(stem)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    hosted = ctx.project.hosted_runs
    counts: dict[int, int] | None = None
    if isinstance(hosted, CountsRunsByVersion):
        counts = hosted.runs_by_version(stem)
    return WorkflowHistoryResponse(
        running=h["running"],
        newest=h["newest"],
        enabled=h["enabled"],
        versions=[
            WorkflowVersionRow(
                **v, runs=None if counts is None else counts.get(v["version"], 0)
            )
            for v in h["versions"]
        ],
        changes=[WorkflowChangeRow(**c) for c in h["changes"]],
    )


@router.get(
    "/{stem}/versions/{version}",
    response_model=WorkflowVersionResponse,
    dependencies=[reads_whole_project()],
)
def workflow_version(stem: str, version: int, ctx: AppContext = Depends(get_ctx)):
    """One saved version: its text and the files it was saved with."""
    _in_library(ctx)
    try:
        content, files = ctx.library_svc.version_files(stem, version)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    prefix = f"steps/{stem}/"
    return WorkflowVersionResponse(
        version=version,
        content=content,
        files=[
            WorkflowVersionFile(
                path=f.name.removeprefix(prefix),
                version=f.version,
                text=None if f.binary else f.content,
                sha256=f.sha256,
                size=f.size,
            )
            for f in files
        ],
    )


@router.post(
    "/{stem}/use",
    response_model=WorkflowDetailResponse,
    dependencies=[edits_workflows()],
)
def use_workflow_version(
    stem: str, body: WorkflowUseRequest, ctx: AppContext = Depends(get_ctx)
):
    """Make a saved version the one that runs (on or off stays as it is)."""
    _in_library(ctx)
    try:
        with _saving(ctx):
            ctx.workflow_svc.use_version(stem, body.version)  # type: ignore[attr-defined]
            ctx.commit()
        path, wf, content = ctx.workflow_svc.get(stem)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return _detail(
        stem,
        path.name,
        wf,
        content,
        ctx.workflow_svc.version_of(stem),
        _newest(ctx, stem),
    )


@router.put(
    "/{stem}", response_model=WorkflowDetailResponse, dependencies=[edits_workflows()]
)
def save_workflow(
    stem: str, body: WorkflowSaveRequest, ctx: AppContext = Depends(get_ctx)
):
    try:
        with _saving(ctx):
            path, wf = ctx.workflow_svc.save(stem, body.content, body.base_version)
            ctx.commit()
    except WorkflowValidationError as e:
        raise HTTPException(422, detail=e.errors)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return _detail(stem, path.name, wf, body.content, ctx.workflow_svc.version_of(stem))


@router.patch(
    "/{stem}", response_model=WorkflowDetailResponse, dependencies=[edits_workflows()]
)
def set_workflow_enabled(
    stem: str, body: WorkflowEnabledRequest, ctx: AppContext = Depends(get_ctx)
):
    """Switch a workflow on (its triggers start runs) or off (it runs only when
    someone starts or tries it). Only the file's `enabled:` line changes. 422
    when the workflow no longer passes its checks."""
    try:
        with _saving(ctx):
            path, wf, content = ctx.workflow_svc.set_enabled(
                stem, body.enabled, body.base_version
            )
            ctx.commit()
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    except WorkflowValidationError as e:
        raise HTTPException(422, detail=e.errors)
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return _detail(stem, path.name, wf, content, ctx.workflow_svc.version_of(stem))


@router.delete("/{stem}", status_code=204, dependencies=[edits_workflows()])
def delete_workflow(stem: str, force: bool = False, ctx: AppContext = Depends(get_ctx)):
    # ValidationError (e.g. workflow still has active jobs, force=False)
    # isn't caught here -- see the matching comment on store.remove_volume:
    # the registered CivexError handler already maps it to 422 consistently.
    try:
        ctx.workflow_svc.delete(stem, force=force)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    ctx.commit()


def _folder_choices(raw: Any, wf_def: WorkflowDef, ctx: AppContext) -> dict[str, Any]:
    """The folders a run is told to read for its Files steps (`{step id:
    {folder, glob, subfolders}}`), checked: only where this server reads
    folders, only for steps that ask for files. Read by the run itself, so
    its progress shows."""
    if not raw:
        return {}
    if not features.enabled(ctx.features, features.SERVER_PATH_IMPORT):
        raise FeatureUnavailableError(features.SERVER_PATH_IMPORT)
    asked = {k for k, v in run_inputs(wf_def).items() if v.type == "files"}
    chosen: dict[str, Any] = {}
    for step_id, spec in dict(raw).items():
        if step_id not in asked or not isinstance(spec, dict) or not spec.get("folder"):
            raise HTTPException(422, detail=f"'{step_id}' doesn't ask for files.")
        chosen[step_id] = {
            "folder": str(spec["folder"]),
            "glob": str(spec.get("glob") or "*"),
            "subfolders": bool(spec.get("subfolders")),
        }
    return chosen


def _scripts(given: dict[str, str]) -> dict[str, str]:
    """The step scripts a trial was sent (unsaved text), checked as a publish
    would: a path under _civex and a bounded text."""
    from civex.domain.library import SCRIPT, content_problem, name_problem

    for path, text in given.items():
        problem = name_problem(SCRIPT, path) or content_problem(SCRIPT, path, text)
        if problem:
            raise HTTPException(422, detail=problem)
    return given


async def _form_inputs(
    form: Any, wf_def: WorkflowDef, record_id: str, ctx: AppContext
) -> dict[str, Any] | None:
    """The files a form carries for each declared `files` input, stored, as
    the `__input__` outputs a run starts with (None when there are none)."""
    from civex.server.routers.record_files import _Hashing, _read_chunks

    # Files uploaded as run inputs belong to the triggering record's
    # collection, whose home volume (if any) receives new content.
    input_collection: str | None = None
    if record_id:
        try:
            input_collection = str(ctx.record_svc.get(record_id).dataset_id)
        except NotFoundError:
            input_collection = None
    resolved: dict[str, Any] = {}
    try:
        folders = _folder_choices(
            json.loads(str(form.get("folders") or "null")), wf_def, ctx
        )
    except json.JSONDecodeError as e:
        raise HTTPException(422, detail=f"Invalid folders: {e}")
    resolved.update(folders)
    for input_name, input_decl in run_inputs(wf_def).items():
        if input_decl.type != "files" or input_name in folders:
            continue
        refs = []
        for upload in form.getlist(input_name):
            if isinstance(upload, UploadFile):
                try:
                    ref = await ctx.file_svc.store_stream(
                        _Hashing(_read_chunks(upload), ctx.file_svc.exists),
                        upload.filename or "upload",
                        upload.size,
                        input_collection,
                    )
                except (AllVolumesFull, VolumeUnavailableError) as e:
                    raise volume_unavailable(e)
                refs.append(ref.to_dict())
        if refs:
            resolved[input_name] = refs
    return {"__input__": resolved} if resolved else None


def _cited(value: Any) -> list[str]:
    """The stored files a field value names (a file, or a list of them)."""
    items = value if isinstance(value, list) else [value]
    return [str(v["sha256"]) for v in items if isinstance(v, dict) and "sha256" in v]


def _check_held(ctx: AppContext, shas: Iterable[str]) -> None:
    """Every file a trial is given by reference is one the caller may read and
    that is stored here: else a step would be handed a file that isn't there."""
    for sha in shas:
        try:
            ctx.file_svc.check_readable(sha)
        except NotFoundError:
            raise HTTPException(422, detail="A file given with it isn't here.")
        if not ctx.file_svc.exists(sha):
            raise HTTPException(422, detail="A file given with it isn't here.")


_STORED_INPUTS = TypeAdapter(dict[str, list[FileRefResponse]])


def _given_inputs(
    given: dict[str, list[FileRefResponse]], wf_def: WorkflowDef, ctx: AppContext
) -> dict[str, Any] | None:
    """The files given by reference for each `files` input (`inputs`), checked,
    as the `__input__` outputs a run starts with (None when there are none)."""
    if not given:
        return None
    asked = {k for k, v in run_inputs(wf_def).items() if v.type == "files"}
    resolved: dict[str, Any] = {}
    for name, refs in given.items():
        if name not in asked:
            raise HTTPException(
                422, detail=f"'{name}' isn't a file this workflow is started with."
            )
        _check_held(ctx, [r.sha256 for r in refs])
        if refs:
            resolved[name] = [r.model_dump() for r in refs]
    return {"__input__": resolved} if resolved else None


def _started_with(
    wf_def: WorkflowDef, files: dict[str, Any] | None, values: Any
) -> dict[str, Any] | None:
    """What a run or trial starts with (`{"__input__": ...}`, None for nothing):
    the files already resolved (`files`, in that form) and the `value` inputs
    given, checked (422 for one the workflow doesn't ask for)."""
    if values is not None and not isinstance(values, dict):
        raise HTTPException(422, detail="`values` must name each value it gives.")
    try:
        checked = given_values(wf_def, values)
    except ValueError as e:
        raise HTTPException(422, detail=str(e))
    merged = {**((files or {}).get("__input__") or {}), **checked}
    return {"__input__": merged} if merged else None


def _form_values(form: Any) -> Any:
    """The `values` part of a form: JSON, so a number stays a number."""
    try:
        return json.loads(str(form.get("values") or "{}"))
    except json.JSONDecodeError as e:
        raise HTTPException(422, detail=f"Invalid values: {e}")


MADE_UP_PART = "made_up."


def _may_make_up(ctx: AppContext, spec: MadeUpRecord, with_files: bool) -> None:
    """The made-up record is the tester's, not the workflow's: the person must
    be able to add one of its kind in that collection (and add files when it
    carries any), whatever the workflow itself may do."""
    from civex.domain.file_access import pluralize
    from civex.domain.naming import display_label
    from civex.domain.permissions import ADD_FILES, WRITE_RECORDS

    dataset = ctx.collection_svc.get(spec.collection)
    perms = ctx.project.permissions
    if perms.can(WRITE_RECORDS, dataset.id) and (
        not with_files or perms.can(ADD_FILES, dataset.id)
    ):
        return
    schema = ctx.schema_svc.get(spec.schema_name)
    kind = pluralize(display_label(schema.name, schema.label))
    raise HTTPException(
        403,
        detail=f"You can't add {kind} here, so you can't make one up to test on.",
    )


async def _make_up(ctx: AppContext, form: Any, spec: MadeUpRecord) -> str:
    """Create the record a trial is to run on, in the trial's own transaction
    (which is always rolled back): its files are the form's `made_up.<field>`
    parts, stored as `POST .../records/with-files` stores them. A value it
    refuses is the same 422 as there. Its new file content is not removed
    afterwards: something else may take the same bytes while the trial runs,
    so it is left, unreferenced, for the store's clean-up."""
    from civex.server.routers.record_files import (
        _file_field,
        _Hashing,
        _read_chunks,
        _with_file,
    )

    try:
        record_id = uuid.UUID(spec.id)
    except ValueError:
        raise HTTPException(422, detail="The made-up record's id is not valid.")
    dataset = ctx.collection_svc.get(spec.collection)
    data = dict(spec.data)
    parts = [
        key
        for key, part in (form.multi_items() if form is not None else ())
        if key.startswith(MADE_UP_PART) and isinstance(part, UploadFile)
    ]
    cited = [sha for v in data.values() for sha in _cited(v)]
    _may_make_up(ctx, spec, bool(parts or cited))
    _check_held(ctx, cited)
    for key, part in form.multi_items() if form is not None else ():
        if not key.startswith(MADE_UP_PART) or not isinstance(part, UploadFile):
            continue
        field = key[len(MADE_UP_PART) :]
        dtype = _file_field(ctx, spec.schema_name, field)
        try:
            ref = await ctx.file_svc.store_stream(
                _Hashing(_read_chunks(part), ctx.file_svc.exists),
                part.filename or "upload",
                part.size,
                str(dataset.id),
            )
        except (AllVolumesFull, VolumeUnavailableError) as e:
            raise volume_unavailable(e)
        data = _with_file(data, field, dtype, ref)
    try:
        ctx.record_svc.get(str(record_id))
    except NotFoundError:
        pass
    else:
        raise HTTPException(422, detail="That id is a real record's.")
    dto = ctx.record_svc.add(
        spec.collection,
        spec.schema_name,
        data,
        parent_record_id=spec.parent_record_id,
        record_id=record_id,
    )
    return str(dto.id)


@router.post(
    "/try",
    response_model=WorkflowTrialResponse,
    dependencies=[
        Depends(_tries_here),
        reads_whole_project(),
        edits_workflows(),
    ],
)
async def try_workflow_on_record(request: Request, ctx: AppContext = Depends(get_ctx)):
    """Try a workflow (saved or not: the YAML is sent) on one record without
    keeping anything: it runs as a real run would, inside a transaction that is
    always rolled back, and the answer says what it would have done (each
    record created, changed or deleted, with the values before and after, and
    the runs its saves would start). JSON `{content, record_id}`, or a form
    with those plus the files for each `files` input. Works whether the
    workflow is on or off, and while automation is paused. 422 when the YAML
    doesn't pass its checks or the record isn't the kind it runs on; a step
    that fails is not an error but `ok: false` with `error`."""
    content_type = request.headers.get("content-type", "")
    form = None
    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            raw = {
                "content": str(form.get("content", "")),
                "record_id": str(form.get("record_id", "")),
                "scripts": json.loads(str(form.get("scripts") or "{}")),
                "only_step": str(form.get("only_step") or "") or None,
            }
        else:
            raw = await request.json()
        body = WorkflowTrialRequest.model_validate(raw)
    except (json.JSONDecodeError, PydanticValidationError) as e:
        raise HTTPException(422, detail=f"Invalid request: {e}")
    content, record_id, body_scripts = body.content, body.record_id, body.scripts
    if not record_id:
        raise HTTPException(422, detail="Choose a record to try it on.")
    try:
        wf_def = ctx.workflow_svc.check(content)
    except WorkflowValidationError as e:
        raise HTTPException(422, detail=e.errors)
    input_data = (
        await _form_inputs(form, wf_def, record_id, ctx) if form is not None else None
    )
    try:
        # Off the event loop: a trial can run for minutes on a host.
        result = await run_in_threadpool(
            try_workflow, ctx, wf_def, record_id, input_data, _scripts(body_scripts)
        )
    finally:
        # Nothing of a trial stays, not even the files it was given.
        ctx.rollback()
    return WorkflowTrialResponse.model_validate(result.to_dict())


@router.post(
    "/try-many",
    response_model=WorkflowTrialManyResponse,
    dependencies=[
        Depends(_tries_here),
        reads_whole_project(),
        edits_workflows(),
    ],
)
async def try_workflow_on_records(request: Request, ctx: AppContext = Depends(get_ctx)):
    """Try a workflow on several records at once, keeping nothing: each is
    tried as `POST /workflows/try` would, one after the other, and all of it is
    rolled back. Names no records and it takes the most recently changed
    records of the kind the workflow runs on (`sample`, 5 by default), so an
    editor can show what a change would do without anyone choosing. JSON
    `{content, record_ids, sample}`, or a form with those (`record_ids`
    repeated) plus the files for each `files` input, given to every trial. A
    record it can't run on is answered with `problem`, not an error.
    `made_up` tries it on a record made up for the trial instead (its files
    as `made_up.<field>` parts): created first, inside the same rolled-back
    transaction, so neither it nor what its creation would start is kept."""
    content_type = request.headers.get("content-type", "")
    form = None
    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            raw = {
                "content": str(form.get("content", "")),
                "record_ids": [str(v) for v in form.getlist("record_ids") if v],
                "sample": int(str(form.get("sample") or 5)),
                "scripts": json.loads(str(form.get("scripts") or "{}")),
                "only_step": str(form.get("only_step") or "") or None,
                "made_up": json.loads(str(form.get("made_up") or "null")),
                "values": json.loads(str(form.get("values") or "{}")),
                "watch": str(form.get("watch") or "") or None,
            }
        else:
            raw = await request.json()
        body = WorkflowTrialManyRequest.model_validate(raw)
    except (json.JSONDecodeError, ValueError, PydanticValidationError) as e:
        raise HTTPException(422, detail=f"Invalid request: {e}")
    try:
        wf_def = ctx.workflow_svc.check(body.content)
    except WorkflowValidationError as e:
        raise HTTPException(422, detail=e.errors)
    sampled = not body.record_ids and body.made_up is None
    if body.made_up is not None:
        ids: list[str] = []
    elif sampled:
        if not wf_def.record_schema:
            raise HTTPException(
                422, detail="Choose the kind of record it runs on to try it."
            )
        ids = [
            str(r.id)
            for r in ctx.record_svc.recently_changed(wf_def.record_schema, body.sample)
        ]
    else:
        ids = body.record_ids
    trials: list[TrialOnRecord] = []
    made_up: str | None = None
    watched = live_mod.WATCHES.open(_watch_key(ctx), body.watch) if body.watch else None
    try:
        if body.made_up is not None:
            made_up = await _make_up(ctx, form, body.made_up)
            ids = [made_up]
        input_data = _started_with(
            wf_def,
            (
                await _form_inputs(form, wf_def, ids[0] if ids else "", ctx)
                if form is not None
                else None
            )
            or _given_inputs(body.inputs, wf_def, ctx),
            body.values,
        )
        for record_id in ids:
            try:
                record = ctx.record_svc.get(record_id)
            except NotFoundError:
                trials.append(
                    TrialOnRecord(record_id=record_id, problem="No such record.")
                )
                continue
            try:
                result = await run_in_threadpool(
                    try_workflow,
                    ctx,
                    wf_def,
                    str(record.id),
                    input_data,
                    _scripts(body.scripts),
                    None,
                    body.only_step,
                    wrote=made_up is not None,
                    live=watched,
                )
            except (ValidationError, NotFoundError) as e:
                trials.append(
                    TrialOnRecord(
                        record_id=str(record.id),
                        name=record.natural_name,
                        problem=str(e),
                        made_up=made_up is not None,
                    )
                )
                continue
            trials.append(
                TrialOnRecord(
                    record_id=str(record.id),
                    name=record.natural_name,
                    result=WorkflowTrialResponse.model_validate(result.to_dict()),
                    made_up=made_up is not None,
                )
            )
    finally:
        ctx.rollback()
        if body.watch:
            live_mod.WATCHES.close(_watch_key(ctx), body.watch)
    return WorkflowTrialManyResponse(trials=trials, sampled=sampled)


def _watch_key(ctx: AppContext) -> str:
    return str(ctx.config.project_root)


def _live_steps(steps: list[dict[str, Any]]) -> list[LiveStepResponse]:
    return [LiveStepResponse.model_validate(s) for s in live_mod.answer(steps)]


@router.get(
    "/try-many/{watch}/steps",
    response_model=TrialLiveResponse,
    dependencies=[
        Depends(_tries_here),
        reads_whole_project(),
        edits_workflows(),
    ],
)
def watch_try(watch: str, ctx: AppContext = Depends(get_read_ctx)):
    """The steps of a test started with `watch` (`POST /workflows/try-many`)
    as they go: each one's state, how long it has taken and, while it runs,
    the last lines it printed. Empty once the test has ended, or when this
    process isn't the one running it."""
    found = live_mod.WATCHES.get(_watch_key(ctx), watch[:64])
    return TrialLiveResponse(steps=_live_steps(found.snapshot()) if found else [])


def _trying(ctx: AppContext) -> TriesWorkflows:
    """The host's way of trying a workflow on its runner (a trial)."""
    hosted = ctx.project.hosted_runs
    if (
        HOSTED_RUNS not in ctx.project.features
        or hosted is None
        or not isinstance(hosted, TriesWorkflows)
    ):
        raise HTTPException(501, detail="Trying a workflow is not offered here.")
    return hosted


def _host_row(r: HostTrialRecord) -> TrialOnRecord:
    """A host's answer for one record, held to the limits of a local trial."""
    if r.problem:
        return TrialOnRecord(
            record_id=r.record_id, name=r.name, problem=r.problem, made_up=r.made_up
        )
    changes, more = clamp_changes(r.changes, r.more_changes, first=r.record_id)
    return TrialOnRecord(
        record_id=r.record_id,
        name=r.name,
        made_up=r.made_up,
        result=WorkflowTrialResponse(
            ok=r.ok,
            steps=clamp_steps(r.steps),
            changes=[TrialRecordChange.model_validate(c) for c in changes],
            more_changes=more,
            unapplied=r.unapplied,
            would_start=r.would_start,
            error=r.error,
            log=r.log[-MAX_LOG_CHARS:] if r.log else r.log,
            not_allowed=[
                RunNotAllowedResponse.model_validate(n) for n in r.not_allowed[:200]
            ],
            wanted=r.wanted,
            save=SaveStageResponse.from_saved(r.save),
        ),
    )


def _trial_answer(
    trial: HostTrial, workflow: str, shown: list[TrialOnRecord] | None = None
) -> HostedTrialResponse:
    rows = [_host_row(r) for r in trial.records]
    going = trial.run.status in ("pending", "running")
    said = trial.live if going and isinstance(trial.live, dict) else None
    return HostedTrialResponse(
        id=trial.run.id,
        workflow=workflow,
        status=trial.run.status,
        error=trial.run.error,
        stage=trial.run.stage if trial.run.stage in STAGES else None,
        trials=[*(shown or []), *rows],
        live=(
            TrialLiveResponse(
                record_id=str(said.get("record_id") or "")[:64] or None,
                steps=_live_steps(list(said.get("steps") or [])),
            )
            if said is not None
            else None
        ),
    )


@router.post(
    "/trials",
    response_model=HostedTrialResponse,
    status_code=202,
    dependencies=[requires_any(HOSTED_RUNS), reads_whole_project(), edits_workflows()],
)
def start_trial(body: WorkflowTrialManyRequest, ctx: AppContext = Depends(get_ctx)):
    """`POST /workflows/try-many` where the host runs the workflow: the host
    tries it on its runner exactly as it would run it (the YAML and scripts sent
    here, saved or not), applying and keeping nothing, and this answers at once
    with the trial's id (202) to poll at `GET /workflows/trials/{id}`. Records it
    can't be tried on come back in `trials` with their `problem`. Names no
    records and it takes the most recently changed of the kind it runs on."""
    hosted = _trying(ctx)
    try:
        wf_def = ctx.workflow_svc.check(body.content)
    except WorkflowValidationError as e:
        raise HTTPException(422, detail=e.errors)
    made_up = body.made_up
    sampled = not body.record_ids and made_up is None
    if made_up is not None:
        try:
            uuid.UUID(made_up.id)
        except ValueError:
            raise HTTPException(422, detail="The made-up record's id is not valid.")
        ids: list[str] = []
    elif sampled:
        if not wf_def.record_schema:
            raise HTTPException(
                422, detail="Choose the kind of record it runs on to try it."
            )
        ids = [
            str(r.id)
            for r in ctx.record_svc.recently_changed(wf_def.record_schema, body.sample)
        ]
    else:
        ids = list(dict.fromkeys(body.record_ids))
    given = _started_with(wf_def, _given_inputs(body.inputs, wf_def, ctx), body.values)
    if made_up is not None:
        cited = [sha for v in made_up.data.values() for sha in _cited(v)]
        _may_make_up(ctx, made_up, bool(cited))
        _check_held(ctx, cited)
    problems: list[TrialOnRecord] = []
    valid: list[str] = []
    for raw in ids:
        try:
            record = ctx.record_svc.get(raw)
        except (NotFoundError, ValueError):
            problems.append(TrialOnRecord(record_id=raw, problem="No such record."))
            continue
        if record.deleted_at is not None:
            problem = "That record is deleted, so a workflow can't run on it."
        elif wf_def.record_schema and record.schema_name != wf_def.record_schema:
            problem = (
                f"This workflow runs on {wf_def.record_schema} records; that one "
                f"is a {record.schema_name}."
            )
        else:
            valid.append(str(record.id))
            continue
        problems.append(
            TrialOnRecord(
                record_id=str(record.id), name=record.natural_name, problem=problem
            )
        )
    if made_up is not None:
        try:
            ctx.record_svc.get(made_up.id)
        except NotFoundError:
            valid = [made_up.id]
        else:
            raise HTTPException(422, detail="That id is a real record's.")
    if not valid:
        return HostedTrialResponse(
            id="",
            workflow=wf_def.name,
            status="completed",
            trials=problems,
            sampled=sampled,
        )
    run = hosted.start_trial(
        TrialRequest(
            workflow=wf_def.name,
            content=body.content,
            record_ids=tuple(valid),
            scripts=_scripts(body.scripts),
            actor=ctx.project.actor,
            only_step=body.only_step,
            made_up=made_up.model_dump() if made_up is not None else None,
            inputs=given or {},
        )
    )
    return HostedTrialResponse(
        id=run.id,
        workflow=wf_def.name,
        status=run.status,
        error=run.error,
        stage=run.stage if run.stage in STAGES else None,
        trials=problems,
        sampled=sampled,
    )


@router.get(
    "/trials/{trial_id}",
    response_model=HostedTrialResponse,
    dependencies=[requires_any(HOSTED_RUNS), reads_whole_project(), edits_workflows()],
)
def get_trial(trial_id: str, ctx: AppContext = Depends(get_read_ctx)):
    """A trial as it stands: its status and the answers it has so far."""
    found = _trying(ctx).get_trial(trial_id)
    if found is None:
        raise HTTPException(404, detail="No such trial.")
    return _trial_answer(found, found.run.workflow)


@router.delete(
    "/trials/{trial_id}",
    status_code=204,
    dependencies=[requires_any(HOSTED_RUNS), reads_whole_project(), edits_workflows()],
)
def cancel_trial(trial_id: str, ctx: AppContext = Depends(get_read_ctx)):
    """Stop a trial nobody is waiting for any more (the editor changed). A
    finished one is left as it is."""
    _trying(ctx).cancel_trial(trial_id)


# The most runs `run-many` lists in its answer (it says how many in all).
_MAX_STARTED_LISTED = 500


def _hosted(ctx: AppContext) -> HostedRuns | None:
    """The host's way of making runs, when it makes them in place of this
    machine (`workflows.hosted_runs`)."""
    project = ctx.project
    if HOSTED_RUNS in project.features and project.hosted_runs is not None:
        return project.hosted_runs
    if LOCAL_WORKFLOWS not in project.features:
        raise FeatureUnavailableError(LOCAL_WORKFLOWS)
    return None


def _hand_over(
    hosted: HostedRuns,
    ctx: AppContext,
    name: str,
    record_ids: list[str],
    inputs: dict[str, Any],
) -> HostedRunResponse:
    run = hosted.submit(
        RunRequest(
            workflow=name,
            record_ids=tuple(record_ids),
            inputs=inputs,
            actor=ctx.project.actor,
        )
    )
    return HostedRunResponse(
        id=run.id,
        workflow=run.workflow,
        status=run.status,
        url=run.url,
        record_count=run.record_count or len(record_ids),
    )


@router.post(
    "/{name}/run-many",
    response_model=RunManyResponse,
    status_code=202,
    dependencies=[requires_any(LOCAL_WORKFLOWS, HOSTED_RUNS), reads_whole_project()],
)
def run_workflow_on_many(
    name: str,
    body: RunManyRequest,
    background_tasks: BackgroundTasks,
    ctx: AppContext = Depends(get_ctx),
):
    """Run one workflow on several records, named by `record_ids` (at most
    2000) or by a query (`schema_name`, `filter`, ... -- "all N matching", up to
    100,000, read a page at a time). One queued run per record, or for a
    `batch` workflow runs of up to 10,000 records; a host that makes the runs
    is handed runs of up to 10,000 records. Queued a page at a time. A record
    that is missing, or is not the schema the workflow is for, is listed under
    `skipped` with the reason and the rest are still queued. A workflow that
    asks for files cannot be run this way (422): the files differ per run.
    Refused (422) while automation is paused."""
    wf_def = ctx.workflow_svc.find_by_name(name)
    if wf_def is None:
        raise HTTPException(404, detail=f"Workflow '{name}' not found")
    if any(i.type == "files" for i in run_inputs(wf_def).values()):
        raise HTTPException(
            422,
            detail=f"Workflow '{name}' needs files for each run, so it can't be "
            "run on several records at once.",
        )
    hosted = _hosted(ctx)
    started_with = _started_with(wf_def, None, body.values)
    skipped: list[SkippedJob] = []
    if body.record_ids is not None:
        valid: list[str] = []
        for raw in dict.fromkeys(body.record_ids):
            try:
                record = ctx.record_svc.get(raw)
            except (NotFoundError, ValueError):
                skipped.append(SkippedJob(id=raw, reason="No such record."))
                continue
            if wf_def.record_schema and record.schema_name != wf_def.record_schema:
                skipped.append(
                    SkippedJob(
                        id=raw,
                        reason=f"Not a {wf_def.record_schema} record "
                        f"(it is a {record.schema_name}).",
                    )
                )
                continue
            valid.append(str(record.id))
        chunks: Iterator[list[str]] = iter([valid] if valid else [])
    else:
        kind = body.schema_name or wf_def.record_schema
        if not kind or (wf_def.record_schema and kind != wf_def.record_schema):
            raise HTTPException(
                422,
                detail=f"Choose the records: 'record_ids', or a query for "
                f"{wf_def.record_schema or 'one kind of record'} records.",
            )
        query = body.model_copy(update={"schema_name": kind}).to_query()
        try:
            if count_matching(ctx, query) == 0:
                return RunManyResponse()
        except NotFoundError as e:
            raise HTTPException(404, detail=str(e))
        chunks = matching_record_ids(ctx, query)

    # A host gets, and a batch workflow runs on, whole runs of up to
    # MAX_RUN_RECORDS records; any other workflow is queued a page at a time.
    if hosted is not None or wf_def.batch:
        chunks = regroup(chunks)
    started: list[WorkflowJobResponse] = []
    first: HostedRunResponse | None = None
    runs = records = 0
    for chunk in chunks:
        if hosted is not None:
            made = _hand_over(hosted, ctx, wf_def.name, chunk, started_with or {})
            first = first or made
            runs += 1
        else:
            jobs = ctx.job_svc.enqueue_many(
                wf_def, [uuid.UUID(i) for i in chunk], input_data=started_with
            )
            ctx.commit()  # each page on its own: the transaction stays small
            runs += len(jobs)
            room = _MAX_STARTED_LISTED - len(started)
            started += [WorkflowJobResponse.from_dto(j) for j in jobs[:room]]
        records += len(chunk)
    if runs and hosted is None:
        background_tasks.add_task(run_pending_jobs, context_factory(ctx.project))
    return RunManyResponse(
        started=started, hosted=first, skipped=skipped, runs=runs, records=records
    )


@router.post(
    "/{name}/run",
    response_model=WorkflowJobResponse | HostedRunResponse,
    status_code=202,
    dependencies=[requires_any(LOCAL_WORKFLOWS, HOSTED_RUNS), reads_whole_project()],
)
async def run_workflow(
    name: str,
    background_tasks: BackgroundTasks,
    request: Request,
    ctx: AppContext = Depends(get_ctx),
):
    wf_def = ctx.workflow_svc.find_by_name(name)
    if wf_def is None:
        raise HTTPException(404, detail=f"Workflow '{name}' not found")
    hosted = _hosted(ctx)

    # Accept both JSON (simple run) and multipart/form-data (batch run with files).
    content_type = request.headers.get("content-type", "")
    input_data: dict[str, Any] | None = None

    if (
        "multipart/form-data" in content_type
        or "application/x-www-form-urlencoded" in content_type
    ):
        form = await request.form()
        record_id = str(form.get("record_id", ""))
        if hosted is not None:
            if any(isinstance(v, UploadFile) for v in form.values()):
                raise ValidationError(
                    "This host takes a run's files already stored: send them "
                    "with PUT /files/batch, then name them in `inputs`."
                )
            input_data = _started_with(wf_def, None, _form_values(form))
        else:
            input_data = _started_with(
                wf_def,
                await _form_inputs(form, wf_def, record_id, ctx),
                _form_values(form),
            )
    else:
        try:
            body = await request.json()
        except json.JSONDecodeError as e:
            raise HTTPException(422, detail=f"Invalid JSON body: {e}")
        record_id = body.get("record_id", "")
        if hosted is not None:
            # A host's run takes its files already stored (`PUT /files/batch`)
            # and named here, as a trial does: the run is made later, elsewhere.
            try:
                stored = _STORED_INPUTS.validate_python(body.get("inputs") or {})
            except PydanticValidationError as e:
                raise HTTPException(422, detail=f"Invalid inputs: {e}")
            input_data = _started_with(
                wf_def, _given_inputs(stored, wf_def, ctx), body.get("values")
            )
        else:
            folders = _folder_choices(body.get("folders"), wf_def, ctx)
            input_data = _started_with(
                wf_def, {"__input__": folders} if folders else None, body.get("values")
            )

    if not record_id:
        raise HTTPException(422, detail="record_id is required")

    try:
        record = ctx.record_svc.get(record_id)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))

    if wf_def.record_schema and record.schema_name != wf_def.record_schema:
        raise HTTPException(
            422,
            detail=f"Workflow '{name}' requires a {wf_def.record_schema} record, "
            f"got {record.schema_name}",
        )

    if hosted is not None:
        return await run_in_threadpool(
            _hand_over, hosted, ctx, wf_def.name, [str(record_id)], input_data or {}
        )
    job = ctx.job_svc.enqueue_manual(name, record, input_data=input_data)
    ctx.commit()
    background_tasks.add_task(run_pending_jobs, context_factory(ctx.project))
    return WorkflowJobResponse.from_dto(job)
