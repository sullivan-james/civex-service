"""Workflow authoring tools: list_workflows reads full source text via
WorkflowService.list_raw(); list_steps lists the built-in steps; save_workflow
validates via WorkflowService.validate() (no filesystem write -- these tools
only ever propose, the real write happens through the router once the user
approves)."""

from __future__ import annotations

from typing import Any

from civex.workflows.interface import described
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
        "List civex's built-in steps with structured metadata -- id, gets, gives, and config_schema "
        "(the step's settings as JSON schema) -- useful for picking the right step and its config "
        "keys without guessing."
    )
    input_schema = {"type": "object", "properties": {}}

    def run(self, tool_input: dict, ctx: AiToolContext) -> Any:
        return {"registered": described()}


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
        # unchanged rather than re-encoding them. The built-in step
        # reference is generated per call from the live registry
        # (CIVEX-144) rather than baked into the static template below, so
        # the AI can never be handed a stale signature for a step that
        # changed.
        reference = _format_builtin_reference(described())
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


def _format_builtin_reference(steps: list[dict]) -> str:
    """One line per built-in step: its id, config keys and ports, a `?` on each
    that may be left out. Read from the steps' own `step.yaml`, so it can't
    drift from what they take (CIVEX-144)."""
    width = max(len(s["id"]) for s in steps)
    lines = []
    for s in steps:
        schema = s["config_schema"]
        needed = set(schema.get("required") or [])
        parts = [s["id"].ljust(width)]
        if keys := [k if k in needed else f"{k}?" for k in schema["properties"]]:
            parts.append("config: {" + ", ".join(keys) + "}")
        for side in ("gets", "gives"):
            if ports := [p["name"] + "?" * (not p["required"]) for p in s[side]]:
                parts.append(f"{side}: " + ", ".join(ports))
        lines.append("  ".join(parts))
    return "\n".join(lines)


# Returned by GetWorkflowAuthoringGuideTool rather than inlined in the system
# prompt on every request — it's only relevant when the model is actually
# about to draft a workflow, which is a minority of turns. The
# {{BUILTIN_STEP_REFERENCE}} placeholder is filled in per call by
# _format_builtin_reference() (CIVEX-144); everything else here is static
# process/format documentation with no other source of truth to read from.
WORKFLOW_AUTHORING_GUIDE = """## Workflow YAML format
```
format: 2                      # always
name: string
description: string            # optional
enabled: false                 # a new workflow starts off; the user turns it on
environment:                   # needed when a step has `run:`
  image: python:3.12-slim
  layers: [pip install pandas] # optional; one command line each
permissions:                   # optional
  network: {steps: [api.example.org]}  # none (default), any, or a list of sites
  secrets: [API_KEY]           # variables of those names; on a host only
  review: true                 # hold what it would save until someone approves
triggers:                      # also says which kind of record the workflow is for
  record_created: {schema: SchemaName}
  record_updated:
    schema: SchemaName
    fields: [field1]           # only when one of these changed
  schedule: {cron: "0 2 * * *", schema: SchemaName}  # UTC; on a host only
  workflow_finished: {workflow: other-workflow, when: succeeded}  # or finished
  where: {field: status, op: eq, value: ready}  # filters every start by itself
inputs:                        # what a person gives when starting it
  scans: {type: files, label: Scans}
  cutoff: {type: value, label: Cutoff, default: 40}
steps:                         # run top to bottom
  - id: unique-id
    name: What it is called on screen
    uses: civex/records        # a built-in step, with its `config`
    config: {key: value}
    gets: {slot: port}         # or [port] when the names are the same
  - id: another-id
    run: python3 work.py       # or a program: ONE command line, no `config`
    gets: [port]
    gives: {result: table}     # each with its kind: table | files | value
```

Data flows down through named ports. A step gets only what `inputs` or a step above
gives, and each port name is given once in a workflow. A built-in step gives its ports
under their own names; rename one with `gives: {plates: {slot: records}}`.
`{kind: table, keep: true}` keeps an output for people to download from the run's page.
`if: score > 0.5` on a step runs it only when that is true of a value given above.

## Built-in steps (complete reference; `?` may be left out)
{{BUILTIN_STEP_REFERENCE}}

- civex/records: with no `schema`, reads the records the run is about. `records` has an
  `id` column and one per field; a file's cell is its path in the `files` port.
- civex/save: THE ONLY STEP THAT CHANGES RECORDS. All of a run's saves happen together
  when it ends, and none if a step fails. A row changes the record its `id` column names,
  or the one that agrees on `match_on`; with neither it makes a new one. `if_exists` is
  update, skip or add_new. An empty cell changes nothing. `value` goes in `value_field`;
  `fields` are fixed values. For files without a table, give `file_field` and either
  `if_exists: add_new` or `match_on` with a `filename_pattern` (a regex with one group).
- civex/value_from_filename: reads ONE file's name and refuses a run about several
  records. For many, read the names from the records table in a script. `date_format`
  uses YYYY MM DD HH mm SS, never strftime codes.
- civex/table reads CSV, TSV or Excel from `files`.

## Programs (`run:` steps)
The command runs in the workflow's own folder of files. It reads `in/` and writes `out/`:
  table: `in/NAME.csv` (heading row); it writes `out/NAME.csv` and `out/NAME.types.csv`,
    a CSV with the headings name,dtype (string, integer, float, boolean, date, datetime, file)
  files: the folder `in/NAME/` or `out/NAME/`
  value: one line in `in/NAME.txt` or `out/NAME.txt`
A line in `out/warnings.txt` is a warning; exit code 0 is a success. A run may be about many
records, so loop over the table's rows. Give the `id` column back so Save knows each
record. `lookups: true` lets it use `civex records find|get` and `civex file get`, read only.
save_workflow saves the YAML only: show the user each script, and say to add it to the
workflow's files in the app.

## A complete example
```yaml
format: 2
name: grade-samples
enabled: false
environment: {image: python:3.12-slim}
triggers:
  record_updated: {schema: sample, fields: [score]}
steps:
  - id: read
    uses: civex/records
    config: {fields: [score]}
  - id: grade
    run: python3 grade.py
    gets: [records]
    gives: {grades: table}     # out/grades.csv, with the columns id and grade
  - id: save
    uses: civex/save
    gets: {rows: grades}
```

A spreadsheet in a file field, as records: civex/records (config `fields: [sheet]`), then
civex/table (`gets: [files]`), then civex/save (`gets: {rows: table}`, with `schema` and
`match_on`, so a re-run updates instead of adding again).

## Never make a loop
A workflow that saves to the kind of record that triggers it starts itself again, unless
its record_updated trigger lists `fields` and none of them is a field it saves. ALWAYS list
them, as above: `score` starts it, and it saves `grade`. Creating a record also fires
record_updated for each field given a value. Civex stops a chain after 10 runs, but that is
only a safety net."""
