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

The request for a segment is built before it runs, so its steps all see the
records as they were when the segment began; what they ask to change is applied
after, in step order.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from civex.workflows.definition import JobCache, StepDef, WorkflowDef, effective_run


def _signature(wf: WorkflowDef, step: StepDef) -> str:
    run = effective_run(wf, step.run)  # type: ignore[arg-type]
    return json.dumps(
        [
            run.image,
            run.files,
            run.context,
            {k: v.model_dump() for k, v in run.lookup.items()},
        ],
        sort_keys=True,
        default=str,
    )


def groupable(step: StepDef) -> bool:
    """Whether the step can share a sandbox: commands, run once for all records."""
    return (
        step.run is not None
        and step.run.command is not None
        and step.run.group_by is None
    )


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


def cache_key(
    cache: JobCache, image: str | None, workspace: dict[str, Any] | None
) -> str:
    """What names a job's cache: its image, its folders and the contents of its
    `key` files (read from the request's workspace, the workflow's own files; a
    missing file counts as empty). Pure and scope-free: a host adds its own
    scope (the project), so no two projects share one."""
    hashes = {
        e.get("path"): e.get("sha256")
        for e in (workspace or {}).get("files") or []
        if isinstance(e, dict)
    }
    h = hashlib.sha256()
    h.update(json.dumps([image or "", cache.paths], separators=(",", ":")).encode())
    for rel in cache.key:
        h.update(b"\0" + rel.encode() + b"\0" + str(hashes.get(rel) or "").encode())
    return h.hexdigest()[:32]


@dataclass
class JobStep:
    """One step of a job, as a host's runner is told of it."""

    id: str
    spec: dict[
        str, Any
    ]  # the step's `run:` block (`StepRun.model_dump()`), image and env resolved
    timeout: float
    continue_on_error: bool = False
    params: dict[str, Any] | None = None
    inputs: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "spec": self.spec,
            "timeout": self.timeout,
            "continue_on_error": self.continue_on_error,
            "params": self.params or {},
            "inputs": self.inputs or {},
        }


class JobRunner:
    """Lets the step contract's staging (`execute_step`) carry a whole job: its
    `run` is called once with the request built for the segment and passes it to
    the real runner's `run_job`."""

    def __init__(
        self,
        runner: Any,
        steps: list[JobStep],
        image: str | None,
        cache: JobCache | None,
    ):
        self._runner, self._steps, self._image, self._cache = (
            runner,
            steps,
            image,
            cache,
        )
        self.result: dict[str, Any] | None = None

    def run(
        self, spec: Any, request: dict[str, Any], work: Any, timeout: float
    ) -> dict[str, Any]:
        job = {
            "image": self._image,
            "steps": [s.to_dict() for s in self._steps],
            "cache": (
                {
                    "paths": list(self._cache.paths),
                    "key": cache_key(
                        self._cache, self._image, request.get("workspace")
                    ),
                }
                if self._cache is not None
                else None
            ),
        }
        self.result = self._runner.run_job(job, request, work, timeout)
        return {"log": []}
