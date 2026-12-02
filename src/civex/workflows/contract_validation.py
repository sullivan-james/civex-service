"""Validate a workflow's steps against the contracts of civex's built-in steps.

Runs at save time (WorkflowService.validate), when a workflow is installed
from the library, and again at run time (executor.run), so a workflow saved
against an older civex is caught on its next save or run.

Everything here works off `BuiltinStep`: its `Config`, `inputs` and `outputs`.
What's checked:

  * the plugin exists at all
  * `config` against the plugin's declared JSON Schema, plus a rejection of
    keys the schema doesn't name (see _check_config)
  * `inputs` keys against declared input names -- unknown rejected, required
    ones must be present
  * every `<step>.<output>` reference resolves to a real upstream step (or a
    declared workflow input) *and* to an output that step's plugin actually
    declares -- including references inside `if:` (CIVEX-129)
  * step ids are unique

What isn't, and can't be: the *values* flowing between steps. A step's
inputs at run time are live Python objects (a DataFrame, raw bytes, FileRef
dicts); IOSpec.type describes the shape a workflow author wires together,
and nothing is ever validated against it.

A step that declares `inputs`/`outputs` as None (the BuiltinStep default,
meaning "no contract declared") opts out of the name checks in that
direction -- but never out of config validation, which every plugin has by
virtue of having a Config model. See BuiltinStep.inputs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator

from civex.workflows.definition import REFUSED_PLUGIN_MESSAGE
from civex.workflows.conditions import ConditionError, condition_refs
from civex.workflows.pending import APPLY_STEP

if TYPE_CHECKING:
    from civex.workflows.builtins.base import BuiltinStep
    from civex.workflows.definition import StepDef, WorkflowDef

# The step-like id that manual-run inputs are exposed under; see
# executor.run()'s `initial_outputs`.
INPUT_STEP_ID = "__input__"
#: `__record__.<field>`: a field (or file) of the record the workflow runs on.
RECORD_STEP_ID = "__record__"


@dataclass
class ContractError:
    """One contract violation, with the step it belongs to broken out so a
    caller (e.g. the workflows API, CIVEX-109) can report per-step rather
    than parsing a step id back out of `message`.

    `step` is None only for violations that aren't about a single step --
    there are none of those today, but callers shouldn't assume it's always
    set.
    """

    step: str | None
    message: str


def _check_needs(
    wf: "WorkflowDef", step: "StepDef", registration: "BuiltinStep"
) -> list[ContractError]:
    """A step's plugin may not ask for more than the workflow's declared
    `needs.capabilities` (nothing is checked when none are declared)."""
    allowed = wf.needs.capabilities
    if allowed is None:
        return []
    extra = sorted(set(registration.capabilities) - set(allowed))
    if not extra:
        return []
    return [
        ContractError(
            step=step.id,
            message=f"Step '{step.id}' ({step.plugin}) needs {', '.join(extra)}, "
            "which the workflow's `needs.capabilities` doesn't list",
        )
    ]


def custom_code_refusal(step: "StepDef") -> str | None:
    """Why `step` is refused, or None: custom code is `run:` command steps
    only, so a plugin that isn't one of civex's own is not accepted (a
    `script:`/`cmd:` step or an image alone never parses: `StepRun`)."""
    if step.run is None:
        if not step.plugin.startswith("civex."):
            return f"Step '{step.id}' uses plugin '{step.plugin}': {REFUSED_PLUGIN_MESSAGE}"

    return None


def validate_workflow_contracts(
    wf: "WorkflowDef", plugins: Mapping[str, "BuiltinStep"]
) -> list[ContractError]:
    """Every contract violation in `wf`, each tagged with its step.

    Returns all of them rather than raising on the first: a workflow is
    typically saved by someone (or something -- the AI's save_workflow tool)
    that would otherwise have to fix one error, re-submit, and discover the
    next.
    """
    errors: list[ContractError] = []
    errors.extend(_check_unique_step_ids(wf))

    steps_by_id = {step.id: step for step in wf.steps}
    workflow_input_names = set(wf.inputs or {})

    for step in wf.steps:
        refusal = custom_code_refusal(step)
        if refusal:
            errors.append(ContractError(step=step.id, message=refusal))
            continue
        if step.run is not None:
            # A program step has no plugin contract to check against; its
            # inputs and `if` still have to name real steps.
            errors.extend(
                _check_input_references(
                    step, plugins, steps_by_id, workflow_input_names
                )
            )
            errors.extend(
                _check_condition(step, plugins, steps_by_id, workflow_input_names)
            )
            errors.extend(_check_for_each(step, steps_by_id))
            continue
        if step.plugin == APPLY_STEP:
            continue  # not a step: where the run saves what was proposed so far
        registration = plugins.get(step.plugin)
        if registration is None:
            errors.append(
                ContractError(
                    step=step.id,
                    message=f"Step '{step.id}' references unknown plugin '{step.plugin}'"
                    + _version_hint(step.plugin, plugins),
                )
            )
        else:
            errors.extend(_check_needs(wf, step, registration))
            errors.extend(_check_config(step, registration))
            errors.extend(_check_inputs(step, registration))
            errors.extend(
                _check_input_references(
                    step, plugins, steps_by_id, workflow_input_names
                )
            )
        errors.extend(
            _check_condition(step, plugins, steps_by_id, workflow_input_names)
        )

    return errors


def _version_hint(plugin: str, plugins: Mapping[str, "BuiltinStep"]) -> str:
    """What to say beside an unknown plugin id that is a built-in step written
    without its version (`civex.save_records`): the versions there are."""
    versions = sorted(p for p in plugins if p.startswith(plugin + "@"))
    if not versions:
        return ""
    return f" (built-in steps are named with their version: {', '.join(versions)})"


def _check_unique_step_ids(wf: "WorkflowDef") -> list[ContractError]:
    """Duplicate ids don't currently fail anywhere -- the executor's
    topological sort keys steps by id, so a duplicate silently drops a step
    rather than running it."""
    seen: set[str] = set()
    duplicates: list[str] = []
    for step in wf.steps:
        if step.id in seen and step.id not in duplicates:
            duplicates.append(step.id)
        seen.add(step.id)
    return [
        ContractError(step=sid, message=f"Step id '{sid}' is used more than once")
        for sid in duplicates
    ]


def _check_config(step: "StepDef", registration: "BuiltinStep") -> list[ContractError]:
    """Validate step.config against the plugin's declared config schema.

    Unknown keys are rejected on top of standard JSON Schema validation,
    which would otherwise accept them (Pydantic emits no
    `additionalProperties: false`, and JSON Schema's default is to allow
    extras). Catching a typo'd config key is most of the value of validating
    at all -- an ignored `fileds:` is exactly the failure that currently
    surfaces as a plugin doing nothing at run time. A plugin whose Config
    genuinely accepts arbitrary keys says so with `extra="allow"`, which
    emits `additionalProperties: true` and is honored here.
    """
    schema = registration.config_model.model_json_schema()

    # A setting given as `{from_field: x}` takes its value from the record at
    # run time: whatever its type, its form is what is checked, not its value.
    from_record = {
        key
        for key, value in step.config.items()
        if isinstance(value, dict) and "from_field" in value
    }
    errors_extra: list[ContractError] = []
    if step.plugin.partition("@")[0] == "civex.files":
        for key in ("source", "folder"):
            if key in from_record:
                errors_extra.append(
                    ContractError(
                        step=step.id,
                        message=f"Step '{step.id}' can't take '{key}' from a "
                        "field: what a Files step reads is chosen by whoever "
                        "writes or runs the workflow, not by a record's data",
                    )
                )
    if "provided" in step.inputs and any(
        s.name == "provided" for s in registration.inputs or []
    ):
        errors_extra.append(
            ContractError(
                step=step.id,
                message=f"Step '{step.id}' input 'provided' is filled in by "
                "civex from what is chosen when the workflow is run; "
                "don't connect it",
            )
        )
    errors = [
        ContractError(
            step=step.id, message=f"Step '{step.id}' config: {_format_schema_error(e)}"
        )
        for e in sorted(
            Draft202012Validator(schema).iter_errors(step.config),
            key=lambda e: list(e.path),
        )
        if not (e.path and e.path[0] in from_record)
    ]
    errors.extend(errors_extra)

    properties = schema.get("properties")
    if properties is not None and schema.get("additionalProperties") is not True:
        unknown = sorted(set(step.config) - set(properties))
        known = ", ".join(sorted(properties)) or "none"
        errors.extend(
            ContractError(
                step=step.id,
                message=(
                    f"Step '{step.id}' config has unknown key '{key}' for plugin "
                    f"'{step.plugin}' (accepts: {known}). Remove '{key}' from "
                    "this step's settings, or rename it to one of those."
                ),
            )
            for key in unknown
        )
    return errors


def _format_schema_error(error: Any) -> str:
    location = ".".join(str(part) for part in error.path)
    return f"{location}: {error.message}" if location else error.message


def _check_inputs(step: "StepDef", registration: "BuiltinStep") -> list[ContractError]:
    if registration.inputs is None:
        return []  # plugin declares no input contract
    declared = {spec.name for spec in registration.inputs}
    required = {spec.name for spec in registration.inputs if spec.required}
    known = ", ".join(sorted(declared)) or "none"
    errors = [
        ContractError(
            step=step.id,
            message=(
                f"Step '{step.id}' supplies unknown input '{name}' to plugin "
                f"'{step.plugin}' (accepts: {known})"
            ),
        )
        for name in sorted(set(step.inputs) - declared)
    ]
    errors.extend(
        ContractError(
            step=step.id,
            message=(
                f"Step '{step.id}' is missing required input '{name}' for plugin "
                f"'{step.plugin}'"
            ),
        )
        for name in sorted(required - set(step.inputs))
    )
    return errors


def _check_for_each(
    step: "StepDef", steps_by_id: Mapping[str, "StepDef"]
) -> list[ContractError]:
    if step.for_each is None:
        return []
    source = step.for_each.partition(".")[0]
    src = steps_by_id.get(source)
    problem = None
    if src is None:
        problem = f"`for_each` names unknown step '{source}'"
    elif src.id == step.id:
        problem = "`for_each` can't loop over the step's own output"
    elif src.run is not None and src.run.outputs:
        name = step.for_each.partition(".")[2]
        if name not in src.run.outputs:
            problem = (
                f"`for_each` names output '{name}', which step '{source}' "
                f"doesn't declare (it declares: {', '.join(src.run.outputs)})"
            )
    return (
        [ContractError(step=step.id, message=f"Step '{step.id}': {problem}")]
        if problem
        else []
    )


def _check_input_references(
    step: "StepDef",
    plugins: Mapping[str, "BuiltinStep"],
    steps_by_id: Mapping[str, "StepDef"],
    workflow_input_names: set[str],
) -> list[ContractError]:
    errors: list[ContractError] = []
    for input_name, ref in step.inputs.items():
        source, _, output_name = ref.partition(".")
        if not output_name:
            errors.append(
                ContractError(
                    step=step.id,
                    message=(
                        f"Step '{step.id}' input '{input_name}' must reference "
                        f"'step_id.output_name', got '{ref}'"
                    ),
                )
            )
            continue

        if source == RECORD_STEP_ID:
            continue
        if source == RECORD_STEP_ID:
            continue
        if source == INPUT_STEP_ID:
            if output_name not in workflow_input_names:
                known = ", ".join(sorted(workflow_input_names)) or "none declared"
                errors.append(
                    ContractError(
                        step=step.id,
                        message=(
                            f"Step '{step.id}' input '{input_name}' references "
                            f"'{ref}', but the workflow declares no input "
                            f"'{output_name}' (has: {known})"
                        ),
                    )
                )
            continue

        source_step = steps_by_id.get(source)
        if source_step is None:
            errors.append(
                ContractError(
                    step=step.id,
                    message=(
                        f"Step '{step.id}' input '{input_name}' references unknown "
                        f"step '{source}'"
                    ),
                )
            )
            continue

        # Whether the upstream step actually produces that output. Skipped
        # when its plugin is unknown (already reported against the step that
        # names it) or declares no output contract -- there's nothing to
        # check against.
        source_registration = plugins.get(source_step.plugin)
        if source_registration is None or source_registration.outputs is None:
            continue
        declared = {spec.name for spec in source_registration.outputs}
        if output_name not in declared:
            known = ", ".join(sorted(declared)) or "none"
            errors.append(
                ContractError(
                    step=step.id,
                    message=(
                        f"Step '{step.id}' input '{input_name}' references "
                        f"'{ref}', but step '{source}' ({source_step.plugin}) "
                        f"produces no output '{output_name}' (produces: {known})"
                    ),
                )
            )
    return errors


def _check_condition(
    step: "StepDef",
    plugins: Mapping[str, "BuiltinStep"],
    steps_by_id: Mapping[str, "StepDef"],
    workflow_input_names: set[str],
) -> list[ContractError]:
    """Same reference checks as `_check_input_references`, applied to
    `if:` -- an `if:` typo should fail at save time rather than surface as
    a run-time "step has not run yet" the first time that branch is hit."""
    if step.if_ is None:
        return []

    try:
        refs = condition_refs(step.if_)
    except ConditionError as e:
        return [ContractError(step=step.id, message=f"Step '{step.id}' 'if': {e}")]

    errors: list[ContractError] = []
    for source, output_name in refs:
        if source == RECORD_STEP_ID:
            continue
        if source == INPUT_STEP_ID:
            if output_name not in workflow_input_names:
                known = ", ".join(sorted(workflow_input_names)) or "none declared"
                errors.append(
                    ContractError(
                        step=step.id,
                        message=(
                            f"Step '{step.id}' 'if' references '{source}.{output_name}', "
                            f"but the workflow declares no input '{output_name}' "
                            f"(has: {known})"
                        ),
                    )
                )
            continue

        source_step = steps_by_id.get(source)
        if source_step is None:
            errors.append(
                ContractError(
                    step=step.id,
                    message=(
                        f"Step '{step.id}' 'if' references unknown step '{source}'"
                    ),
                )
            )
            continue

        source_registration = plugins.get(source_step.plugin)
        if source_registration is None or source_registration.outputs is None:
            continue
        declared = {spec.name for spec in source_registration.outputs}
        if output_name not in declared:
            known = ", ".join(sorted(declared)) or "none"
            errors.append(
                ContractError(
                    step=step.id,
                    message=(
                        f"Step '{step.id}' 'if' references '{source}.{output_name}', "
                        f"but step '{source}' ({source_step.plugin}) produces no "
                        f"output '{output_name}' (produces: {known})"
                    ),
                )
            )
    return errors
