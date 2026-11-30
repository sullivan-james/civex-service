from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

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
from civex.server.background import run_pending_jobs
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from civex.domain.features import HOSTED_RUNS, LOCAL_WORKFLOWS
from civex.server.deps import (
    edits_workflows,
    get_ctx,
    get_read_ctx,
    reads_whole_project,
    requires,
    requires_any,
)
from civex.server.models import (
    StandInRequest,
    SourcesRequest,
    FilePreviewRequest,
    FilePreviewRow,
    RunManyRequest,
    HostedRunResponse,
    HostedTrialResponse,
    RunManyResponse,
    SkippedJob,
    WorkflowDetailResponse,
    WorkflowInputResponse,
    WorkflowJobResponse,
    WorkflowBinaryFile,
    WorkflowFileSaved,
    WorkflowFilesResponse,
    StepFolderResponse,
    WorkflowScriptResponse,
    WorkflowScriptSave,
    WorkflowResponse,
    WorkflowEnabledRequest,
    WorkflowSaveRequest,
    TrialOnRecord,
    TrialRecordChange,
    WorkflowTrialManyRequest,
    WorkflowTrialManyResponse,
    WorkflowTrialRequest,
    WorkflowTrialResponse,
    WorkflowStepResponse,
    TestSetRequest,
    TestSetResponse,
    WorkflowTestCaseResultResponse,
    WorkflowTestsRequest,
    WorkflowTestsResponse,
    WorkflowTypesResponse,
    WorkflowTriggerResponse,
)
from civex.workflows.hosted_runs import (
    HostedRuns,
    HostTrial,
    HostTrialRecord,
    RunRequest,
    TriesWorkflows,
    TrialRequest,
)
from civex.workflows.definition import WorkflowDef, run_inputs, trigger_summaries
from civex.workflows.selection import count_matching, matching_record_ids, regroup
from civex.workflows.trial import (
    MAX_LOG_CHARS,
    clamp_changes,
    clamp_steps,
    try_workflow,
)

router = APIRouter(prefix="/workflows", tags=["workflows"])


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
    return triggers or None


def _inputs(wf: WorkflowDef) -> dict[str, WorkflowInputResponse] | None:
    return {
        k: WorkflowInputResponse(type=v.type, label=v.label, description=v.description)
        for k, v in run_inputs(wf).items()
    } or None


def _detail(
    stem: str,
    filename: str,
    wf: WorkflowDef,
    content: str,
    version: int | None = None,
):
    return WorkflowDetailResponse(
        version=version,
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
        place=wf.runs_on,
        batch=wf.batch,
        needs=wf.needs.model_dump(exclude_defaults=True) or None,
    )


@router.get(
    "", response_model=list[WorkflowResponse], dependencies=[reads_whole_project()]
)
def list_workflows(ctx: AppContext = Depends(get_ctx)):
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
        )
        for path, wf in ctx.workflow_svc.list_defs()
    ]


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
    "/{stem}/tests",
    response_model=WorkflowTestsResponse,
    dependencies=[requires(LOCAL_WORKFLOWS)],
)
def get_tests(stem: str, ctx: AppContext = Depends(get_ctx)):
    from civex.workflows.authoring import tests_path

    path = tests_path(ctx.config.civex_dir, Path(stem).name)
    return WorkflowTestsResponse(
        content=path.read_text(encoding="utf-8") if path.is_file() else ""
    )


@router.put(
    "/{stem}/tests",
    response_model=WorkflowTestsResponse,
    dependencies=[requires(LOCAL_WORKFLOWS)],
)
def save_tests(
    stem: str, body: WorkflowTestsRequest, ctx: AppContext = Depends(get_ctx)
):
    """Save a workflow's test cases (a YAML list of `{name, fields, expect}`);
    refused when they don't parse."""
    from civex.workflows.authoring import parse_cases, tests_path

    try:
        parse_cases(body.content)
    except (ValidationError, yaml.YAMLError) as e:
        raise HTTPException(422, detail=str(e))
    path = tests_path(ctx.config.civex_dir, Path(stem).name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.content, encoding="utf-8")
    return WorkflowTestsResponse(content=body.content)


@router.post(
    "/{stem}/tests/run",
    response_model=list[WorkflowTestCaseResultResponse],
    dependencies=[requires(LOCAL_WORKFLOWS), reads_whole_project()],
)
def run_tests(stem: str, ctx: AppContext = Depends(get_ctx)):
    """Run the saved test cases on the saved workflow. Each makes a record,
    tries the workflow on it and checks the result; nothing is kept."""
    from civex.workflows.authoring import parse_cases, run_cases, tests_path

    try:
        _, wf, _ = ctx.workflow_svc.get(stem)
    except NotFoundError as e:
        raise HTTPException(404, detail=str(e))
    path = tests_path(ctx.config.civex_dir, Path(stem).name)
    if not path.is_file():
        return []
    try:
        results = run_cases(ctx, wf, parse_cases(path.read_text(encoding="utf-8")))
    finally:
        ctx.rollback()
    return [WorkflowTestCaseResultResponse(**r.to_dict()) for r in results]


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
    "/{stem}/step-folders",
    response_model=list[StepFolderResponse],
    dependencies=[reads_whole_project()],
)
def list_step_folders(stem: str, ctx: AppContext = Depends(get_ctx)):
    """The folders of the workflow's files that hold a `step.yaml` (what a
    step's `uses: ./folder` runs), with their options, for the builder's form."""
    from civex.domain.library import name_problem, WORKFLOW
    from civex.workflows.step_folders import step_folders

    problem = name_problem(WORKFLOW, stem)
    if problem:
        raise HTTPException(422, detail=problem)
    return [
        StepFolderResponse(**f)
        for f in step_folders(ctx.workflow_svc.step_folder_files(stem))
    ]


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
        fps = trial_cache.fingerprints(wf, record, scripts)
        kept = trial_cache.seed((wf.name, str(record.id)), wf, fps)
        info = {
            "status": trial_cache.status((wf.name, str(record.id)), wf, fps),
            "stand_ins": trial_cache.stand_ins((wf.name, str(record.id))),
        }
    return wf, record, kept, info


@router.post(
    "/test-set",
    response_model=TestSetResponse,
    dependencies=[reads_whole_project(), edits_workflows()],
)
def run_test_set_endpoint(body: TestSetRequest, ctx: AppContext = Depends(get_ctx)):
    """Try the workflow (the YAML and scripts sent, saved or not) on every record
    of its `test:` set, saving nothing, and compare each record with what it
    should become: what it holds now, unless the set pins a value."""
    from civex.workflows.test_set import run_test_set

    try:
        wf = ctx.workflow_svc.check(body.content)
    except WorkflowValidationError as e:
        raise HTTPException(422, detail=e.errors)
    try:
        result = run_test_set(ctx, wf, _scripts(body.scripts))
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    finally:
        ctx.rollback()
    return result.to_dict()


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
        stand_ins=info.get("stand_ins"),
    )


@router.post("/stand-in", dependencies=[reads_whole_project(), edits_workflows()])
def set_stand_in(body: StandInRequest, ctx: AppContext = Depends(get_ctx)):
    """Use a table (pasted CSV) or a value in place of an input of step `step`
    for this sample's step runs, until it is removed (`text` null). Kept with the
    trial cache, never with the workflow."""
    import csv
    import io

    from civex.workflows import trial_cache

    wf, record, _, _ = _sample(ctx, body)
    if record is None or not 0 <= body.step < len(wf.steps):
        raise HTTPException(422, detail="Choose a sample record and a step first.")
    ref = wf.steps[body.step].inputs.get(body.input, "")
    src = ref.partition(".")[0]
    if not ref or src.startswith("__"):
        raise HTTPException(
            422, detail="Only what an earlier step gives can be made up."
        )
    value: Any = None
    if body.text is not None:
        if body.kind == "table":
            rows = list(csv.reader(io.StringIO(body.text.strip())))[:5001]
            if not rows:
                raise HTTPException(422, detail="That table has no rows.")
            heads = rows[0]
            value = {
                "encoding": "inline",
                "columns": heads,
                "dtypes": {h: "string" for h in heads},
                "data": {
                    h: [r[i] if i < len(r) else "" for r in rows[1:]]
                    for i, h in enumerate(heads)
                },
            }
        else:
            value = body.text
    try:
        trial_cache.set_stand_in((wf.name, str(record.id)), ref, value)
    except ValueError as e:
        raise HTTPException(422, detail=str(e))
    return {"ref": ref, "set": value is not None}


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
    dataset = ctx.dataset_svc._datasets.get_by_id(record.dataset_id)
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
    except ValidationError as e:
        raise HTTPException(422, detail=str(e))
    return _detail(path.stem, path.name, wf, content, ctx.workflow_svc.version_of(stem))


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
                data = await upload.read()
                try:
                    ref = ctx.file_svc.store_bytes(
                        data, upload.filename or "upload", input_collection
                    )
                except (AllVolumesFull, VolumeUnavailableError) as e:
                    raise HTTPException(507, detail=str(e))
                refs.append(ref.to_dict())
        if refs:
            resolved[input_name] = refs
    return {"__input__": resolved} if resolved else None


@router.post(
    "/try",
    response_model=WorkflowTrialResponse,
    dependencies=[reads_whole_project(), edits_workflows()],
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
    dependencies=[reads_whole_project(), edits_workflows()],
)
async def try_workflow_on_records(request: Request, ctx: AppContext = Depends(get_ctx)):
    """Try a workflow on several records at once, keeping nothing: each is
    tried as `POST /workflows/try` would, one after the other, and all of it is
    rolled back. Names no records and it takes the most recently changed
    records of the kind the workflow runs on (`sample`, 5 by default), so an
    editor can show what a change would do without anyone choosing. JSON
    `{content, record_ids, sample}`, or a form with those (`record_ids`
    repeated) plus the files for each `files` input, given to every trial. A
    record it can't run on is answered with `problem`, not an error."""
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
    sampled = not body.record_ids
    if sampled:
        if not wf_def.record_schema:
            raise HTTPException(
                422, detail="Choose the kind of record it runs on to try it."
            )
        ids: list[str] = [
            str(r.id)
            for r in ctx.record_svc.recently_changed(wf_def.record_schema, body.sample)
        ]
    else:
        ids = body.record_ids
    trials: list[TrialOnRecord] = []
    try:
        input_data = (
            await _form_inputs(form, wf_def, ids[0] if ids else "", ctx)
            if form is not None
            else None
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
                )
            except (ValidationError, NotFoundError) as e:
                trials.append(
                    TrialOnRecord(
                        record_id=str(record.id),
                        name=record.natural_name,
                        problem=str(e),
                    )
                )
                continue
            trials.append(
                TrialOnRecord(
                    record_id=str(record.id),
                    name=record.natural_name,
                    result=WorkflowTrialResponse.model_validate(result.to_dict()),
                )
            )
    finally:
        ctx.rollback()
    return WorkflowTrialManyResponse(trials=trials, sampled=sampled)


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
        return TrialOnRecord(record_id=r.record_id, name=r.name, problem=r.problem)
    changes, more = clamp_changes(r.changes, r.more_changes, first=r.record_id)
    return TrialOnRecord(
        record_id=r.record_id,
        name=r.name,
        result=WorkflowTrialResponse(
            ok=r.ok,
            steps=clamp_steps(r.steps),
            changes=[TrialRecordChange.model_validate(c) for c in changes],
            more_changes=more,
            would_start=r.would_start,
            error=r.error,
            log=r.log[-MAX_LOG_CHARS:] if r.log else r.log,
        ),
    )


def _trial_answer(
    trial: HostTrial, workflow: str, shown: list[TrialOnRecord] | None = None
) -> HostedTrialResponse:
    rows = [_host_row(r) for r in trial.records]
    return HostedTrialResponse(
        id=trial.run.id,
        workflow=workflow,
        status=trial.run.status,
        error=trial.run.error,
        trials=[*(shown or []), *rows],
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
    sampled = not body.record_ids
    if sampled:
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
    if any(i.type == "files" for i in run_inputs(wf_def).values()):
        raise HTTPException(
            422, detail="This host can't take files with a trial; it needs none to try."
        )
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
        )
    )
    return HostedTrialResponse(
        id=run.id,
        workflow=wf_def.name,
        status=run.status,
        error=run.error,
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
            made = _hand_over(hosted, ctx, wf_def.name, chunk, {})
            first = first or made
            runs += 1
        else:
            jobs = ctx.job_svc.enqueue_many(wf_def, [uuid.UUID(i) for i in chunk])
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
                    "This host can't take files with a run; run it without them."
                )
            input_data = {k: str(v) for k, v in form.items() if k != "record_id"}
        else:
            input_data = await _form_inputs(form, wf_def, record_id, ctx)
    else:
        try:
            body = await request.json()
        except json.JSONDecodeError as e:
            raise HTTPException(422, detail=f"Invalid JSON body: {e}")
        record_id = body.get("record_id", "")
        if hosted is not None:
            given = body.get("inputs")
            input_data = given if isinstance(given, dict) else {}
        else:
            folders = _folder_choices(body.get("folders"), wf_def, ctx)
            if folders:
                input_data = {"__input__": folders}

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
