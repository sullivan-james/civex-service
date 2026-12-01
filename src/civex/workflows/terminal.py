"""A shell inside a commands step: the same staging and sandbox a real run uses.

`stage` stages the step exactly as `execute_step` would and stops there: a host that
gives the person a shell in a sandbox of its own (`features.HOSTED_TERMINAL`) takes
the staged folder and request from it. `prepare` goes on to the local shell. Staging the step exactly as `execute_step` would (the step's `$CIVEX_IN`
from what the last Try kept for the steps before it, the record's files, the
workflow's files as the workspace) by driving `step_contract._propose_step_gen`
to its first request, then asks the runner for the step's own shell (its image
under Docker, else bash on this machine: `LocalStepRunner.terminal_plan`, which
builds the sandbox through the same `_shell_plan` a run does). Nothing here runs
the step's commands.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from civex.domain.exceptions import NotFoundError, ValidationError

IDLE_SECONDS = 15 * 60  # without a keystroke, a session ends


@dataclass
class Staged:
    """A commands step staged for a shell: what a real run would be given."""

    #: The step's spec (`StepSpec`), its request and its folder (`in/`, `gets/`,
    #: the workspace files: what is shipped to wherever the shell runs).
    spec: Any
    request: dict[str, Any]
    root: Path
    #: Remove everything staged for the session.
    cleanup: Callable[[], None]
    #: The project's step runner (`executor.runner_for`).
    runner: Any = None


@dataclass
class Opened:
    argv: list[str]
    env: dict[str, str]
    cwd: str | None
    #: Remove everything staged for the session.
    cleanup: Callable[[], None]


def stage(
    ctx: Any,
    content: str,
    step_id: str,
    record_id: str | None,
    scripts: dict[str, str],
    values: dict[str, Any] | None = None,
) -> Staged:
    """The staged step `step_id` of the workflow `content` on a record (the one
    given, else the one changed last), started with `values` (the `value` inputs
    as a test gives them; blanks take their defaults). A step that gets what an
    earlier step gave needs a Try first, with the same values (`trial_cache`, in
    the project's `trial_cache_dir` when it has one, so any process that
    answered the Try will do). Nothing is run."""
    from civex.workflows import executor, trial_cache
    from civex.workflows.definition import given_values
    from civex.workflows.run_folder import new_run_dir
    from civex.workflows.step_contract import _propose_step_gen
    from civex.workflows.step_folders import resolve_for_run
    from civex.workflows.workflow_context import WorkflowContext

    wf = ctx.workflow_svc.check(content)
    if record_id:
        record = ctx.record_svc.get(record_id)
    else:
        if not wf.record_schema:
            raise ValidationError("Choose the kind of record it runs on first.")
        found = ctx.record_svc.recently_changed(wf.record_schema, 1)
        if not found:
            raise NotFoundError("There is no record to open the step on.")
        record = found[0]
    dataset = ctx.dataset_svc._datasets.get_by_id(record.dataset_id)
    wf_ctx = WorkflowContext(
        record=record,
        dataset=dataset,
        _app_ctx=ctx,
        workflow_name=wf.name,
        script_overrides=dict(scripts),
        place=wf.runs_on,
    )
    wf = resolve_for_run(wf, wf_ctx)
    step = next((s for s in wf.steps if s.id == step_id), None)
    if step is None or step.run is None:
        raise ValidationError("Only a step that runs commands has a terminal.")

    try:
        checked = given_values(wf, values)
    except ValueError as e:
        raise ValidationError(str(e)) from e
    fps = trial_cache.fingerprints(wf, record, scripts, checked)
    kept = trial_cache.seed(
        (wf.name, str(record.id)),
        wf,
        fps,
        step_id,
        getattr(ctx.project, "trial_cache_dir", None),
    )
    outputs: dict[str, dict[str, Any]] = {
        **kept,
        "__record__": dict(record.data),
    }
    started = executor._with_input_defaults(
        wf, {"__input__": checked} if checked else None
    )
    if started:
        outputs["__input__"] = started["__input__"]
    for ref in step.inputs.values():
        source, _, name = ref.partition(".")
        if source == "__input__":
            if name not in outputs.get(source, {}):
                asked = (wf.inputs or {}).get(name)
                raise ValidationError(
                    f"Give a value for '{name}' first."
                    if asked is not None and asked.type == "value"
                    else f"This step gets '{name}', given at start, which a "
                    "terminal can't give it yet."
                )
        elif source not in outputs:
            raise ValidationError(
                f"Try it first: this step gets '{ref}', which no Try has kept."
            )
    inputs = executor._resolve_inputs(step.inputs, outputs)

    run_dir = new_run_dir()
    root = new_run_dir()
    wf_ctx.run_dir = run_dir
    spec, records, kw = executor._program_call(wf, step, wf_ctx, inputs, 60.0)
    gen = _propose_step_gen(wf_ctx, spec, records, root, **kw)
    cleanups: list[Callable[[], None]] = [
        gen.close,
        lambda: shutil.rmtree(root, ignore_errors=True),
        lambda: shutil.rmtree(run_dir, ignore_errors=True),
    ]

    def cleanup() -> None:
        for undo in cleanups:
            try:
                undo()
            except Exception:  # noqa: BLE001 - clearing up never fails a session
                pass

    try:
        call = next(gen)  # staged: what the step would be run with
        runner = executor.runner_for(wf_ctx)
    except BaseException:
        cleanup()
        raise
    return Staged(call.spec, call.request, call.root, cleanup, runner)


def prepare(
    ctx: Any,
    content: str,
    step_id: str,
    record_id: str | None,
    scripts: dict[str, str],
    values: dict[str, Any] | None = None,
) -> Opened:
    """The shell for a step on this machine: `stage`, then the runner's own
    sandbox plan (its image under Docker, else bash here)."""
    staged = stage(ctx, content, step_id, record_id, scripts, values)
    try:
        plan = getattr(staged.runner, "terminal_plan", None)
        if plan is None:
            raise ValidationError("This host does not offer a terminal for a step.")
        argv, env, cwd, undo = plan(staged.spec, staged.request, staged.root)
    except BaseException:
        staged.cleanup()
        raise

    def cleanup() -> None:
        undo()
        staged.cleanup()

    return Opened(argv=argv, env=env, cwd=cwd, cleanup=cleanup)
