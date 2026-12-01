"""Workflow authoring tools: list_workflows reads full source text via
WorkflowService.list_raw(); list_steps lists the built-in steps; save_workflow
validates via WorkflowService.validate() (no filesystem write -- these tools
only ever propose, the real write happens through the router once the user
approves)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from civex.workflows.builtins import BUILTINS
from civex.domain.exceptions import ValidationError
from civex.services.ai.tools.base import AiTool, AiToolContext


class ListWorkflowsTool(AiTool):
    name = "list_workflows"
    description = (
        "Read all workflow YAML files in the project. "
        "REQUIRED: call this before answering any question that mentions a workflow by name, "
        "asks what a workflow does, or asks about fields/steps related to a workflow. "
        "Never answer from memory — always read the actual files."
    )
    input_schema = {"type": "object", "properties": {}}

    def run(self, tool_input: dict, ctx: AiToolContext) -> Any:
        return ctx.workflow_svc.list_raw()


class ListStepsTool(AiTool):
    name = "list_steps"
    description = (
        "List civex's built-in steps with structured metadata -- id, category, and config_schema "
        "(the step's settings as JSON schema) -- useful for picking the right step and its config "
        "keys without guessing."
    )
    input_schema = {"type": "object", "properties": {}}

    def run(self, tool_input: dict, ctx: AiToolContext) -> Any:
        return {"registered": _registered()}


class GetWorkflowAuthoringGuideTool(AiTool):
    name = "get_workflow_authoring_guide"
    description = (
        "Returns the workflow YAML format spec, the complete built-in step reference, how to write a "
        "`run:` step, and the loop-prevention rules. REQUIRED: call this once before your "
        "first save_workflow call in a conversation — do not guess the YAML format or "
        "step settings from memory. No need to call it again later in the same conversation."
    )
    input_schema = {"type": "object", "properties": {}}

    def run(self, tool_input: dict, ctx: AiToolContext) -> Any:
        # Raw markdown, not JSON -- registry.dispatch() passes strings through
        # unchanged rather than re-encoding them. The built-in plugin
        # reference table is generated per call from the live registry
        # (CIVEX-144) rather than baked into the static template below, so
        # the AI can never be handed a stale signature for a plugin that
        # changed -- it's the same describe-derived contract list_plugins
        # and every other surface reads.
        reference = _format_builtin_reference(_registered())
        return WORKFLOW_AUTHORING_GUIDE.replace("{{BUILTIN_STEP_REFERENCE}}", reference)


class SaveWorkflowTool(AiTool):
    name = "save_workflow"
    description = (
        "Validate a workflow YAML and propose it for saving. "
        "The user will see a confirmation UI in the browser and must click 'Save' — no file is written until they do. "
        "Call this after generating and displaying the YAML. The user does not need to say 'save' first."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "stem": {
                "type": "string",
                "description": "Filename stem (letters, numbers, hyphens, underscores only). Example: 'read-sample-time'",
            },
            "content": {
                "type": "string",
                "description": "Complete workflow YAML content",
            },
        },
        "required": ["stem", "content"],
    }

    def run(self, tool_input: dict, ctx: AiToolContext) -> Any:
        stem = tool_input["stem"]
        content = tool_input["content"]
        try:
            ctx.workflow_svc.validate(stem, content)
        except ValidationError as e:
            return {"status": "error", "message": str(e)}
        return {"status": "proposed", "stem": stem, "content": content}


def _registered() -> list[dict]:
    """The built-in steps as `{id, name, category, config_schema, inputs,
    outputs}`, read from `BUILTINS`."""
    return [
        {
            "id": step.id,
            "name": step.name,
            "category": step.category,
            "config_schema": step.Config.model_json_schema(),
            "inputs": None if step.inputs is None else [asdict(i) for i in step.inputs],
            "outputs": (
                None if step.outputs is None else [asdict(o) for o in step.outputs]
            ),
        }
        for _, step in sorted(BUILTINS.items())
    ]


def _format_builtin_reference(registered: list[dict]) -> str:
    """One line per built-in plugin: id, config keys (with a trailing `?` on
    any key that has a default, i.e. isn't in the schema's `required` list),
    and declared input/output names -- generated from
    `BUILTINS` rather than hand-maintained, so this
    table can't silently drift from what a plugin's Config/inputs/outputs
    actually are the way the old hardcoded version could (CIVEX-144). Prose
    detail that isn't part of any plugin's declared contract (date_format
    token syntax, the loop-prevention rules, ...) stays hand-written below in
    ## Critical gotchas -- there's no other source of truth for those."""
    builtins = registered
    id_width = max((len(p["id"]) for p in builtins), default=0)
    lines = []
    for p in builtins:
        schema = p["config_schema"]
        required = set(schema.get("required") or [])
        config_keys = list((schema.get("properties") or {}).keys())
        segments = [p["id"].ljust(id_width)]
        if config_keys:
            rendered = [k if k in required else f"{k}?" for k in config_keys]
            segments.append("config: {" + ", ".join(rendered) + "}")
        if p["inputs"]:
            segments.append("inputs: " + ", ".join(s["name"] for s in p["inputs"]))
        if p["outputs"]:
            segments.append("outputs: " + ", ".join(s["name"] for s in p["outputs"]))
        lines.append("  ".join(segments))
    return "\n".join(lines)


# Returned by GetWorkflowAuthoringGuideTool rather than inlined in the system
# prompt on every request — it's only relevant when the model is actually
# about to draft a workflow, which is a minority of turns. The
# {{BUILTIN_STEP_REFERENCE}} placeholder is filled in per call by
# _format_builtin_reference() (CIVEX-144); everything else here is static
# process/format documentation with no other source of truth to read from.
WORKFLOW_AUTHORING_GUIDE = """## Workflow YAML format
```
name: string
description: string | null
record_schema: string | null   # required for auto-triggers; restricts manual runs to this schema
triggers:
  record_created:
    schema: SchemaName
    fields: [field1]           # omit to trigger on any field
  record_updated:
    schema: SchemaName
    fields: [field1]
  workflow_finished:           # start when another workflow finishes
    workflow: other-workflow   # its name (never this workflow's own)
    when: succeeded            # succeeded (default) | finished (either way); runs on its records
  where:                       # only records matching this filter start it by itself
    field: status              # (same shape as a view's filter; a run by hand ignores it)
    op: eq
    value: ready
steps:
  - id: unique-kebab-id        # must be unique; referenced as id.output_name
    plugin: civex.step_name@1  # built-in steps are named with their version
    config:
      key: value
    inputs:
      param_name: other_step.output_name
```

## Built-in steps (complete reference)
{{BUILTIN_STEP_REFERENCE}}

The built-in steps come in three groups, as the app shows them: Bring in (files, table),
Work out (value_from_filename), Save (save_records, set_fields). Always write the version
(`civex.save_records@1`); an unversioned id is the older version-0 step, which civex upgrades when
it loads the file (the old file is kept as .bak). A workflow naming a newer version than this civex
knows is refused ("needs a newer civex").

Notes not captured in the table above:
  civex.files: `source` is run (the person running the workflow chooses files, or a folder on
    this computer, each time: this replaces the old workflow-level `inputs:`), folder (`folder`,
    `glob`, `subfolders`; only on a computer, never a hub) or field (a file or file list field of
    the record the workflow runs on).
  civex.table: reads CSV, TSV or Excel from the `files` input (a files step, or
    `__record__.<file field>` for a file of the record). `table` is a pandas DataFrame.
  civex.save_records: give `rows` (a table) or `files`, not both. `if_exists` is update (change
    only the columns/file brought; a re-run changes nothing), skip (leave a matching record alone)
    or add_new (always make a new record). `match_on` lists the fields that make a row the same
    record (empty: the kind's unique key, else every row is new). For files: `filename_pattern` is
    a Python regex with one capture group giving the key, compared with the single `match_on`
    field; `file_field` is where the file goes (a file_list field gets the file added, once).
  civex.value_from_filename: output_type is "string"|"date"|"datetime"|"integer"|"float".
    date_format tokens: YYYY MM DD HH mm SS (NOT strftime — do not use %Y etc.).
    pattern is a Python regex; non-token chars are literal so [-_] matches separator alternatives.
  civex.set_fields: `fields` maps field names to values, a value being `{from_field: other_field}`
    to copy another field of the record. The `value` input (with `field`) and `updates` input
    take values worked out by earlier steps.
  Any setting of any step may be `{from_field: name}`: the value is read from that field of the
    record the workflow runs on, when the step runs. There is no step for reading a field.

## Custom code: `run:` steps
Custom plugins were removed; custom code is a `run:` step (shell commands run in the workflow's
own files, in an `image` when one is named):
```
  - id: compute
    run: |
      python3 tools/compute.py "$CIVEX_RECORDS"
```
What it changes it says with the `civex` command (`civex records set ID field=value`) or plain
files in `$CIVEX_OUT` (`set.json`: {"<record id>": {"field": value}}); stdout and stderr are the
log, exit 0 is a pass. Never write a `plugin:` other than a built-in one, and never a `script:`
or `cmd:` step: they are refused. Override the per-step time limit with `timeout: <seconds>`
(default 60 from [workflows].step_timeout in config.toml).

## Critical gotchas
1. Step IDs must be unique within a workflow. Use descriptive kebab-case, not "step1".
2. Input references: step_id.output_name (dot notation, no wrapping object).
3. record_updated fires on record creation too, but only for fields explicitly set to a non-null value.
   A trigger with fields: [my_field] will NOT fire on create if my_field was left null.
4. date_format in value_from_filename uses YYYY MM DD tokens — NOT strftime (%Y %m %d).
5. Typical table pipeline (CSV, TSV, Excel): table (config `field`: the file field) → save_records (`rows: <table step>.table`; set `match_on` to the key fields, or leave it empty to use the schema's unique key, so a re-run updates instead of duplicating).
6. save_records with files: config `filename_pattern` is a Python regex applied to the filename to extract the key; files come from a files step (`files: <step>.files`).
7. dataset="" in a step's config means "use the trigger record's collection" — leave empty unless targeting a different one.

## CIRCULAR LOOP PREVENTION — MANDATORY

Any workflow that uses set_fields, or any `run:` step that updates a record on the SAME schema
as its own trigger WILL cause an infinite loop UNLESS the record_updated trigger is field-restricted.

RULE: Whenever you generate a workflow that both:
  (a) triggers on record_updated (or record_created + record_updated), AND
  (b) writes back to the trigger record (via set_fields, or any `run:` step that changes the record)

You MUST add `fields: [<input_field_name>]` to the record_updated trigger so it only fires when the
INPUT field changes — never when the OUTPUT field is written.

CORRECT (safe — loop-proof):
  triggers:
    record_updated:
      schema: MySchema
      fields: [input_field]   ← fires only when input_field changes
  steps:
    - id: compute
      ...
    - id: save-result
      plugin: civex.set_fields@1
      config:
        fields: {output_field: ...}   ← writing output_field does NOT re-trigger because it's not in fields

WRONG (causes infinite loop — never generate this):
  triggers:
    record_updated:
      schema: MySchema
      # no fields filter — fires on ANY field change, including output_field writes

The runtime enforces a hard depth limit (MAX_JOB_DEPTH=10) that cuts runaway chains with a warning,
but that is a last-resort safety net — correct field scoping is the right solution.
Always apply the fields filter when a workflow writes back to its own trigger schema."""
