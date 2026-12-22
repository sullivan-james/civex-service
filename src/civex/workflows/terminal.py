"""A shell inside a commands step: the same task and sandbox a real run uses.

`stage` makes the step's task document as a run would (`executor.step_tasks`;
a split step's first chunk), its inputs being what the last Try kept for the steps before it, and stops
there: a host that gives the person a shell in a sandbox of its own
(`features.HOSTED_TERMINAL`) takes the document and its files from it.
`prepare` goes on to a shell on this machine (`LocalStepRunner.terminal_plan`).
Nothing here runs the step's commands.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from civex.domain.exceptions import NotFoundError, ValidationError
from civex.workflows.contract import Desk

IDLE_SECONDS = 15 * 60  # without a keystroke, a session ends


@dataclass
class Staged:
    """A commands step ready for a shell: what a real run would be given."""

    #: The step's task document, and where its files are and its folder goes
    #: (`workflows.contract`).
    doc: dict[str, Any]
    desk: Desk
    #: Remove everything kept for the session.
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
    from civex.workflows import executor, ports, trial_cache
    from civex.workflows.definition import given_values, record_kind
    from civex.workflows.run_folder import new_run_dir
    from civex.workflows.workflow_context import WorkflowContext

    wf = ctx.workflow_svc.check(content)
    if record_id:
        record = ctx.record_svc.get(record_id)
    else:
        kind = record_kind(wf)
        if not kind:
            raise ValidationError("Choose the kind of record it runs on first.")
        found = ctx.record_svc.recently_changed(kind, 1)
        if not found:
            raise NotFoundError("There is no record to open the step on.")
        record = found[0]
    dataset = ctx.collection_svc._datasets.get_by_id(record.dataset_id)
    wf_ctx = WorkflowContext(
        record=record,
        dataset=dataset,
        _app_ctx=ctx,
        workflow_name=wf.name,
        script_overrides=dict(scripts),
        place="device",
    )
    step = next((s for s in wf.steps if s.id == step_id), None)
    if step is None or step.run is None:
        raise ValidationError("Only a step that runs commands has a terminal.")

    try:
        checked = given_values(wf, values)
    except ValueError as e:
        raise ValidationError(str(e)) from e
    fps = trial_cache.fingerprints(wf, record, scripts, checked)
    run_dir = wf_ctx.run_dir = new_run_dir()

    def cleanup() -> None:
        shutil.rmtree(run_dir, ignore_errors=True)

    try:
        store = executor.port_store(wf_ctx, run_dir / "ports")
        key = (wf.name, str(record.id))
        root = getattr(ctx.project, "trial_cache_dir", None)
        kept = trial_cache.seed(key, wf, fps, store, step_id, root)
        have = ports.given_at_start(wf, checked, store)
        for gave in kept.values():
            have.update(gave)
        for port in step.gets.values():
            if port in have:
                continue
            asked = (wf.inputs or {}).get(port)
            if asked is None:
                raise ValidationError(
                    f"Try it first: this step gets '{port}', which no Try has kept."
                )
            raise ValidationError(
                f"Give a value for '{port}' first."
                if asked.type == "value"
                else f"This step gets '{port}', given at start, which a "
                "terminal can't give it yet."
            )
        (doc, *_), _ = executor.step_tasks(wf, step, wf_ctx, have, store, 60.0)
        runner = executor.runner_for(wf_ctx)
    except BaseException:
        cleanup()
        raise
    return Staged(doc, Desk(run_dir / "tasks", store.path), cleanup, runner)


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
        argv, env, cwd, undo = plan(staged.doc, staged.desk)
    except BaseException:
        staged.cleanup()
        raise

    def cleanup() -> None:
        undo()
        staged.cleanup()

    return Opened(argv=argv, env=env, cwd=cwd, cleanup=cleanup)
