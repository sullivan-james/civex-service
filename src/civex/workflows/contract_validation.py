"""Whether a workflow's steps fit together: checked when it is saved, tried or
installed from the library, so a wrong port name never reaches a run.

Steps run top to bottom and data flows only down, so one pass in order holds
every rule. A `uses:` step is held to its interface (`workflows.interface`),
the same way whether it is a built-in or a shared step; a `run:` step
declares its own ports. What is checked:

  * step ids and port names are unique (the workflow's `inputs` are ports
    given before the first step);
  * every port a step gets, or its `if:` reads, is given by a step above it:
    one given below is a forward reference, one given nowhere is undeclared;
  * a `uses:` step's slots: each one it is given exists, each required one is
    given, and the kinds match; `config` against the interface's schema;
  * `split:` cuts the one table the step gets;
  * the workflow's `outputs` name ports some step gives.

A step that reads the project live (a Records step, or `lookups: true`) below
a Save step is warned about: Saves are applied together when the run ends, so
it won't see this run's Saves.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator

from civex.workflows.conditions import ConditionError, condition_names
from civex.workflows.definition import Kind, StepDef, WorkflowDef
from civex.workflows.interface import InterfaceError, StepInterface, interface_for

RECORDS_STEP = "civex/records"
SAVE_STEP = "civex/save"

SAVES_NOT_SEEN = "it reads the project live, so this won't see this run's Saves"


@dataclass
class ContractError:
    """One problem, with the step it belongs to (None: the workflow's). A
    `warning` never stops a save."""

    step: str | None
    message: str
    level: Literal["error", "warning"] = "error"


@dataclass(frozen=True)
class GivenPort:
    """A port as the steps below see it: who gives it (None: the workflow's
    `inputs`), and its kind (None: from a step whose interface is wrong)."""

    step: str | None
    kind: Kind | None


def validate_workflow(wf: WorkflowDef, civex_dir: Path | None) -> list[ContractError]:
    """Every problem in `wf`, in step order. `civex_dir` is the project's
    `_civex/` folder, where shared steps are (None: none can be used)."""
    return _walk(wf, civex_dir)[1]


def given_ports(wf: WorkflowDef, civex_dir: Path | None) -> dict[str, GivenPort]:
    """Every port of `wf` by name, in the order they are given."""
    return _walk(wf, civex_dir)[0]


def errors_only(problems: list[ContractError]) -> list[ContractError]:
    return [p for p in problems if p.level == "error"]


def _walk(
    wf: WorkflowDef, civex_dir: Path | None
) -> tuple[dict[str, GivenPort], list[ContractError]]:
    problems: list[ContractError] = []
    ports: dict[str, GivenPort] = {
        name: GivenPort(None, i.type) for name, i in (wf.inputs or {}).items()
    }
    below = {port: s.id for s in wf.steps for port in s.gives}
    seen_ids: set[str] = set()
    saved_above = False

    for step in wf.steps:

        def problem(message: str, level: Literal["error", "warning"] = "error") -> None:
            problems.append(  # noqa: B023 - used within this iteration only
                ContractError(step.id, f"Step '{step.id}': {message}", level)
            )

        if step.id in seen_ids:
            problem("this id is used by an earlier step too")
        seen_ids.add(step.id)

        iface: StepInterface | None = None
        if step.uses is not None:
            try:
                iface = interface_for(step.uses, civex_dir)
            except InterfaceError as e:
                problem(str(e))

        def reach(port: str, what: str) -> GivenPort | None:
            if port in ports:
                return ports[port]
            if port in below:
                problem(
                    f"{what} '{port}' is given by step '{below[port]}' below "
                    "this one: data flows only down"
                )
            else:
                problem(f"{what} '{port}' isn't given by any step above, nor an input")
            return None

        got: dict[str, GivenPort | None] = {
            slot: reach(port, "the port") for slot, port in step.gets.items()
        }
        if iface is not None:
            _check_slots(step, iface, got, problem)
            _check_config(step, iface, problem)

        if step.if_ is not None:
            try:
                names = condition_names(step.if_)
            except ConditionError as e:
                problem(f"`if`: {e}")
                names = []
            for name in names:
                found = reach(name, "`if` reads")
                if found is not None and found.kind not in ("value", None):
                    problem(
                        f"`if` reads '{name}', a {found.kind}: it reads values only"
                    )

        if step.split is not None:
            tables = [g for g in got.values() if g is not None and g.kind == "table"]
            if len(tables) != 1:
                problem("`split` cuts the step's table, and it gets " + _count(tables))

        reads_live = step.uses == RECORDS_STEP or step.lookups
        if reads_live and saved_above:
            problem(SAVES_NOT_SEEN, "warning")
        saved_above = saved_above or step.uses == SAVE_STEP

        for port, kind in _gives(step, iface, problem).items():
            if port in ports:
                problem(
                    f"the port '{port}' is given above already: name it differently"
                )
                continue
            ports[port] = GivenPort(step.id, kind)

    for name in wf.outputs:
        if name not in ports:
            problems.append(
                ContractError(None, f"`outputs` names '{name}', which no step gives")
            )
    return ports, problems


def _count(tables: list[Any]) -> str:
    return "none" if not tables else f"{len(tables)} tables"


def _check_slots(
    step: StepDef,
    iface: StepInterface,
    got: dict[str, GivenPort | None],
    problem: Any,
) -> None:
    for slot_name, port in step.gets.items():
        slot = iface.slot("gets", slot_name)
        if slot is None:
            known = ", ".join(s.name for s in iface.gets) or "nothing"
            problem(f"{iface.name} gets no '{slot_name}' (it gets: {known})")
            continue
        given = got.get(slot_name)
        if given is not None and given.kind not in (None, slot.kind):
            problem(f"'{slot_name}' is a {slot.kind}, and '{port}' is a {given.kind}")
    for slot in iface.gets:
        if slot.required and slot.name not in step.gets:
            problem(f"{iface.name} needs '{slot.name}' ({slot.kind}): add it to `gets`")


def _gives(
    step: StepDef, iface: StepInterface | None, problem: Any
) -> dict[str, Kind | None]:
    """The ports `step` gives, with their kinds."""
    if step.run is not None:
        return {port: p.kind for port, p in step.gives.items()}
    if iface is None:
        return {port: None for port in step.gives}
    if not step.gives:
        return {s.name: s.kind for s in iface.gives}
    out: dict[str, Kind | None] = {}
    for port, p in step.gives.items():
        slot = iface.slot("gives", p.slot or port)
        if slot is None:
            known = ", ".join(s.name for s in iface.gives) or "nothing"
            problem(f"{iface.name} gives no '{p.slot or port}' (it gives: {known})")
        elif p.kind is not None and p.kind != slot.kind:
            problem(f"'{port}' is a {slot.kind}, not a {p.kind}")
        out[port] = slot.kind if slot is not None else None
    return out


def _check_config(step: StepDef, iface: StepInterface, problem: Any) -> None:
    """`config` against the interface's JSON Schema. A key the schema doesn't
    name is refused too (JSON Schema allows extras by default), unless the
    schema says `additionalProperties: true`: an ignored, misspelt key is
    exactly the step that silently does nothing."""
    schema = iface.config
    if schema is None:
        if step.config:
            problem(f"{iface.name} takes no `config`")
        return
    for e in sorted(
        Draft202012Validator(schema).iter_errors(step.config),
        key=lambda e: list(e.path),
    ):
        where = ".".join(str(part) for part in e.path)
        problem(f"config: {where}: {e.message}" if where else f"config: {e.message}")
    properties = schema.get("properties")
    if properties is not None and schema.get("additionalProperties") is not True:
        known = ", ".join(sorted(properties)) or "none"
        for key in sorted(set(step.config) - set(properties)):
            problem(f"config has no '{key}' (it takes: {known})")
