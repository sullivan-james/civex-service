"""The task document: the one description of a step to run, and who runs it.

A task is one step (or one chunk of a split one), told as plain data:
the shape of a GA4GH TES task, flat, with a hash for each input. Whoever runs
it, this machine (`step_runner.LocalStepRunner`) or a host's runner elsewhere,
does the same four things and decides nothing:

1. put each of `inputs` (`{path, sha256, size}`, `executable` when it is) at
   its path in an empty work folder. They are the workflow's own files,
   `in/` (the ports the step gets), `in/datapackage.json` and, for a shared
   step given a `config:`, `in/config.json`;
2. run `command` with `bash -e`, the work folder as the working directory, in
   `environment` (`{image, layers, sha256}`; None: the machine's own tools),
   with `env` and nothing else of civex's in its environment;
3. hold it to `resources`, `network` and `timeout`;
4. hand back `out/` as the step left it, and how it went (`TaskResult`).

`outputs` says what `out/` should hold; civex reads it (`ports.read_outputs`).
`env` holds only `CONTRACT_ENV`: `CIVEX_RUN_ID`, `CIVEX_CHUNK` (the chunk's
number, from 1) and, for a step that says `lookups: true`, `CIVEX_SOCKET`,
where its live lookups are answered (`workflows.step_find`). The path there is
the one inside a container; a runner without containers names its own.

A document with `uses` in place of a command is one of civex's own steps
(`workflows.builtins`): it runs in civex's process and is never handed to a host.

A document holds no path of a machine, no secret and no time, so the same step
on the same inputs is the same document. `golden_task()` is one, kept with
civex, for a runner's tests to run.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Protocol

from civex.domain.crosswalk.frictionless import DATAPACKAGE_JSON, FileResource, Port
from civex.domain.exceptions import StepContractError
from civex.workflows import ports
from civex.workflows.definition import Environment, WorkflowDef
from civex.workflows.interface import Slot
from civex.workflows.workspace import safe_relative

TASK_VERSION = 2
IN, OUT = "in", "out"
#: Where a `uses:` step finds its `config:`, as JSON (a run: step has none).
CONFIG = f"{IN}/config.json"
#: Where a step's lookups are answered, inside a container.
SOCKET = "/civex/sock/s"
#: Every variable of civex's a step sees.
CONTRACT_ENV = ("CIVEX_RUN_ID", "CIVEX_CHUNK", "CIVEX_SOCKET")

SUCCESS, FAILED = "success", "failed"


@dataclass
class TaskResult:
    """How a task went. `kind` is the failure's (`ErrorEnvelope.kind`); `log`
    the last lines it printed; `environment` what it ran in
    (`workflows.step_environment`)."""

    id: str
    status: str
    error: str | None = None
    kind: str | None = None
    exit_code: int | None = None
    seconds: float = 0.0
    log: list[str] = field(default_factory=list)
    environment: dict[str, Any] = field(default_factory=dict)
    #: Seconds by phase, those the runner can tell: `prepare` (its environment),
    #: `stage` (its inputs), `run`.
    phases: dict[str, float] = field(default_factory=dict)
    #: Only civex's own steps (`workflows.builtins`): ports it gave by their
    #: files' hashes, not in `out/`, and what it warned of.
    ports: dict[str, Port] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Desk:
    """What a runner is handed beside the documents. `file(sha256)` is an
    input's bytes on this machine; `folder(doc)` a folder of the task's own,
    where its `out/` must be when `run_tasks` returns. `lookups`: the run's
    context, to serve lookups from (`step_find.serve_find`) around a task
    whose `env` names `CIVEX_SOCKET`."""

    root: Path
    file: Callable[[str], Path]
    lookups: Any = None

    def folder(self, doc: Mapping[str, Any]) -> Path:
        path = self.root / str(doc["id"])
        path.mkdir(parents=True, exist_ok=True)
        return path


class StepRunner(Protocol):
    """Runs tasks. A host supplies its own through `Project.step_runner`;
    civex's is `step_runner.LocalStepRunner`.

    Answers a `TaskResult` for each document, in order; a task that failed is
    an answer, not an exception, and those after it may be left out. Raises
    `JobCancelled` when the run was stopped, `StepExecutionError` when a task
    could not be run at all."""

    def run_tasks(self, docs: list[dict[str, Any]], desk: Desk) -> list[TaskResult]: ...


def environment_doc(env: Environment | None) -> dict[str, Any] | None:
    """The environment a task runs in, with the `sha256` that names what its
    layers build (the same image and layers: the same one)."""
    if env is None:
        return None
    data = json.dumps([env.image, env.layers], separators=(",", ":"))
    digest = hashlib.sha256(data.encode("utf-8")).hexdigest()
    return {"image": env.image, "layers": list(env.layers), "sha256": digest}


def task_doc(
    wf: WorkflowDef,
    step: str,
    command: str | None,
    *,
    gets: Mapping[str, Port],
    gives: Iterable[Slot],
    files: Iterable[dict[str, Any]],
    store: ports.PortStore,
    timeout: float,
    run_id: str | None = None,
    lookups: bool = False,
    chunk: int | None = None,
    uses: str | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The document of one task. `config` is put at `CONFIG`; `uses` names one
    of civex's own steps, which has no command. `gets`: the ports by slot;
    `files`: the step's own files (`workspace.checked_out`). Every input's bytes
    are in `store`, or can be fetched by it, once this returns."""
    got = [ports.renamed(port, slot) for slot, port in gets.items()]
    listing = ports.manifest(got)
    inputs = [
        *files,
        *(_input(f) for port in got for f in port.all_files),
        _input(FileResource(DATAPACKAGE_JSON, store.put_bytes(listing), len(listing))),
    ]
    if config:
        text = json.dumps(config, sort_keys=True, default=str).encode("utf-8")
        inputs.append(
            {"path": CONFIG, "sha256": store.put_bytes(text), "size": len(text)}
        )
    env = {
        "CIVEX_RUN_ID": run_id,
        "CIVEX_CHUNK": None if chunk is None else str(chunk),
        "CIVEX_SOCKET": SOCKET if lookups else None,
    }
    return {
        "version": TASK_VERSION,
        "id": step if chunk is None else f"{step}-{chunk}",
        "step": step,
        "command": command,
        **({"uses": uses, "gets": sorted(gets)} if uses else {}),
        "environment": environment_doc(wf.environment),
        "env": {k: v for k, v in env.items() if v is not None},
        "inputs": sorted(inputs, key=lambda i: str(i["path"])),
        "outputs": [
            {
                "name": s.name,
                "kind": s.kind,
                "path": ports.port_path(Path(OUT), s.name, s.kind).as_posix(),
                "required": s.required,
            }
            for s in gives
        ],
        "resources": wf.resources.model_dump(
            exclude_none=True, include={"cpu", "memory", "scratch"}
        ),
        "network": {"setup": wf.setup_sites, "steps": wf.step_network},
        "timeout": timeout,
    }


def _input(f: FileResource) -> dict[str, Any]:
    return {"path": f"{IN}/{f.path}", "sha256": f.sha256, "size": f.size}


def stage(doc: Mapping[str, Any], file: Callable[[str], Path], work: Path) -> None:
    """Make the task's work folder in `work` (new and empty): its inputs at
    their paths, and an empty `out/`."""
    for folder in (IN, OUT):
        (work / folder).mkdir(parents=True, exist_ok=True)
    for item in doc["inputs"]:
        rel = str(item["path"])
        if not safe_relative(rel):
            raise StepContractError(f"'{rel}' isn't a path inside the work folder")
        target = work / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file(item["sha256"]), target)
        if item.get("executable"):
            target.chmod(0o755)


def golden_task() -> tuple[dict[str, Any], dict[str, bytes]]:
    """A task document as civex builds it, and its inputs' bytes by sha256:
    what a runner's tests stage and run, so every stager agrees with civex's."""
    raw = resources.files("civex.workflows").joinpath("golden_task.json")
    kept = json.loads(raw.read_text(encoding="utf-8"))
    return kept["task"], {k: v.encode("utf-8") for k, v in kept["files"].items()}
