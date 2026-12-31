"""Running a workflow: its steps top to bottom, their ports handed down.

What a step gets is put in its task document (`workflows.contract`), or one per
chunk of a split step (`workflows.split`); the tasks are run by `run_tasks`, the
one way a step is run: civex's own steps in this process (`builtins.InProcess`),
every other by the run's `StepRunner`. What it gave is read back from its `out/`
(`workflows.ports`) and kept, by hash, for the steps below.

No step changes the project. Save steps queue what they save, and when the last
step has finished it is all saved in one transaction (`Pending.save`): a run
that fails or is stopped before then has changed nothing. No transaction is open
while a step runs. The caller commits what was saved with the run's outcome.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from civex.domain.coerce import coerce_cell
from civex.domain.crosswalk.frictionless import Port
from civex.domain.dtos import ErrorEnvelope, StepExecution
from civex.domain.exceptions import (
    CivexError,
    JobCancelled,
    StepExecutionError,
    StepTimeoutError,
)
from civex.domain.table_import import infer_dtype
from civex.workflows import live, not_saved, ports, remote_files, split
from civex.workflows.builtins import InProcess
from civex.workflows.conditions import SKIPPED, condition_names, evaluate_condition
from civex.workflows.contract import FAILED, SUCCESS, Desk, TaskResult, task_doc
from civex.workflows.definition import StepDef, WorkflowDef
from civex.workflows.failure_place import places_in
from civex.workflows.interface import (
    BUILTIN_PREFIX,
    Slot,
    interface_for,
    parse_uses,
)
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
    ports: dict[str, Any] = field(default_factory=dict)  # `gave`, in a few words
    result: TaskResult | None = None
    provenance: dict[str, Any] = field(default_factory=dict)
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


def step_tasks(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    have: Mapping[str, Port],
    store: ports.PortStore,
    timeout: float,
) -> tuple[list[dict[str, Any]], list[str]]:
    """The task documents of `step`, given the ports so far (`have`): one, or
    one per chunk of a split step. And what to say about it. A shared step's
    command and files are its folder's."""
    civex_dir = ctx._app_ctx.config.civex_dir
    folder, command, own = ctx.workflow_folder, step.run, None
    if step.uses is not None:
        command = interface_for(step.uses, civex_dir).run
        if step.uses.startswith(BUILTIN_PREFIX):
            folder, own = None, step.uses
        else:
            _, folder, _ = parse_uses(step.uses)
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
    chunks: list[tuple[int | None, dict[str, Port]]] = [(None, gets)]
    if step.split is not None:
        (table,) = (s for s, p in gets.items() if p.kind == "table")
        parts = split.cut(gets[table], step.split, store)
        chunks = [(n, {**gets, table: p}) for n, p in enumerate(parts, start=1)]
    docs = [
        task_doc(
            wf,
            step.id,
            command,
            gets=got,
            gives=gives_of(step, civex_dir).values(),
            files=files,
            store=store,
            timeout=timeout,
            run_id=ctx.job_id,
            lookups=step.lookups,
            chunk=chunk,
            uses=own,
            config=step.config,
        )
        for chunk, got in chunks
    ]
    said = [f"{p} is left out: in/ and out/ hold the step's ports" for p in left_out]
    return docs, said


def _run_step(
    wf: WorkflowDef,
    step: StepDef,
    ctx: WorkflowContext,
    have: Mapping[str, Port],
    store: ports.PortStore,
    timeout: float,
    ran: _Ran,
) -> None:
    """Run `step` as its tasks and read what it gave, into `ran`. Raises for a
    task that failed as for what was wrong before or after it."""
    docs, said = step_tasks(wf, step, ctx, have, store, timeout)
    ran.warnings = [_warning(s) for s in said]
    assert ctx.run_dir is not None
    own = "uses" in docs[0]
    ctx.lookups, ctx.more_lookups = [], 0
    items = {i["sha256"]: i for doc in docs for i in doc["inputs"]}

    def file(sha256: str) -> Path:
        # A built-in reads few of the files it gets: each is brought when read.
        if own and not store.has(sha256):
            remote_files.bring(ctx, [items[sha256]])
        return store.path(sha256)

    desk = Desk(ctx.run_dir / "tasks", file, ctx if step.lookups else None)
    if not own:
        away = [i for sha, i in items.items() if not store.has(sha)]
        remote_files.bring(ctx, away)
        if ctx.trial_scope is not None:
            for i in away:  # read now: no transaction is open while it waits
                store.path(i["sha256"])
    try:
        # A step that looks things up is answered on this session.
        with ctx.idle_connection(held=own or step.lookups):
            runner = InProcess(ctx) if own else runner_for(ctx)
            results = runner.run_tasks(docs, desk)
        ran.result = _as_one(results, len(docs))
        ran.provenance = _provenance(docs, ran.result, ctx)
        ran.warnings += [_warning(w) for w in ran.result.warnings]
        image = (docs[0]["environment"] or {}).get("image")
        note = missing_image_warning(image, ran.result.environment)
        ran.warnings += [note] if note and not own else []
        outs = [desk.folder(doc) / "out" for doc, _ in zip(docs, results)]
        for out in outs:
            ran.warnings += _left_warnings(out)
        if ran.result.status != SUCCESS:
            raise _error_of(ran.result)
        slots = gives_of(step, ctx._app_ctx.config.civex_dir)
        gave: list[dict[str, Port]] = []
        for out, result in zip(outs, results):
            left = [s for s in slots.values() if s.name not in result.ports]
            got = ports.read_outputs(left, out, store)
            ran.warnings += [_warning(w) for w in got.warnings]
            gave.append({**got.ports, **result.ports})
        whole = split.joined(gave, store)
        ran.gave = {
            name: ports.renamed(whole[slot.name], name)
            for name, slot in slots.items()
            if slot.name in whole
        }
        ran.ports = {name: ports.summary(p, store) for name, p in ran.gave.items()}
    finally:
        for doc in docs:
            shutil.rmtree(desk.root / doc["id"], ignore_errors=True)
    ctx.let_go()


def _as_one(results: list[TaskResult], asked: int) -> TaskResult:
    """How a step's tasks went, as one: a split step's first failure, named by
    its chunk, is the step's."""
    last = results[-1]
    if asked == 1:
        return last
    error, status = last.error, last.status
    if status != SUCCESS:
        error = f"chunk {len(results)} of {asked}: {error or 'failed'}"
    elif len(results) < asked:
        status, error = FAILED, f"only {len(results)} of {asked} chunks were run"
    phases: dict[str, float] = {}
    for r in results:
        for name, seconds in r.phases.items():
            phases[name] = phases.get(name, 0.0) + seconds
    return replace(
        last,
        status=status,
        error=error,
        seconds=sum(r.seconds for r in results),
        log=[line for r in results for line in r.log][-_MAX_FAILED_LINES:],
        environment=results[0].environment,
        phases=phases,
    )


def _provenance(
    docs: list[dict[str, Any]], result: TaskResult, ctx: WorkflowContext
) -> dict[str, Any]:
    """What a step's result came from, beside its ports' hashes: its task (all
    but `env`, which names the run), what it looked up, and where its time went."""
    tasks = [{k: v for k, v in doc.items() if k != "env"} for doc in docs]
    text = json.dumps(tasks, sort_keys=True, separators=(",", ":"))
    kept = {
        "task": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "chunks": len(docs) if len(docs) > 1 else None,
        "phases": {k: round(v, 3) for k, v in result.phases.items()},
        "lookups": ctx.lookups,
        "more_lookups": ctx.more_lookups,
    }
    return {k: v for k, v in kept.items() if v}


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
    review: bool = False,
) -> list[dict[str, Any]]:
    """Run `wf` to its end and return its per-step execution records, in
    order, for the caller to persist on the job. On failure the records so far
    (the failing step's included) are on the exception as `.step_executions`,
    and its `ErrorEnvelope` as `.envelope`.

    `input_data`: what the run was started with (`{"__input__": {name:
    value}}`, as the job keeps it).

    `should_stop` is asked before each step, and before and after saving; if it
    says yes the run ends with `JobCancelled` and nothing is saved. A step
    already running finishes, or hits its own timeout.

    `only_step` (a trial of one step): runs that step and those it needs, the
    ones in `gave` (step id -> the ports it gave, in `store`) being taken as
    already run. What each step gives is added to `gave`.

    `review`: what would be saved is held for someone to approve, not saved
    (`ctx.held`, `ctx.changes.ops`)."""
    made: Path | None = None
    if ctx.run_dir is None:
        made = ctx.run_dir = new_run_dir()
    store = store or port_store(ctx, ctx.run_dir / "ports")
    gave = {} if gave is None else gave
    try:
        done = _run(
            wf,
            ctx,
            dict((input_data or {}).get("__input__") or {}),
            default_timeout_seconds,
            should_stop,
            only_step,
            gave,
            store,
        )
        _save(ctx, review, done, lambda: _stop_if_told(should_stop, done, "saving"))
        return done
    finally:
        if ctx.job_id is not None:
            RUNS.finished(ctx.job_id)
        if made is not None:
            shutil.rmtree(made, ignore_errors=True)
            ctx.run_dir = None


def _stop_if_told(
    should_stop: Callable[[], bool] | None, done: list[dict[str, Any]], before: str
) -> None:
    """End the run with `JobCancelled` when it has been stopped or deleted."""
    if should_stop is not None and should_stop():
        stopped = JobCancelled(f"Stopped before {before}.")
        stopped.step_executions = done  # type: ignore[attr-defined]
        raise stopped


def _save(
    ctx: WorkflowContext,
    review: bool,
    done: list[dict[str, Any]],
    check: Callable[[], None],
) -> None:
    """Save what the Save steps queued, each one's row in `done` saying what
    became of it. What goes wrong is that step's failure."""
    rows = {row["step_id"]: row for row in done}

    def said(
        step: str, outputs: dict[str, Any] | None, error: Exception | None
    ) -> None:
        row = rows[step]
        if error is not None:
            _failed_at(error, step, done)
            row["status"], row["error"] = "failed", str(error)
            log.error("  [%s] ✗ %s", step, error)
            live.say(step, "failed", row["duration_seconds"])
            return
        kept = {**(row["outputs"] or {}), **(outputs or {})}
        new = [_warning(w) for w in kept.pop("warnings", []) if isinstance(w, str)]
        old = (row["outputs"] or {}).get("warnings") or []
        row["outputs"] = {**kept, **({"warnings": [*old, *new]} if old or new else {})}

    ctx.pending.save(ctx, review, said, check)
    if ctx.held:  # nothing was made: its records are only what they would be
        for queued in ctx.pending.saves:
            rows[queued.step]["outputs"].pop("records_saved", None)
    not_saved.with_nothing_saved(done)


def _failed_at(e: Exception, step: str, done: list[dict[str, Any]]) -> None:
    """Name the step `e` happened in: a run's error that doesn't is close to
    useless."""
    e.envelope = ErrorEnvelope.from_exception(e, step=step)  # type: ignore[attr-defined]
    e.step_executions = done  # type: ignore[attr-defined]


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
        _stop_if_told(should_stop, done, f"step '{step.id}'")
        ran = _Ran()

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
                provenance=ran.provenance or None,
            )
            done.append(execution.to_dict())
            live.say(step.id, "done" if status == "success" else status, seconds)

        t = time.monotonic()
        try:
            why = _why_skipped(wf, step, have, skipped, store)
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
            lines = ran.result.log if ran.result else []
            for line in lines[-_MAX_FAILED_LINES:]:
                log.info("  [%s] %s", step.id, line)
            log.error("  [%s] ✗ %s%s", step.id, e, _where(str(e), lines))
            record(
                "failed",
                seconds=time.monotonic() - t,
                outputs=_outputs(ran) or None,
                error=str(e),
            )
            _failed_at(e, step.id, done)
            raise
        assert ran.result is not None
        for line in ran.result.log:
            log.info("  [%s] %s", step.id, line)
        gave[step.id] = ran.gave
        have.update(ran.gave)
        _keep(step, ran, ctx, store)
        log.info("  [%s] ✓ %.3fs", step.id, ran.result.seconds)
        record("success", seconds=ran.result.seconds, outputs=_outputs(ran))
    return done


def _keep(
    step: StepDef, ran: _Ran, ctx: WorkflowContext, store: ports.PortStore
) -> None:
    """Keep with the run what `step` gave and says `keep: true` of. A trial
    keeps nothing. What can't be kept is a warning, not a failure: what the
    run saves doesn't depend on it."""
    if ctx.job_id is None:
        return
    for name, port in ran.gave.items():
        if name in step.gives and step.gives[name].keep:
            try:
                ctx.keep_port(step.id, port, store.path)
            except (CivexError, OSError) as e:
                ran.warnings.append(_warning(f"'{name}' wasn't kept: {e}"))


def _why_skipped(
    wf: WorkflowDef,
    step: StepDef,
    have: Mapping[str, Port],
    skipped: set[str],
    store: ports.PortStore,
) -> str | None:
    """Why `step` doesn't run: its `if:` isn't true, or any port it gets is a
    skipped step's, whether or not its slot can go without: a step wired to a
    port never works without it. None: it runs."""
    if step.if_ is not None:
        values = _condition_values(wf, have, skipped, store, condition_names(step.if_))
        if not evaluate_condition(step.if_, values):
            return "its condition was not met"
    absent = sorted(skipped & set(step.gets.values()))
    return f"'{absent[0]}' comes from a skipped step" if absent else None


def _outputs(ran: _Ran) -> dict[str, Any]:
    """What a step's row keeps: its ports in a few words (`ports.summary`),
    what it printed and flagged, and what it ran in."""
    r = ran.result
    kept = {
        "ports": ran.ports,
        "log": r.log if r else [],
        "warnings": ran.warnings,
        "environment": r.environment if r else {},
        "exit_code": r.exit_code if r else None,
    }
    return {k: v for k, v in kept.items() if v or v == 0}
