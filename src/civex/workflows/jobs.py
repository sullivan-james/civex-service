"""Jobs: a workflow's `run:` steps that share one sandbox.

GitHub's model, where a job is a machine the steps run on in turn. A civex
workflow is one job, but the steps it names are not all programs a host's runner
runs: plugin steps run in this process and script/image steps speak the JSON
step contract, each in a sandbox of its own. So a *segment* is the unit that
shares a sandbox: a maximal run of consecutive `run:` command steps, in the
order the executor runs them, that

- run in the same image (the step's own, else the workflow's),
- are not split by a plugin step, a script or an image step (the workspace does
  not cross that step: the next segment starts from the workflow's files),
- have no `group_by` (a step per group of records is a step per sandbox),
- stage the same files and context (what the segment is given is read once),
- and do not read a step of the same segment through `inputs:` or `if:`
  (civex has to see that step's outcome before it decides what comes next).

A host whose `StepRunner` has `run_job` gets each segment as one call and runs
its steps in order in one workspace; one without runs them one by one, as
before. Either way the steps run in order, a failing step stops the run unless
it says `continue-on-error: true`.

The request for a segment is built before it runs: `$CIVEX_RECORDS` is the records
as they were when the segment began. What a step asks to change (the `civex`
command and plain files, `workflows.step_cli`) it leaves in an out folder of its
own, `out/step-<n>/`, and is applied after the segment, in step order, through
the run's context (validation, history, triggers). A step sees what the steps
before it asked for without waiting for that: the `civex` command lays their
changes over `$CIVEX_RECORDS` (`$CIVEX_PRIOR_OUT` names their folders). This
costs nothing to restage and holds no records in memory; the file itself, read
by something else than `civex`, is still the records at the start. A step that
failed applies nothing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from civex.workflows import artifacts

from pydantic import BaseModel

from civex.workflows.definition import StepDef, WorkflowDef


class StepRun(BaseModel):
    """What a runner is told to run for a `run:` step: its command, in the
    workflow's environment (`image`, `setup` lines). Rewritten as the task
    document in C3."""

    command: str
    files: list[str] | None = None
    image: str | None = None
    setup: list[str] = []

    def setup_hash(self) -> str | None:
        """What names the image built by `setup`; None when there is none."""
        if not self.setup:
            return None
        import hashlib

        data = json.dumps([self.image, self.setup], separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()


def effective_run(wf: WorkflowDef, step: StepDef) -> StepRun:
    """The `run:` step as it is run: its command in the workflow's environment."""
    env = wf.environment
    return StepRun(
        command=step.run or "",
        image=env.image if env else None,
        setup=list(env.layers) if env else [],
    )


def _signature(wf: WorkflowDef, step: StepDef) -> str:
    run = effective_run(wf, step)
    return json.dumps(
        [run.image, run.setup, run.files],
        sort_keys=True,
        default=str,
    )


def groupable(step: StepDef) -> bool:
    """Whether the step can share a sandbox: commands, run once for all records."""
    return step.run is not None


def segments(
    wf: WorkflowDef, order: list[StepDef], depends_on: dict[str, set[str]]
) -> list[list[StepDef]]:
    """The segments of `order` (steps that can't join one are not listed)."""
    found: list[list[StepDef]] = []
    open_: list[StepDef] = []
    sig: str | None = None

    def close() -> None:
        nonlocal open_, sig
        if open_:
            found.append(open_)
        open_, sig = [], None

    for step in order:
        if not groupable(step):
            close()
            continue
        mine = _signature(wf, step)
        ids = {s.id for s in open_}
        if open_ and (mine != sig or depends_on.get(step.id, set()) & ids):
            close()
        if not open_:
            sig = mine
        open_.append(step)
    close()
    return found


@dataclass
class JobStep:
    """One step of a job, as a host's runner is told of it."""

    id: str
    spec: dict[
        str, Any
    ]  # the step's `run:` block (`StepRun.model_dump()`), image and env resolved
    timeout: float
    params: dict[str, Any] | None = None
    inputs: dict[str, Any] | None = None
    #: The step's out folder under `out/` (`out_name`).
    out: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "spec": self.spec,
            "timeout": self.timeout,
            "params": self.params or {},
            "inputs": self.inputs or {},
            "out": self.out,
        }


def out_name(index: int) -> str:
    """The out folder (under `out/`) of the job's `index`th step."""
    return f"step-{index}"


class JobRunner:
    """Lets the step contract's staging (`execute_step`) carry a whole job: its
    `run` is called once with the request built for the segment and passes it to
    the real runner's `run_job`."""

    def __init__(
        self,
        runner: Any,
        steps: list[JobStep],
        image: str | None,
        setup: list[str] | None = None,
        ctx: Any = None,
        records: list[Any] | None = None,
    ):
        self._runner, self._steps, self._image = runner, steps, image
        self._setup = list(setup or [])
        self._ctx, self._records = ctx, records or []
        self.result: dict[str, Any] | None = None
        #: What each step that passed changed, applied (by step id).
        self.applied: dict[str, Any] = {}

    def run(
        self, spec: Any, request: dict[str, Any], work: Any, timeout: float
    ) -> dict[str, Any]:
        from civex.workflows.step_contract import GETS_FOLDER, stage_gets

        run_dir_ = getattr(self._ctx, "run_dir", None)
        steps = []
        for s in self._steps:
            d = s.to_dict()
            # What each step gets, staged for it (`$CIVEX_IN` is its own folder).
            d["inputs"] = stage_gets(
                self._ctx,
                s.inputs or {},
                work,
                run_dir_,
                f"{GETS_FOLDER}/{s.out}" if s.out else GETS_FOLDER,
            )
            steps.append(d)
        job = {
            "image": self._image,
            "steps": steps,
            # The environment's setup lines, run in order in the image (each
            # a layer a host's runner may keep), the workflow's folder at hand.
            "setup": self._setup,
        }
        run_dir = getattr(self._ctx, "run_dir", None)
        if run_dir is not None:  # what earlier jobs of this run kept
            artifacts.stage(run_dir / artifacts.ARTIFACTS_FOLDER, work)
        self.result = self._runner.run_job(job, request, work, timeout)
        if run_dir is not None:  # kept whether or not a step failed
            artifacts.keep_for_run(run_dir, work)
        if self._ctx is not None:
            self._apply(request, work)
        return {"log": []}

    def _apply(self, request: dict[str, Any], work: Any) -> None:
        """Each step that passed, in order: read what it left in its out folder and
        apply it through the context. The first that can't be applied (what it
        asked is invalid) is marked failed with the reason, `fatal`, and the steps after it are dropped, unapplied."""
        from civex.workflows.step_contract import (
            hold_changes,
            failure_of,
            parse_response,
            read_step_out,
            take_products,
        )

        by_id = {s.id: s for s in self._steps}
        results = (self.result or {}).get("steps") or []
        out_root = work / request["context"].get("out", "out")
        for i, r in enumerate(results):
            step = by_id.get(r.get("id"))
            if step is None:
                continue
            out = out_root / step.out
            if r.get("status") != "success":
                # A step that exited non-zero may have said why (`civex fail`),
                # and flagged things before it did (`civex warn`).
                try:
                    said = parse_response(read_step_out(out, request), request)
                except Exception:  # noqa: BLE001 - the step's own error stands
                    continue
                if said.warnings:
                    r["warnings"] = said.warnings
                why = failure_of(said)
                if why is not None:
                    r["error"] = why
                continue
            try:
                changes = parse_response(read_step_out(out, request), request)
                why = failure_of(changes)
                if why is not None:
                    # Said `civex fail` but went on to exit 0: it failed. Its
                    # changes are not applied.
                    r["status"] = "failed"
                    r["error"] = why
                    r["warnings"] = changes.warnings
                    del results[i + 1 :]
                    return
                take_products(
                    changes,
                    out,
                    getattr(self._ctx, "run_dir", None),
                    step.id,
                    list(step.spec.get("outputs") or []),
                )
                hold_changes(self._ctx, changes, out, self._records, step.id)
            except Exception as e:  # noqa: BLE001 - whatever was wrong with the change
                r["status"] = "failed"
                r["error"] = f"what the step changed was refused: {e}"
                r["fatal"] = True
                del results[i + 1 :]
                return
            r["warnings"] = changes.warnings
            self.applied[step.id] = changes
