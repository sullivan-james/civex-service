from __future__ import annotations

import json
import logging
import shutil
import time
from collections import deque
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Callable

from civex.domain.dtos import ErrorEnvelope, StepExecution
from civex.domain.exceptions import (
    JobCancelled,
    StepExecutionError,
    StepContractError,
    StepTimeoutError,
)
from civex.workflows.workflow_context import StepResult, WorkflowContext
from civex.workflows.builtins import run_builtin
from civex.workflows.builtins.base import BuiltinStep
from civex.workflows.run_folder import new_run_dir
from civex.workflows import not_saved
from civex.workflows.conditions import (
    SKIPPED_OUTPUTS,
    condition_refs,
    evaluate_condition,
)
from civex.workflows.contract_validation import validate_workflow_contracts
from civex.workflows.definition import StepDef, WorkflowDef, effective_run, size_bytes
from civex.workflows import jobs as jobs_mod
from civex.workflows.artifacts import ARTIFACTS_FOLDER
from civex.workflows.may_change import ChangeGate
from civex.workflows.pending import APPLY_STEP, with_implicit_apply
from civex.workflows.progress import RUNS
from civex.workflows.step_flow import GIVEN_KEY, given_of
from civex.workflows import live

log = logging.getLogger(__name__)


def run_as_given(wf: Any, spec: Any, ctx: Any) -> Any:
    """The step's `run:` as it is run (`effective_run`), with the workflow
    folder's `requirements.txt` installed in its setup (`with_requirements`)."""
    from civex.domain.library import workflow_folder
    from civex.workflows.definition import REQUIREMENTS, with_requirements

    spec = effective_run(wf, spec)
    files = getattr(ctx, "workspace_files", None)
    name = getattr(ctx, "workflow_folder", None)
    if spec.image is None or spec.command is None or files is None or not name:
        return spec
    return with_requirements(spec, files().get(workflow_folder(name) + REQUIREMENTS))


def _build_dependency_graph(
    steps: list[StepDef], virtual_ids: set[str] | None = None
) -> dict[str, set[str]]:
    """step_id → set of real step_ids it depends on, derived from `inputs`
    and `if` references. Virtual ids (e.g. "__input__") may be referenced
    but carry no deps of their own and are excluded from the result.

    Raises ValueError on an unresolvable step reference. Shared by
    `topological_sort()` (execution order) and `run()` (CIVEX-132's
    `StepExecution.depends_on`) so both derive the same edges one way.
    """
    ids = {s.id for s in steps}
    known_ids = ids | (virtual_ids or set())

    deps: dict[str, set[str]] = {s.id: set() for s in steps}
    for step in steps:
        for ref in [*step.inputs.values(), *([step.for_each] if step.for_each else [])]:
            source_id = ref.split(".")[0]
            if source_id not in known_ids:
                raise ValueError(
                    f"Step '{step.id}' references unknown step '{source_id}'"
                )
            if source_id in ids:  # virtual ids carry no real deps
                deps[step.id].add(source_id)
        if step.if_ is not None:
            for source_id, _ in condition_refs(step.if_):
                if source_id not in known_ids:
                    raise ValueError(
                        f"Step '{step.id}' 'if' references unknown step '{source_id}'"
                    )
                if source_id in ids:
                    deps[step.id].add(source_id)
    # An Apply step stays where it is written: after every step above it, and
    # before every step below.
    for i, step in enumerate(steps):
        if step.plugin == APPLY_STEP:
            deps[step.id] |= {s.id for s in steps[:i]}
            for later in steps[i + 1 :]:
                deps[later.id].add(step.id)
    return deps


def topological_sort(
    steps: list[StepDef], virtual_ids: set[str] | None = None
) -> list[StepDef]:
    """Kahn's algorithm — returns steps in execution order.

    virtual_ids: step-like ids (e.g. "__input__") that may be referenced in inputs
                 but are not actual steps; they carry no deps and are never enqueued.

    Raises ValueError on an unresolvable step reference or a dependency cycle.
    Public (no leading underscore) so WorkflowService.validate() can reuse the
    same cycle check as a dry-run at save time (CIVEX-108), rather than only
    discovering a cycle when a trigger fires at run time.
    """
    by_id = {s.id: s for s in steps}
    deps = _build_dependency_graph(steps, virtual_ids)

    # Kahn's — mutates its own copy of the dependency sets
    deps = {sid: set(d) for sid, d in deps.items()}
    in_degree = {sid: len(d) for sid, d in deps.items()}
    queue = deque(sid for sid, d in in_degree.items() if d == 0)
    order: list[StepDef] = []

    while queue:
        sid = queue.popleft()
        order.append(by_id[sid])
        for other_id, other_deps in deps.items():
            if sid in other_deps:
                other_deps.discard(sid)
                in_degree[other_id] -= 1
                if in_degree[other_id] == 0:
                    queue.append(other_id)

    if len(order) != len(steps):
        raise ValueError("Workflow has a dependency cycle")
    return order


def _resolve_inputs(
    input_refs: dict[str, str],
    step_outputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    resolved = {}
    for input_name, ref in input_refs.items():
        parts = ref.split(".", 1)
        if len(parts) != 2:
            raise ValueError(f"Input reference '{ref}' must be 'step_id.output_name'")
        step_id, output_name = parts
        if step_id not in step_outputs:
            raise ValueError(f"Step '{step_id}' has not been executed yet")
        outputs = step_outputs[step_id]
        if output_name not in outputs:
            raise KeyError(f"Step '{step_id}' has no output '{output_name}'")
        resolved[input_name] = outputs[output_name]
    return resolved


def _is_from_field(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and "from_field" in value
        and set(value) <= {"from_field", "if_empty"}
    )


def resolve_from_fields(config: Any, ctx: WorkflowContext) -> Any:
    """`config` with every `{from_field: name}` (at any depth) replaced by the
    value of that field of the record the workflow runs on, as it is now (an
    earlier step may have just set it): any setting of any step may take its
    value from the record this way. A field with nothing in it is an error that
    says so, rather than a step silently given nothing."""
    if _is_from_field(config):
        name = config["from_field"]
        record = ctx.get_record(str(ctx.record.id))  # type: ignore[union-attr]  # a run is of a record
        value = record.data.get(name)
        if value is None or value == "":
            if config.get("if_empty") == "clear":
                return None
            raise ValueError(f"The field '{name}' is empty on this record.")
        return value
    if isinstance(config, dict):
        return {k: resolve_from_fields(v, ctx) for k, v in config.items()}
    if isinstance(config, list):
        return [resolve_from_fields(v, ctx) for v in config]
    return config


#: The input a step declares to be given what was chosen when the workflow was
#: run (the Files step): `__input__.<step id>` of the run's inputs.
RUN_CHOICE_INPUT = "provided"


def _json_safe(value: Any) -> Any:
    """Reduce a resolved input/output value to something a JSON column can
    store, for the per-step execution record (CIVEX-117).

    Plugin inputs/outputs aren't guaranteed JSON-safe -- `civex.files`
    hands back stored files, `civex.table` a pandas DataFrame -- so this
    summarizes what it can't represent instead of failing the whole job
    write over a value nobody needed byte-for-byte in a job record.
    """
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if hasattr(value, "columns") and hasattr(value, "shape"):  # pandas DataFrame
        return {"rows": value.shape[0], "columns": [str(c) for c in value.columns]}
    try:
        json.dumps(value)
        return value
    except TypeError:
        return repr(value)


def _assert_json_safe_outputs(
    step_id: str, plugin_id: str, outputs: dict[str, Any]
) -> None:
    """Enforce the cross-tier output contract on a step that just succeeded.

    A subprocess/container-tier step's outputs came off a JSON wire and so are
    serializable by construction. A BUILTIN step's didn't: only its declared
    `table`/`bytes` values are converted (the SDK's serve_loop),
    and anything else it returns would otherwise fail somewhere else entirely
    -- when the next step happens to be out-of-process, or when the job record
    is written -- rather than at the step that produced it.

    Deliberately a real `json.dumps` rather than an isinstance walk: the
    serializer is the thing that will actually have to do this later, so it is
    the only check that can't disagree with it.
    """
    try:
        json.dumps(outputs)
    except TypeError as e:
        raise StepContractError(
            f"step '{step_id}' ({plugin_id}) returned outputs that aren't "
            f"JSON-serializable: {e}"
        ) from e


def _validate_contracts(wf: WorkflowDef, plugins: Mapping[str, BuiltinStep]) -> None:
    """Re-check the workflow against its plugins' declared contracts before
    running a single step (CIVEX-142).

    A workflow validated at save time can still be wrong by the time it runs:
    a plugin it uses may have been edited since, and an edited plugin is
    re-described on discovery. Failing here means failing before any step has
    written anything, with the same message the author would have seen at
    save time -- rather than part-way through, with whatever half-finished
    record writes that leaves behind.
    """
    errors = validate_workflow_contracts(wf, plugins)
    if errors:
        raise ValueError(
            "Workflow no longer matches its plugins' declared contracts:\n"
            + "\n".join(e.message for e in errors)
        )


def _take_duplicates(ctx: Any) -> list[dict[str, Any]]:
    """The writes a uniqueness policy refused during the step just run (a
    context that doesn't track them, like a test double, has none)."""
    take = getattr(ctx, "take_duplicates", None)
    return take() if callable(take) else []


def run(
    wf: WorkflowDef,
    ctx: WorkflowContext,
    plugins: Mapping[str, BuiltinStep],
    initial_outputs: dict[str, dict[str, Any]] | None = None,
    default_timeout_seconds: float = 60.0,
    should_stop: Callable[[], bool] | None = None,
    only_step: str | None = None,
) -> list[dict[str, Any]]:
    """Runs `wf` to completion and returns its per-step execution records
    (CIVEX-117), in execution order, for the caller to persist on the job.

    On failure, the records for every step that ran (including the failing
    one) are attached to the raised exception as `.step_executions` --
    mirroring how `.envelope` is attached -- since the caller still wants
    that partial history for a job that didn't finish.

    `should_stop` is asked before each step; if it says yes the run ends with
    `JobCancelled` (carrying the steps that already ran). A step that is already
    running is not interrupted: it finishes, or hits its own timeout.

    `only_step` (a trial of one step): runs that step and what it needs, the
    needed steps named in `initial_outputs` (a step id's earlier outputs) being
    taken as already run; nothing after it runs.
    """
    from civex.workflows.step_folders import resolve_for_run

    # `uses:` steps become the `run:` steps they stand for, before anything
    # (segments, requests, a host's runner) looks at the steps.
    wf = with_implicit_apply(resolve_for_run(wf, ctx))
    job_id = getattr(ctx, "job_id", None)
    ctx.capabilities = wf.needs.capabilities
    if getattr(ctx, "gate", False) is None:
        # Every change the run saves is held to its `may_change`; a trial
        # refuses none, only notes what would be refused.
        ctx.gate = ChangeGate(
            wf.may_change, observe=getattr(ctx, "trial_scope", None) is not None
        )
    # One folder for the whole run: files plugins ask for and values too
    # large to send inline are kept here, so a later step can read what an
    # earlier one wrote; removed when the run ends, however it ends.
    made: Path | None = None
    if getattr(ctx, "run_dir", None) is None:
        made = ctx.run_dir = new_run_dir()
    try:
        return _run(
            wf,
            ctx,
            plugins,
            initial_outputs,
            default_timeout_seconds,
            should_stop,
            job_id,
            only_step,
        )
    finally:
        if job_id is not None:
            RUNS.finished(job_id)
        _keep_artifacts(ctx)
        if made is not None:
            shutil.rmtree(made, ignore_errors=True)
            ctx.run_dir = None


def _given(step: StepDef, ctx: WorkflowContext) -> dict[str, Any]:
    """What the run hands `step`, for its page (`step_flow.given_of`): Save to
    record the changes earlier steps proposed (taken before it saves them), any
    other step its records as it sees them; never a reason for a run to fail."""
    try:
        if step.plugin == APPLY_STEP:
            return given_of(proposals=list(ctx.pending.proposals), refs=step.inputs)
        records = ctx.pending.overlay(
            ctx.batch or ([ctx.record] if ctx.record is not None else [])
        )
        return given_of(
            records,
            files=step.run.files if step.run is not None else None,
            staged=step.run is not None,
            refs=step.inputs,
        )
    except Exception:
        log.debug("  [%s] what it was given is not kept", step.id, exc_info=True)
        return {}


def _with_given(inputs: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    """A step's recorded inputs: its `inputs:` and what the run handed it."""
    safe = _json_safe(inputs)
    return {**safe, GIVEN_KEY: _json_safe(given)} if given else safe


def _kept(step_executions: list[dict[str, Any]], execution: StepExecution) -> None:
    """Record how a step ended, and tell a test being watched."""
    step_executions.append(execution.to_dict())
    live.say(
        execution.step_id,
        {"success": "done"}.get(execution.status, execution.status),
        execution.duration_seconds,
    )


def _started(job_id: str | None, wf: WorkflowDef, step: StepDef) -> None:
    if job_id is not None:
        RUNS.step_started(job_id, wf.name, step.id, step.plugin)
    live.say(step.id, "running")


def _keep_artifacts(ctx: WorkflowContext) -> None:
    """Hand the run's artifacts to the host's keeper; a failure to keep them is a
    log line, not the run's failure."""
    keep = getattr(ctx, "keep_artifacts", None)
    run_dir = getattr(ctx, "run_dir", None)
    store = (run_dir / ARTIFACTS_FOLDER) if run_dir is not None else None
    if keep is None or store is None or not store.is_dir():
        return
    try:
        if any(store.iterdir()):
            keep(store)
    except Exception:  # noqa: BLE001 - whatever the keeper hit
        log.exception("could not keep the run's artifacts")


#: The most rows of a table a `for_each` gathers from all its items.
MAX_GATHERED_ROWS = 10_000

#: How many records' resolved context/lookups a program step's output keeps.
_RESOLVED_SHOWN = 50


def runner_for(ctx: WorkflowContext) -> Any:
    """Who runs the program steps of this run: what the context carries, else
    the project's `step_runner`, else this machine's."""
    runner = ctx.step_runner or getattr(ctx._app_ctx.project, "step_runner", None)
    if runner is None and ctx.place == "server":
        raise StepExecutionError(
            "This host supplied no step runner, so program steps can't run here "
            "(to try the workflow on this device, change `runs_on` to device)."
        )
    if runner is None:
        from civex.workflows.step_runner import LocalStepRunner

        runner = LocalStepRunner(ctx._app_ctx.config.civex_dir)
    return runner


def _has_from_field(value: Any) -> bool:
    if _is_from_field(value):
        return True
    if isinstance(value, dict):
        return any(_has_from_field(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_from_field(v) for v in value)
    return False


def _program_call(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    inputs: dict[str, Any],
    timeout: float,
) -> tuple[Any, list[Any], dict[str, Any]]:
    """What `execute_step` takes for the program `step`: its spec as it is run
    (the workflow's `image` for a step that names none, its `env` first and the
    step's own over it), the run's records (the whole batch of a batch run), and
    the rest of its arguments."""
    records = ctx.pending.overlay(
        ctx.batch or ([ctx.record] if ctx.record is not None else [])
    )
    spec = step.run
    assert spec is not None
    spec = run_as_given(wf, spec, ctx)
    if ctx.batch and _has_from_field(spec.params):
        # `{from_field: x}` is one record's field; a batch has many.
        raise ValueError(
            f"step '{step.id}': `from_field` in params needs one record, and this "
            f"run holds {len(ctx.batch)}. Use `context:` or read the field in the step."
        )
    return (
        spec,
        records,
        dict(
            workflow=wf.name,
            step=step.id,
            params=resolve_from_fields(spec.params, ctx),
            inputs=inputs,
            network=wf.needs.network,
            resources=wf.needs.resources.model_dump(exclude_none=True),
            timeout=timeout,
            scratch_bytes=(
                size_bytes(wf.needs.resources.scratch)
                if wf.needs.resources.scratch
                else None
            ),
        ),
    )


def _where(error: str, lines: list[str]) -> str:
    """ " (clean.py line 12)" when what a failed step printed names the file and
    line it stopped at, else nothing."""
    from civex.workflows.failure_place import places_in

    places = places_in(f"{error}\n" + "\n".join(lines))
    return f" ({places[-1][0]} line {places[-1][1]})" if places else ""


def _program_result(step: StepDef, changes: Any) -> StepResult:
    """What a program step's `changes` come to for the steps after it."""
    undelivered = _undelivered(step, changes)
    if undelivered:
        raise StepExecutionError(undelivered, kind="output_missing")
    for line in changes.log:
        log.info("  [%s] %s", step.id, line)
    return StepResult(
        outputs={
            **changes.outputs,
            **changes.tables,
            **changes.counts(),
            "log": changes.log,
            "warnings": changes.warnings,
            **({"undeclared": changes.undeclared} if changes.undeclared else {}),
            **({"updates": changes.updates} if changes.updates else {}),
            # What the records were given (context, lookups); a long batch
            # shows its first records.
            "resolved": dict(list(changes.resolved.items())[:_RESOLVED_SHOWN]),
        },
        logs=changes.log,
    )


def _run_program_step(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    inputs: dict[str, Any],
    timeout: float,
    step_outputs: dict[str, dict[str, Any]],
) -> StepResult:
    """A step that is a program (`StepDef.run`): through the `StepRunner`, over
    the run's records, its changes applied."""
    from civex.workflows.step_contract import execute_step

    spec, records, kw = _program_call(wf, step, ctx, inputs, timeout)
    return _program_result(
        step, execute_step(ctx, runner_for(ctx), spec, records, item=None, **kw)
    )


def _item_outcomes(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    inputs: dict[str, Any],
    timeout: float,
    items: list[Any],
) -> Iterator[tuple[int, StepResult | Exception]]:
    """`_run_program_step` for each item, in item order: with the processes
    running side by side (up to `workflows.item_parallel`) when the runner can
    be given several at once and the step needs no live lookups on the run's
    session, else one at a time. A step that failed is the error, not raised."""
    from civex.workflows import step_find
    from civex.workflows.step_contract import execute_items, execute_step

    spec, records, kw = _program_call(wf, step, ctx, inputs, timeout)
    runner = runner_for(ctx)
    parallel = min(len(items), ctx._app_ctx.config.workflows.item_parallel)
    if parallel > 1 and not step_find.find_allowed(ctx):
        for n, got in execute_items(
            ctx, runner, spec, records, items, parallel=parallel, **kw
        ):
            yield n, (got if isinstance(got, Exception) else _result_of(step, got))
        return
    for n, value in enumerate(items):
        try:
            changes = execute_step(
                ctx,
                runner,
                spec,
                records,
                item={"value": value, "index": n, "count": len(items)},
                **kw,
            )
            yield n, _program_result(step, changes)
        except (StepExecutionError, StepContractError) as e:
            yield n, e


def _with_input_defaults(
    wf: WorkflowDef, given: dict[str, dict[str, Any]] | None
) -> dict[str, dict[str, Any]] | None:
    """The run's inputs with each declared `value` input nobody gave set to its
    `default`, so a workflow asks only for what differs from its set-up."""
    defaults = {
        name: spec.default
        for name, spec in (wf.inputs or {}).items()
        if spec.type == "value" and spec.default is not None
    }
    if not defaults:
        return given
    have = dict((given or {}).get("__input__") or {})
    merged = {**defaults, **{k: v for k, v in have.items() if v is not None}}
    return {**(given or {}), "__input__": merged}


def _with_skip_warning(outputs: dict[str, Any]) -> dict[str, Any]:
    """A step that skipped rows is never a silent success: its outputs gain a
    warning naming how many and why, once per reason ("8 files not saved: no
    name matched `...` · e.g. a.wav (and 7 more)")."""
    message = not_saved.summary(outputs)
    if message is None:
        return outputs
    note = {"level": "warn", "message": message}
    return {**outputs, "warnings": [*(outputs.get("warnings") or []), note]}


def _with_nothing_saved(step_executions: list[dict[str, Any]]) -> None:
    """A run whose saving steps were given something and saved none of it is
    not a plain success: when no step said so already, the last saving step
    gains a warning saying nothing was saved."""
    nothing = not_saved.saved_nothing(step_executions)
    if nothing is None or any(
        (x.get("outputs") or {}).get("warnings") for x in step_executions
    ):
        return
    n = nothing["given"]
    things = f"{n:,} file{'' if n == 1 else 's'}"
    message = (
        f"Nothing was saved: none of the {things} is of a type these steps take"
        if nothing["passed_over"]
        else "Nothing was saved"
    )
    last = next(
        x for x in reversed(step_executions) if not_saved.is_saving(x.get("outputs"))
    )
    outputs = dict(last.get("outputs") or {})
    outputs["warnings"] = [
        *(outputs.get("warnings") or []),
        {"level": "warn", "message": message},
    ]
    last["outputs"] = outputs


def _result_of(step: StepDef, changes: Any) -> StepResult | Exception:
    try:
        return _program_result(step, changes)
    except (StepExecutionError, StepContractError) as e:
        return e


def _undelivered(step: StepDef, changes: Any) -> str | None:
    """The message for a step that declared `outputs:` and left one out, or None."""
    assert step.run is not None
    for name in step.run.outputs:
        if name not in changes.outputs and name not in changes.tables:
            return (
                f"step '{step.id}' declares output '{name}' (`outputs:`) but "
                f"left nothing for it: write `$CIVEX_OUT/{name}` (a value), "
                f"`$CIVEX_OUT/{name}.csv` (a table) or files in `$CIVEX_OUT/{name}/`"
            )
    return None


def _run_for_each(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    inputs: dict[str, Any],
    timeout: float,
    step_outputs: dict[str, dict[str, Any]],
) -> StepResult:
    """A `for_each` step: `_run_program_step` once per item of the output it
    names, one item at a time. An item that fails is a `fail` warning on the
    step (the others go on); every item failing fails the step. What the items
    gave is gathered for later steps: a text output becomes the list of each
    item's (null where it failed), tables are joined row after row, counts add."""
    from civex.workflows.io_convert import table_rows, to_wire_form
    from civex.workflows.items import ItemsError, items_of

    assert step.for_each is not None
    source, _, name = step.for_each.partition(".")
    if source not in step_outputs or name not in step_outputs[source]:
        raise ValueError(
            f"step '{step.id}': `for_each` finds no output '{step.for_each}'"
        )
    try:
        items = items_of(step_outputs[source][name], step.for_each)
    except ItemsError as e:
        raise StepExecutionError(f"step '{step.id}': {e}", kind="for_each") from e
    gathered: dict[str, list[Any]] = {}
    rows: dict[str, list[Any]] = {}
    counts: dict[str, int] = {}
    lines: list[str] = []
    warnings: list[dict[str, Any]] = []
    failed = 0
    last: Exception | None = None
    for n, outcome in _item_outcomes(wf, step, ctx, inputs, timeout, items):
        if isinstance(outcome, Exception):
            failed += 1
            last = outcome
            warnings.append(
                {"level": "fail", "message": f"item {n + 1} of {len(items)}: {outcome}"}
            )
            for k in gathered:
                gathered[k].append(None)
            continue
        got = outcome.outputs
        for k, v in got.items():
            if k in ("log", "warnings", "resolved"):
                continue
            if k in ("records_set", "records_created", "records_deleted", "files"):
                counts[k] = counts.get(k, 0) + int(v or 0)
            elif (r := table_rows(v)) is not None:
                rows.setdefault(k, []).extend(
                    r[: MAX_GATHERED_ROWS - len(rows.get(k, []))]
                )
            else:
                gathered.setdefault(k, [None] * n).append(v)
        for k in gathered:  # a name this item left out
            if len(gathered[k]) <= n:
                gathered[k].append(None)
        lines += [f"[{n + 1}/{len(items)}] {x}" for x in got.get("log") or []]
        warnings += got.get("warnings") or []
    if items and failed == len(items) and last is not None:
        raise last
    return StepResult(
        outputs={
            **gathered,
            **{
                k: to_wire_form("table", v, getattr(ctx, "run_dir", None))
                for k, v in rows.items()
            },
            **counts,
            "items": len(items),
            "items_failed": failed,
            "log": lines,
            "warnings": warnings,
            "resolved": {},
        },
        logs=lines,
    )


def _out_of_time(
    step: StepDef, budget: int, step_executions: list[dict[str, Any]]
) -> StepTimeoutError:
    e = StepTimeoutError(
        f"The workflow used its {budget} s time budget before step '{step.id}'."
    )
    e.envelope = ErrorEnvelope.from_exception(e, step=step.id)  # type: ignore[attr-defined]
    e.step_executions = step_executions  # type: ignore[attr-defined]
    return e


def _image_note(step: Any, env: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The warning for a step that names an `image` but ran without it."""
    from civex.workflows.step_environment import missing_image_warning

    image = getattr(getattr(step, "run", None), "image", None)
    note = missing_image_warning(image, env)
    return [note] if note else []


def _log_printed(step_id: str, lines: Any) -> None:
    """What a failed step printed, into the run's log before why it failed: a
    runner's answer for the step (`log`), or the same on the error a runner
    raised for it (a runner that keeps the step's output may set `log`)."""
    if not isinstance(lines, (list, tuple)):
        return
    for line in lines[-_MAX_FAILED_LINES:]:
        log.info("  [%s] %s", step_id, line)


#: The most of a failed step's printed lines that go into the run's log.
_MAX_FAILED_LINES = 200


def _failed_outputs(
    e: Exception,
    log_lines: list[str] | None = None,
    warnings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """What a step that failed under `continue-on-error` leaves for the steps after it."""
    return {
        "records_set": 0,
        "records_created": 0,
        "records_deleted": 0,
        "files": 0,
        "log": log_lines or [],
        "warnings": warnings or [],
        "resolved": {},
        "ok": False,
        "error": str(e),
    }


def _needed_for(
    only: str,
    order: list[StepDef],
    deps: dict[str, set[str]],
    have: dict[str, dict[str, Any]],
) -> list[StepDef]:
    """`order` cut to step `only` and the steps before it that it needs and
    `have` holds no outputs for."""
    if only not in deps:
        raise ValueError(f"no step '{only}' to run")
    needed: set[str] = set()
    todo = [only]
    while todo:
        sid = todo.pop()
        if sid in needed or (sid != only and sid in have):
            continue
        needed.add(sid)
        todo += deps.get(sid, ())
    return [s for s in order if s.id in needed]


def _run_segment(
    wf: WorkflowDef,
    seg: list[StepDef],
    ctx: WorkflowContext,
    step_outputs: dict[str, dict[str, Any]],
    dependency_graph: dict[str, set[str]],
    default_timeout_seconds: float,
    wf_start: float,
    step_executions: list[dict[str, Any]],
    job_id: str | None,
) -> None:
    """The steps of one segment (`workflows.jobs`) through the runner's `run_job`:
    one sandbox, one workspace, the steps in order. Records each step like the
    per-step loop does, and stops the run at the first step that failed unless it
    says `continue-on-error`."""
    from civex.workflows.step_contract import StepChanges, execute_step

    live: list[StepDef] = []
    for step in seg:
        if step.if_ is not None and not evaluate_condition(step.if_, step_outputs):
            log.info("  [%s] skipped: its condition was not met", step.id)
            step_outputs[step.id] = SKIPPED_OUTPUTS
            _kept(
                step_executions,
                StepExecution(
                    step_id=step.id,
                    plugin=step.plugin,
                    status="skipped",
                    inputs={},
                    outputs=None,
                    duration_seconds=0.0,
                    depends_on=sorted(dependency_graph[step.id]),
                ),
            )
        else:
            live.append(step)
    if not live:
        return
    lead = live[0]
    t0 = time.perf_counter()
    _started(job_id, wf, lead)
    budget = wf.needs.resources.timeout
    left = None
    if budget is not None:
        left = budget - (time.perf_counter() - wf_start)
        if left <= 0:
            raise _out_of_time(lead, budget, step_executions)
    inputs: dict[str, Any] = {}
    taken: dict[str, dict[str, Any]] = {}
    try:
        records = ctx.pending.overlay(
            ctx.batch or ([ctx.record] if ctx.record is not None else [])
        )
        job_steps: list[jobs_mod.JobStep] = []
        for n, step in enumerate(live):
            assert step.run is not None
            spec = run_as_given(wf, step.run, ctx)
            timeout = (
                step.timeout if step.timeout is not None else default_timeout_seconds
            )
            if left is not None:
                timeout = min(timeout, left)
            step_inputs = _resolve_inputs(step.inputs, step_outputs)
            taken[step.id] = _with_given(step_inputs, _given(step, ctx))
            job_steps.append(
                jobs_mod.JobStep(
                    id=step.id,
                    spec=spec.model_dump(),
                    timeout=float(timeout),
                    continue_on_error=spec.continue_on_error,
                    params=resolve_from_fields(spec.params, ctx),
                    inputs=_json_safe(step_inputs),
                    out=jobs_mod.out_name(n),
                )
            )
        total = sum(js.timeout for js in job_steps)
        if left is not None:
            total = min(total, left)
        lead_spec = run_as_given(wf, lead.run, ctx)  # type: ignore[arg-type]
        adapter = jobs_mod.JobRunner(
            runner_for(ctx), job_steps, lead_spec.image, wf.cache, ctx, records
        )
        staged = execute_step(
            ctx,
            adapter,
            lead_spec,
            records,
            workflow=wf.name,
            step=lead.id,
            params=job_steps[0].params or {},
            inputs=inputs,
            network=wf.needs.network,
            resources=wf.needs.resources.model_dump(exclude_none=True),
            timeout=total,
            scratch_bytes=(
                size_bytes(wf.needs.resources.scratch)
                if wf.needs.resources.scratch
                else None
            ),
        )
    except Exception as e:
        e.envelope = ErrorEnvelope.from_exception(e, step=lead.id)  # type: ignore[attr-defined]
        _log_printed(lead.id, getattr(e, "log", None))
        log.error("  [%s] ✗ %s: %s", lead.id, type(e).__name__, e)
        _kept(
            step_executions,
            StepExecution(
                step_id=lead.id,
                plugin=lead.plugin,
                status="failed",
                inputs=taken.get(lead.id) or _json_safe(inputs),
                outputs=None,
                duration_seconds=time.perf_counter() - t0,
                error=str(e),
                depends_on=sorted(dependency_graph[lead.id]),
            ),
        )
        e.step_executions = step_executions  # type: ignore[attr-defined]
        raise
    # What the runner says of each step: absent for steps it never reached.
    answered = {
        r.get("id"): r
        for r in ((adapter.result or {}).get("steps") or [])
        if isinstance(r, dict)
    }
    for step in live:
        r = answered.get(step.id)
        if r is None and adapter.result is not None:
            break  # a step before it failed: this one did not run
        if step is not lead:
            _started(job_id, wf, step)
        lines = [str(x) for x in (r or {}).get("log") or []]
        took = float((r or {}).get("seconds") or 0.0)
        failed = r is not None and r.get("status") != "success"
        tolerated = (
            step.run is not None
            and step.run.continue_on_error
            and not (r or {}).get("fatal")
        )
        if failed:
            err = str((r or {}).get("error") or "the step failed")
            exc = StepExecutionError(f"step '{step.id}': {err}")
            exc.envelope = ErrorEnvelope.from_exception(exc, step=step.id)  # type: ignore[attr-defined]
            _log_printed(step.id, lines)
            log.error("  [%s] ✗ %s%s", step.id, err, _where(err, lines))
            env = (r or {}).get("environment") or {}
            notes = [
                *((r or {}).get("warnings") or []),
                *_image_note(step, env),
            ]
            outputs = _failed_outputs(exc, lines, notes)
            if env:
                outputs["environment"] = env
            outputs["exit_code"] = (r or {}).get("exit_code")
            step_outputs[step.id] = outputs
            _kept(
                step_executions,
                StepExecution(
                    step_id=step.id,
                    plugin=step.plugin,
                    status="failed",
                    inputs=taken.get(step.id, {}),
                    outputs=(
                        _json_safe(outputs)
                        if tolerated
                        else (
                            {
                                k: v
                                for k, v in (
                                    ("warnings", notes),
                                    ("log", lines),
                                    ("environment", env),
                                )
                                if v
                            }
                            or None
                        )
                    ),
                    duration_seconds=took,
                    error=err,
                    depends_on=sorted(dependency_graph[step.id]),
                ),
            )
            if tolerated:
                continue
            exc.step_executions = step_executions  # type: ignore[attr-defined]
            raise exc
        for line in lines:
            log.info("  [%s] %s", step.id, line)
        changes = adapter.applied.get(step.id, StepChanges())
        undelivered = _undelivered(step, changes)
        if undelivered:
            exc = StepExecutionError(undelivered, kind="output_missing")
            exc.envelope = ErrorEnvelope.from_exception(exc, step=step.id)  # type: ignore[attr-defined]
            _kept(
                step_executions,
                StepExecution(
                    step_id=step.id,
                    plugin=step.plugin,
                    status="failed",
                    inputs=taken.get(step.id, {}),
                    outputs=None,
                    duration_seconds=took,
                    error=undelivered,
                    depends_on=sorted(dependency_graph[step.id]),
                ),
            )
            exc.step_executions = step_executions  # type: ignore[attr-defined]
            raise exc
        # What the step gave in `$CIVEX_OUT` is read by later steps as
        # `<step>.<name>` (`if:`, `inputs:`), beside the keys every step has.
        env_said = (r or {}).get("environment")
        outputs = {
            **changes.outputs,
            **changes.tables,
            **changes.counts(),
            **({"undeclared": changes.undeclared} if changes.undeclared else {}),
            **({"updates": changes.updates} if changes.updates else {}),
            "log": lines,
            # (`staged` holds only what staging noted, such as a record a lookup
            # skipped: the steps' own notes come back in `r`.)
            "warnings": [
                *((staged.warnings if step is lead else None) or []),
                *((r or {}).get("warnings") or []),
                *_image_note(step, env_said),
            ],
            "resolved": {},
            **({"environment": env_said} if env_said else {}),
        }
        step_outputs[step.id] = outputs
        log.info("  [%s] ✓ %.3fs", step.id, took)
        _kept(
            step_executions,
            StepExecution(
                step_id=step.id,
                plugin=step.plugin,
                status="success",
                inputs=taken.get(step.id, {}),
                outputs=_json_safe(outputs),
                duration_seconds=took,
                depends_on=sorted(dependency_graph[step.id]),
            ),
        )


def _run(
    wf: WorkflowDef,
    ctx: WorkflowContext,
    plugins: Mapping[str, BuiltinStep],
    initial_outputs: dict[str, dict[str, Any]] | None,
    default_timeout_seconds: float,
    should_stop: Callable[[], bool] | None,
    job_id: str | None,
    only_step: str | None = None,
) -> list[dict[str, Any]]:
    _validate_contracts(wf, plugins)
    initial_outputs = _with_input_defaults(wf, initial_outputs)
    virtual_ids = {*(initial_outputs or {}), "__record__"}
    order = topological_sort(wf.steps, virtual_ids=virtual_ids)
    dependency_graph = _build_dependency_graph(wf.steps, virtual_ids=virtual_ids)
    if only_step is not None:
        order = _needed_for(only_step, order, dependency_graph, initial_outputs or {})
    log.debug("Execution order: %s", [s.id for s in order])
    watched = live.current()
    if watched is not None:
        watched.plan([s.id for s in order if s.plugin != APPLY_STEP])
    step_outputs: dict[str, dict[str, Any]] = dict(initial_outputs or {})
    # `__record__.<field>`: the record's own fields (and files) as step inputs.
    step_outputs["__record__"] = dict(getattr(ctx.record, "data", None) or {})
    # Steps that share a sandbox (`workflows.jobs`): run together, from their
    # first step, when the host's runner can run a job.
    job_segments = {
        seg[0].id: seg for seg in jobs_mod.segments(wf, order, dependency_graph)
    }
    in_segment = {st.id for seg in job_segments.values() for st in seg}
    jobs_on: bool | None = (
        None  # decided at the first segment: does the runner run jobs?
    )
    done_ids: set[str] = set()

    log.debug(
        "▶ workflow '%s' | record %s | %d step(s)",
        wf.name,
        str(ctx.record.id)[:8] if ctx.record else "-",
        len(order),
    )
    wf_start = time.perf_counter()
    step_executions: list[dict[str, Any]] = []

    for step in order:
        if should_stop is not None and should_stop():
            cancelled = JobCancelled(f"Stopped before step '{step.id}'.")
            cancelled.step_executions = step_executions  # type: ignore[attr-defined]
            raise cancelled
        if step.id in done_ids:
            continue  # run with its segment
        if step.id in in_segment:
            if jobs_on is None:
                jobs_on = hasattr(runner_for(ctx), "run_job")
            if jobs_on and step.id in job_segments:
                _run_segment(
                    wf,
                    job_segments[step.id],
                    ctx,
                    step_outputs,
                    dependency_graph,
                    default_timeout_seconds,
                    wf_start,
                    step_executions,
                    job_id,
                )
                done_ids.update(st.id for st in job_segments[step.id])
                continue
        if step.plugin == APPLY_STEP:
            # Not a step: where the changes proposed so far are saved (before a
            # step that reads them back, and at the end).
            t = time.perf_counter()
            try:
                ctx.pending.apply(ctx)
            except Exception as e:
                e.step_executions = step_executions  # type: ignore[attr-defined]
                raise
            for line in ctx.pending.said:
                log.info("  [saving] %s", line)
            ctx.pending.said = []
            ctx.saving_seconds += time.perf_counter() - t
            step_outputs[step.id] = {}
            continue
        registration = plugins.get(step.plugin) if step.run is None else None
        if registration is None and step.run is None:
            raise ValueError(f"Unknown plugin '{step.plugin}'")

        if step.if_ is not None and not evaluate_condition(step.if_, step_outputs):
            log.info("  [%s] skipped: its condition was not met", step.id)
            step_outputs[step.id] = SKIPPED_OUTPUTS
            _kept(
                step_executions,
                StepExecution(
                    step_id=step.id,
                    plugin=step.plugin,
                    status="skipped",
                    inputs={},
                    outputs=None,
                    duration_seconds=0.0,
                    depends_on=sorted(dependency_graph[step.id]),
                ),
            )
            continue

        log.debug("  [%s] → %s", step.id, step.plugin)
        _started(job_id, wf, step)
        t = time.perf_counter()
        timeout = step.timeout if step.timeout is not None else default_timeout_seconds
        budget = wf.needs.resources.timeout
        if budget is not None:
            # `needs.resources.timeout` is the whole run's wall-clock budget:
            # no step gets more than what is left of it.
            left = budget - (time.perf_counter() - wf_start)
            if left <= 0:
                raise _out_of_time(step, budget, step_executions)
            timeout = min(timeout, left)
        inputs: dict[str, Any] = {}
        given: dict[str, Any] = {}
        try:
            inputs = _resolve_inputs(step.inputs, step_outputs)
            given = _given(step, ctx)
            if step.run is not None:
                run_it = _run_for_each if step.for_each else _run_program_step
                result = run_it(wf, step, ctx, inputs, timeout, step_outputs)
                _assert_json_safe_outputs(step.id, step.plugin, result.outputs)
                step_outputs[step.id] = result.outputs
                log.info("  [%s] ✓ %.3fs", step.id, time.perf_counter() - t)
                _kept(
                    step_executions,
                    StepExecution(
                        step_id=step.id,
                        plugin=step.plugin,
                        status="success",
                        inputs=_with_given(inputs, given),
                        outputs=_json_safe(result.outputs),
                        duration_seconds=time.perf_counter() - t,
                        depends_on=sorted(dependency_graph[step.id]),
                    ),
                )
                continue
            assert registration is not None
            config = registration.config_model(**resolve_from_fields(step.config, ctx))
            # Only the run itself says what a Files step reads: never another
            # step's output or a record's field.
            inputs.pop(RUN_CHOICE_INPUT, None)
            chosen = step_outputs.get("__input__", {}).get(step.id)
            if chosen is not None and any(
                spec.name == RUN_CHOICE_INPUT for spec in registration.inputs or []
            ):
                inputs[RUN_CHOICE_INPUT] = chosen
            result = StepResult(outputs=run_builtin(registration, inputs, config, ctx))
            refused = _take_duplicates(ctx)
            if refused:
                # A step that skips a row a uniqueness policy refused and
                # carries on must still say which records it collided with.
                result.outputs = {**result.outputs, "duplicates": refused}
            _assert_json_safe_outputs(step.id, step.plugin, result.outputs)
            result.outputs = _with_skip_warning(result.outputs)
        except Exception as e:
            _take_duplicates(ctx)
            # Attach the step id and re-raise unchanged. The exception keeps
            # its own type and kind -- this is the one place that knows which
            # step was running, and a job error that doesn't name the failing
            # step is close to useless in a multi-step workflow (CIVEX-143).
            e.envelope = ErrorEnvelope.from_exception(e, step=step.id)  # type: ignore[attr-defined]
            _log_printed(step.id, getattr(e, "log", None))
            log.error(
                "  [%s] ✗ %s (%s): %s",
                step.id,
                type(e).__name__,
                e.envelope.kind,  # type: ignore[attr-defined]
                e,
            )
            if (
                step.run is not None
                and step.run.continue_on_error
                and isinstance(e, StepExecutionError)
            ):
                # `continue-on-error`: reported as failed, the run goes on.
                step_outputs[step.id] = _failed_outputs(
                    e, warnings=getattr(e, "warnings", None)
                )
                _kept(
                    step_executions,
                    StepExecution(
                        step_id=step.id,
                        plugin=step.plugin,
                        status="failed",
                        inputs=_with_given(inputs, given),
                        outputs=_json_safe(step_outputs[step.id]),
                        duration_seconds=time.perf_counter() - t,
                        error=str(e),
                        depends_on=sorted(dependency_graph[step.id]),
                    ),
                )
                continue
            _kept(
                step_executions,
                StepExecution(
                    step_id=step.id,
                    plugin=step.plugin,
                    status="failed",
                    inputs=_with_given(inputs, given),
                    outputs=(
                        {"warnings": e.warnings}  # type: ignore[attr-defined]
                        if getattr(e, "warnings", None)
                        else None
                    ),
                    duration_seconds=time.perf_counter() - t,
                    error=str(e),
                    depends_on=sorted(dependency_graph[step.id]),
                ),
            )
            # The caller has no other way to see how far a failed run got --
            # mirrors `.envelope` just above.
            e.step_executions = step_executions  # type: ignore[attr-defined]
            raise
        step_outputs[step.id] = result.outputs
        log.info("  [%s] ✓ %.3fs", step.id, time.perf_counter() - t)
        _kept(
            step_executions,
            StepExecution(
                step_id=step.id,
                plugin=step.plugin,
                status="success",
                inputs=_with_given(inputs, given),
                outputs=_json_safe(result.outputs),
                duration_seconds=time.perf_counter() - t,
                depends_on=sorted(dependency_graph[step.id]),
            ),
        )

    # Nothing is committed here: whoever ran the workflow keeps its writes
    # with the run's outcome, or drops them all if it failed
    # (`AppContext.all_or_nothing`).
    _with_nothing_saved(step_executions)
    log.debug("✓ done (%.3fs total)", time.perf_counter() - wf_start)
    return step_executions
