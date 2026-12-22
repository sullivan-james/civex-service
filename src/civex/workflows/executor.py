"""Running a workflow: its steps top to bottom, their ports handed down.

What a step gets is put in its task document (`workflows.contract`), the task is
run by the run's `StepRunner` (`run_tasks`, the one way a step is run), and what
it gave is read back from its `out/` (`workflows.ports`) and kept, by hash, for
the steps below. Nothing is committed here: whoever ran the workflow keeps its
writes with the run's outcome, or drops them all if it failed
(`AppContext.all_or_nothing`).
"""

from __future__ import annotations

import logging
import shutil
import time
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from civex.domain.coerce import coerce_cell
from civex.domain.crosswalk.frictionless import Port
from civex.domain.dtos import ErrorEnvelope, StepExecution
from civex.domain.exceptions import (
    JobCancelled,
    StepExecutionError,
    StepTimeoutError,
)
from civex.domain.table_import import infer_dtype
from civex.workflows import live, ports
from civex.workflows.conditions import SKIPPED, condition_names, evaluate_condition
from civex.workflows.contract import SUCCESS, Desk, TaskResult, task_doc
from civex.workflows.definition import StepDef, WorkflowDef
from civex.workflows.failure_place import places_in
from civex.workflows.interface import SHARED_PREFIX, Slot, interface_for, parse_uses
from civex.workflows.may_change import ChangeGate
from civex.workflows.progress import RUNS
from civex.workflows.run_folder import new_run_dir
from civex.workflows.step_environment import missing_image_warning
from civex.workflows.workflow_context import WorkflowContext
from civex.workflows.workspace import checked_out

log = logging.getLogger(__name__)

#: The most of a failed step's printed lines that go into the run's log.
_MAX_FAILED_LINES = 200
#: The most warnings one step's `out/warnings.txt` leaves, and of each.
_MAX_WARNINGS, _MAX_WARNING_CHARS = 1000, 2000
WARNINGS_FILE = "warnings.txt"


@dataclass
class _Ran:
    """What a step came to."""

    gave: dict[str, Port] = field(default_factory=dict)
    result: TaskResult | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)


def _label(step: StepDef) -> str:
    """What runs the step, as progress and history name it."""
    return step.uses or "run"


def gives_of(step: StepDef, civex_dir: Path | None) -> dict[str, Slot]:
    """The ports `step` gives, by name, each as the slot it is."""
    if step.uses is None:
        return {n: Slot(name=n, kind=p.kind or "files") for n, p in step.gives.items()}
    slots = interface_for(step.uses, civex_dir).gives
    if not step.gives:
        return {s.name: s for s in slots}
    by_name = {s.name: s for s in slots}
    return {n: by_name[p.slot or n] for n, p in step.gives.items()}


def dependencies(wf: WorkflowDef, civex_dir: Path | None) -> dict[str, set[str]]:
    """Step id -> the steps above it giving a port it gets or its `if:` reads."""
    giver: dict[str, str] = {}
    deps: dict[str, set[str]] = {}
    for step in wf.steps:
        names = [*step.gets.values()]
        names += condition_names(step.if_) if step.if_ is not None else []
        deps[step.id] = {giver[n] for n in names if n in giver}
        giver.update({port: step.id for port in gives_of(step, civex_dir)})
    return deps


def _needed_slots(step: StepDef, civex_dir: Path | None) -> set[str]:
    """The slots `step` can't run without."""
    if step.uses is None:
        return set(step.gets)
    return {s.name for s in interface_for(step.uses, civex_dir).gets if s.required}


def runner_for(ctx: WorkflowContext) -> Any:
    """Who runs the steps of this run: what the context carries, else the
    project's `step_runner`, else this machine's."""
    runner = ctx.step_runner or getattr(ctx._app_ctx.project, "step_runner", None)
    if runner is None and ctx.place == "server":
        raise StepExecutionError(
            "This host supplied no step runner, so program steps can't run here."
        )
    if runner is None:
        from civex.workflows.step_runner import LocalStepRunner

        runner = LocalStepRunner()
    return runner


def port_store(ctx: WorkflowContext, root: Path) -> ports.PortStore:
    """The run's store: the project's stored files are read into it by hash
    when a step gets them."""

    def fetch(sha256: str, dest: Path) -> None:
        if not ctx.has_file(sha256):
            where = "this computer" if ctx.follows_server else "the host yet"
            raise ports.PortError(f"A file this step gets isn't on {where}")
        ctx.copy_file(sha256, dest)

    return ports.PortStore(root, fetch)


def step_task(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    have: Mapping[str, Port],
    store: ports.PortStore,
    timeout: float,
) -> tuple[dict[str, Any], list[str]]:
    """The task document of `step`, given the ports so far (`have`), and what
    to say about it. A shared step's command and files are its folder's."""
    civex_dir = ctx._app_ctx.config.civex_dir
    folder, command = ctx.workflow_folder, step.run
    if step.split is not None:
        raise StepExecutionError("A step can't be split yet.")
    if step.uses is not None:
        if not step.uses.startswith(SHARED_PREFIX):
            raise StepExecutionError(f"{step.uses} can't run yet.")
        face = interface_for(step.uses, civex_dir)
        _, folder, _ = parse_uses(step.uses)
        command = face.run
        if step.config:
            raise StepExecutionError("A shared step can't be given a `config` yet.")
    if command is None:
        raise StepExecutionError(f"{step.uses} has no command to run.")
    gets = {slot: have[port] for slot, port in step.gets.items() if port in have}
    for slot in sorted(_needed_slots(step, civex_dir) - set(gets)):
        port = step.gets.get(slot, slot)
        asked = port in (wf.inputs or {})
        raise ports.PortError(
            f"Give '{port}' when starting this workflow."
            if asked
            else f"This step gets '{port}', which no step above gave."
        )
    files, left_out = checked_out(folder, *ctx.folder_files(folder), store)
    doc = task_doc(
        wf,
        step.id,
        command,
        gets=gets,
        gives=gives_of(step, civex_dir).values(),
        files=files,
        store=store,
        timeout=timeout,
        run_id=ctx.job_id,
        lookups=step.lookups,
    )
    said = [f"{p} is left out: in/ and out/ hold the step's ports" for p in left_out]
    return doc, said


def _run_step(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    have: Mapping[str, Port],
    store: ports.PortStore,
    timeout: float,
    ran: _Ran,
) -> None:
    """Run `step` as its task and read what it gave, into `ran`. Raises for a
    task that failed as for what was wrong before or after it."""
    doc, said = step_task(wf, step, ctx, have, store, timeout)
    ran.warnings = [_warning(s) for s in said]
    assert ctx.run_dir is not None
    desk = Desk(ctx.run_dir / "tasks", store.path, ctx if step.lookups else None)
    waits = ctx.trial_scope is not None and not step.lookups
    if waits:  # the bytes first: no transaction is open while it waits
        for item in doc["inputs"]:
            store.path(item["sha256"])
    try:
        with ctx.idle_connection() if waits else nullcontext():
            (ran.result,) = runner_for(ctx).run_tasks([doc], desk)
        out = desk.folder(doc) / "out"
        image = (doc["environment"] or {}).get("image")
        note = missing_image_warning(image, ran.result.environment)
        ran.warnings += [note] if note else []
        ran.warnings += _left_warnings(out)
        if ran.result.status != SUCCESS:
            raise _error_of(ran.result)
        slots = gives_of(step, ctx._app_ctx.config.civex_dir)
        got = ports.read_outputs(slots.values(), out, store)
        ran.warnings += [_warning(w) for w in got.warnings]
        ran.gave = {
            name: ports.renamed(got.ports[slot.name], name)
            for name, slot in slots.items()
            if slot.name in got.ports
        }
    finally:
        shutil.rmtree(desk.root / doc["id"], ignore_errors=True)


def _warning(message: str) -> dict[str, Any]:
    return {"level": "warn", "message": message[:_MAX_WARNING_CHARS], "record": None}


def _left_warnings(out: Path) -> list[dict[str, Any]]:
    """The lines of `out/warnings.txt`, each a warning on the step."""
    if not ports.is_safe_output(out, WARNINGS_FILE):
        return []
    found: list[dict[str, Any]] = []
    with (out / WARNINGS_FILE).open(encoding="utf-8", errors="replace") as f:
        while len(found) < _MAX_WARNINGS and (line := f.readline(64 * 1024)):
            if line.strip():
                found.append(_warning(line.strip()))
    return found


def _condition_values(
    wf: WorkflowDef,
    have: Mapping[str, Port],
    skipped: set[str],
    store: ports.PortStore,
    names: list[str],
) -> dict[str, Any]:
    """The Values an `if:` reads, as what they look like (a number, yes/no, a
    date, else text). One a skipped step would have given is `SKIPPED`."""
    out: dict[str, Any] = dict.fromkeys(skipped, SKIPPED)
    for name in names:
        if name in have:
            text = ports.read_value(store.path(have[name].files[0].sha256))
            dtype = infer_dtype([text])
            out[name] = coerce_cell(text, dtype) if text else text
        elif name in (wf.inputs or {}):
            out[name] = None  # nobody gave it
    return out


def _needed_for(
    only: str, wf: WorkflowDef, deps: dict[str, set[str]], have: Mapping[str, Any]
) -> list[StepDef]:
    """Step `only` and the steps above it that it needs and `have` holds
    nothing for."""
    if only not in deps:
        raise ValueError(f"no step '{only}' to run")
    needed: set[str] = set()
    todo = [only]
    while todo:
        sid = todo.pop()
        if sid in needed or (sid != only and sid in have):
            continue
        needed.add(sid)
        todo += deps[sid]
    return [s for s in wf.steps if s.id in needed]


def _error_of(result: TaskResult) -> StepExecutionError:
    error = result.error or "the step failed"
    if result.kind == StepTimeoutError.kind:
        return StepTimeoutError(error)
    return StepExecutionError(error, kind=result.kind)


def _where(error: str, lines: list[str]) -> str:
    """ " (clean.py line 12)" when what a failed step printed names the file and
    line it stopped at, else nothing."""
    places = places_in(f"{error}\n" + "\n".join(lines))
    return f" ({places[-1][0]} line {places[-1][1]})" if places else ""


def run(
    wf: WorkflowDef,
    ctx: WorkflowContext,
    input_data: Mapping[str, Any] | None = None,
    default_timeout_seconds: float = 60.0,
    should_stop: Callable[[], bool] | None = None,
    only_step: str | None = None,
    gave: dict[str, dict[str, Port]] | None = None,
    store: ports.PortStore | None = None,
) -> list[dict[str, Any]]:
    """Run `wf` to its end and return its per-step execution records, in
    order, for the caller to persist on the job. On failure the records so far
    (the failing step's included) are on the exception as `.step_executions`,
    and its `ErrorEnvelope` as `.envelope`.

    `input_data`: what the run was started with (`{"__input__": {name:
    value}}`, as the job keeps it).

    `should_stop` is asked before each step; if it says yes the run ends with
    `JobCancelled`. A step already running finishes, or hits its own timeout.

    `only_step` (a trial of one step): runs that step and those it needs, the
    ones in `gave` (step id -> the ports it gave, in `store`) being taken as
    already run. What each step gives is added to `gave`."""
    made: Path | None = None
    if ctx.gate is None:
        ctx.gate = ChangeGate(None)
    if ctx.run_dir is None:
        made = ctx.run_dir = new_run_dir()
    store = store or port_store(ctx, ctx.run_dir / "ports")
    gave = {} if gave is None else gave
    try:
        return _run(
            wf,
            ctx,
            dict((input_data or {}).get("__input__") or {}),
            default_timeout_seconds,
            should_stop,
            only_step,
            gave,
            store,
        )
    finally:
        if ctx.job_id is not None:
            RUNS.finished(ctx.job_id)
        if made is not None:
            shutil.rmtree(made, ignore_errors=True)
            ctx.run_dir = None


def _run(
    wf: WorkflowDef,
    ctx: WorkflowContext,
    given: dict[str, Any],
    default_timeout: float,
    should_stop: Callable[[], bool] | None,
    only_step: str | None,
    gave: dict[str, dict[str, Port]],
    store: ports.PortStore,
) -> list[dict[str, Any]]:
    civex_dir = ctx._app_ctx.config.civex_dir
    deps = dependencies(wf, civex_dir)
    order = wf.steps
    if only_step is not None:
        order = _needed_for(only_step, wf, deps, gave)
    watched = live.current()
    if watched is not None:
        watched.plan([s.id for s in order])
    have = ports.given_at_start(wf, given, store)
    for kept in gave.values():
        have.update(kept)
    skipped: set[str] = set()  # ports of steps that were skipped
    done: list[dict[str, Any]] = []
    started = time.monotonic()

    for step in order:
        if should_stop is not None and should_stop():
            stopped = JobCancelled(f"Stopped before step '{step.id}'.")
            stopped.step_executions = done  # type: ignore[attr-defined]
            raise stopped

        def record(
            status: str,
            *,
            seconds: float = 0.0,
            outputs: dict[str, Any] | None = None,
            error: str | None = None,
        ) -> None:
            shown = {s: have[p] for s, p in step.gets.items() if p in have}
            execution = StepExecution(
                step_id=step.id,
                plugin=_label(step),
                status=status,
                inputs={s: ports.summary(p, store) for s, p in shown.items()}
                if status != "skipped"
                else {},
                outputs=outputs,
                duration_seconds=seconds,
                error=error,
                depends_on=sorted(deps[step.id]),
            )
            done.append(execution.to_dict())
            live.say(step.id, "done" if status == "success" else status, seconds)

        t = time.monotonic()
        ran = _Ran()
        try:
            needed = {step.gets.get(s, s) for s in _needed_slots(step, civex_dir)}
            why = _why_skipped(wf, step, have, skipped, needed, store)
            if why is not None:
                log.info("  [%s] skipped: %s", step.id, why)
                skipped |= set(gives_of(step, civex_dir))
                record("skipped")
                continue
            if ctx.job_id is not None:
                RUNS.step_started(ctx.job_id, wf.name, step.id, _label(step))
            live.say(step.id, "running")
            timeout = float(step.timeout or default_timeout)
            budget = wf.resources.timeout
            if budget is not None:
                # `needs.resources.timeout` is the whole run's wall-clock
                # budget: no step gets more than what is left of it.
                left = budget - (time.monotonic() - started)
                if left <= 0:
                    raise StepTimeoutError(
                        f"The workflow used its {budget} s time budget before "
                        f"step '{step.id}'."
                    )
                timeout = min(timeout, left)
            _run_step(wf, step, ctx, have, store, timeout, ran)
        except Exception as e:
            # The one place that knows which step was running: a job error that
            # doesn't name it is close to useless.
            e.envelope = ErrorEnvelope.from_exception(e, step=step.id)  # type: ignore[attr-defined]
            lines = ran.result.log if ran.result else []
            for line in lines[-_MAX_FAILED_LINES:]:
                log.info("  [%s] %s", step.id, line)
            log.error("  [%s] ✗ %s%s", step.id, e, _where(str(e), lines))
            record(
                "failed",
                seconds=time.monotonic() - t,
                outputs=_outputs(ran, store) or None,
                error=str(e),
            )
            e.step_executions = done  # type: ignore[attr-defined]
            raise
        assert ran.result is not None
        for line in ran.result.log:
            log.info("  [%s] %s", step.id, line)
        gave[step.id] = ran.gave
        have.update(ran.gave)
        log.info("  [%s] ✓ %.3fs", step.id, ran.result.seconds)
        record("success", seconds=ran.result.seconds, outputs=_outputs(ran, store))
    return done


def _why_skipped(
    wf: WorkflowDef,
    step: StepDef,
    have: Mapping[str, Port],
    skipped: set[str],
    needed: set[str],
    store: ports.PortStore,
) -> str | None:
    """Why `step` doesn't run: its `if:` isn't true, or a port it needs is a
    skipped step's. None: it runs."""
    if step.if_ is not None:
        values = _condition_values(wf, have, skipped, store, condition_names(step.if_))
        if not evaluate_condition(step.if_, values):
            return "its condition was not met"
    absent = sorted(skipped & needed)
    return f"'{absent[0]}' comes from a skipped step" if absent else None


def _outputs(ran: _Ran, store: ports.PortStore) -> dict[str, Any]:
    """What a step's row keeps: its ports in a few words (`ports.summary`),
    what it printed and flagged, and what it ran in."""
    r = ran.result
    kept = {
        "ports": {name: ports.summary(p, store) for name, p in ran.gave.items()},
        "log": r.log if r else [],
        "warnings": ran.warnings,
        "environment": r.environment if r else {},
        "exit_code": r.exit_code if r else None,
    }
    return {k: v for k, v in kept.items() if v or v == 0}
