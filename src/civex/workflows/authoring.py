"""What helps someone write a workflow: sample records to try it on, types of
a schema for a step's code, saved test cases, and starting points.

Nothing here runs a step by itself: trying goes through `trial.try_workflow`
(the real executor in a transaction that is always rolled back).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from civex.domain.dtos import RecordDTO
from civex.domain.exceptions import NotFoundError, ValidationError

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.workflows.definition import WorkflowDef


def trigger_schema(wf: WorkflowDef) -> str | None:
    """The kind of record a workflow is for: its `record_schema`, else the
    schema of its first record trigger."""
    if wf.record_schema:
        return wf.record_schema
    t = wf.triggers
    for trigger in (t.record_created, t.record_updated) if t else ():
        if trigger is not None:
            return trigger.schema_name
    return None


def sample_records(ctx: AppContext, wf: WorkflowDef, n: int) -> list[RecordDTO]:
    """Up to `n` of the records the workflow is for, most recently changed first."""
    schema = trigger_schema(wf)
    if schema is None:
        raise ValidationError(
            "This workflow doesn't say what kind of record it is for "
            "(`record_schema` or a record trigger), so there is nothing to sample."
        )
    return ctx.record_svc.recently_changed(schema, limit=n)


# -- types for a step's code -------------------------------------------------

_PY = {
    "string": "str", "text": "str", "integer": "int", "float": "float",
    "boolean": "bool", "date": "str", "datetime": "str", "file": "dict",
}  # fmt: skip
_TS = {
    "string": "string", "text": "string", "integer": "number", "float": "number",
    "boolean": "boolean", "date": "string", "datetime": "string", "file": "FileRef",
}  # fmt: skip


def schema_types(ctx: AppContext, schema_name: str, language: str = "python") -> str:
    """Source text typing a record of `schema_name`: a `TypedDict` for Python
    or an `interface` for TypeScript, one entry per live field (an unknown
    type is `Any`), for the editor's completion and a step author's checks."""
    if language not in ("python", "typescript"):
        raise ValidationError("language is 'python' or 'typescript'")
    schema = ctx.schema_svc.get(schema_name)
    fields = [rf.field for rf in ctx.schema_svc.collect_fields(schema)]
    cls = "".join(p.capitalize() for p in schema_name.replace("-", "_").split("_"))
    if language == "python":
        lines = [
            "from typing import Any, TypedDict",
            "",
            f"class {cls}(TypedDict, total=False):",
        ]
        lines += [f"    {f.name}: {_PY.get(f.dtype, 'Any')}" for f in fields] or [
            "    pass"
        ]
        return "\n".join(lines) + "\n"
    lines = ["interface FileRef { sha256: string; filename: string; size: number }", ""]
    lines += [f"interface {cls} {{"]
    lines += [f"  {f.name}?: {_TS.get(f.dtype, 'any')};" for f in fields]
    return "\n".join([*lines, "}"]) + "\n"


# -- saved test cases ----------------------------------------------------------


@dataclass
class TestCase:
    __test__ = False  # not a pytest class

    name: str
    fields: dict[str, Any]
    expect: dict[str, Any]
    schema: str | None = None
    collection: str | None = None


@dataclass
class CaseResult:
    name: str
    ok: bool
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "problems": self.problems}


def tests_path(civex_dir: Path, stem: str) -> Path:
    """Where a workflow's saved test cases live: `_civex/workflow-tests/<stem>.yaml`
    (not beside the workflow, whose folder is read as workflows)."""
    return civex_dir / "workflow-tests" / f"{stem}.yaml"


def parse_cases(text: str) -> list[TestCase]:
    raw = yaml.safe_load(text) or []
    if not isinstance(raw, list):
        raise ValidationError("test cases are a list")
    out = []
    for i, c in enumerate(raw):
        if not isinstance(c, dict) or not isinstance(c.get("expect"), dict):
            raise ValidationError(f"test case {i + 1} needs `expect:` (field: value)")
        out.append(
            TestCase(
                name=str(c.get("name") or f"case {i + 1}"),
                fields=dict(c.get("fields") or {}),
                expect=c["expect"],
                schema=c.get("schema"),
                collection=c.get("collection"),
            )
        )
    return out


def run_cases(
    ctx: AppContext, wf: WorkflowDef, cases: list[TestCase]
) -> list[CaseResult]:
    """Each case: a record with the case's fields is made, the workflow tried on
    it, and what the record would hold after is compared with `expect`. All of
    it is undone; nothing is kept."""
    from civex.workflows.trial import try_workflow

    results: list[CaseResult] = []
    default_schema = trigger_schema(wf)
    for case in cases:
        schema = case.schema or default_schema
        collection = case.collection
        if collection is None:
            every = ctx.dataset_svc.list_all()
            if len(every) != 1:
                results.append(
                    CaseResult(
                        case.name, False, ["say which `collection:` the record goes in"]
                    )
                )
                continue
            collection = every[0].name
        problems: list[str] = []
        try:
            with ctx.validation_scope():
                if schema is None:
                    raise ValidationError("no `schema:` and none to infer")
                record = ctx.record_svc.add(collection, schema, case.fields)
                trial = try_workflow(ctx, wf, str(record.id))
                if not trial.ok:
                    problems.append(
                        f"the workflow failed: {(trial.error or {}).get('message')}"
                    )
                after = dict(record.data)
                for change in trial.changes:
                    if change.record_id == str(record.id):
                        after.update({f.field: f.after for f in change.fields})
                for name, want in case.expect.items():
                    got = after.get(name)
                    if got != want:
                        problems.append(f"{name}: expected {want!r}, got {got!r}")
        except (ValidationError, NotFoundError) as e:
            problems.append(str(e))
        results.append(CaseResult(case.name, not problems, problems))
    return results


# -- starting points -----------------------------------------------------------


@dataclass
class Template:
    id: str
    title: str
    description: str
    workflow: str  # the YAML, with {schema}/{field} placeholders left for the author
    script: str | None = None  # a step script it uses, saved as steps/<id>.py


TEMPLATES: list[Template] = [
    Template(
        "clean-text",
        "Clean a text field",
        "Trim spaces and tidy a text field when a record is saved.",
        """name: clean-text
description: Trim spaces from a text field.
triggers:
  record_updated: {schema: SCHEMA, fields: [FIELD]}
steps:
  - id: clean
    run: {script: steps/clean-text.py, image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016, params: {field: FIELD}}
""",
        """# /// script
# dependencies = ["civex-plugin-sdk"]
# ///
from civex_plugin_sdk.step import step


@step
def run(rec, params):
    field = params["field"]
    value = rec[field]
    if isinstance(value, str) and value != value.strip():
        rec[field] = " ".join(value.split())
""",
    ),
    Template(
        "compute-field",
        "Work out a field from others",
        "Set a field to a value worked out from the record's other fields.",
        """name: compute-field
triggers:
  record_created: {schema: SCHEMA}
steps:
  - id: compute
    run: {script: steps/compute-field.py, image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016}
""",
        """# /// script
# dependencies = ["civex-plugin-sdk"]
# ///
from civex_plugin_sdk.step import step


@step
def run(rec):
    f = rec.fields
    rec.total = (f.get("width") or 0) * (f.get("height") or 0)  # your formula
""",
    ),
    Template(
        "validate-rules",
        "Check a rule and flag records",
        "Write a note into a field when a rule is broken.",
        """name: validate-rules
triggers:
  record_updated: {schema: SCHEMA}
steps:
  - id: check
    run: {script: steps/validate-rules.py, image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016}
""",
        """# /// script
# dependencies = ["civex-plugin-sdk"]
# ///
from civex_plugin_sdk.step import step


@step
def run(rec):
    ok = (rec.fields.get("value") or 0) >= 0
    rec.problem = "" if ok else "value must not be negative"
""",
    ),
    Template(
        "call-webhook",
        "Tell another service",
        "Post a record's fields to a web address when it is created "
        "(needs a host that allows the network: set `needs.network`).",
        """name: call-webhook
runs_on: server
needs:
  network: [example.org]
triggers:
  record_created: {schema: SCHEMA}
steps:
  - id: post
    run: {script: steps/call-webhook.py, image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016, params: {url: "https://example.org/hook"}}
""",
        """# /// script
# dependencies = ["civex-plugin-sdk"]
# ///
import json
import urllib.request

from civex_plugin_sdk.step import step


@step
def run(rec, params):
    body = json.dumps(rec.fields, default=str).encode()
    req = urllib.request.Request(params["url"], body, {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10)
""",
    ),
    Template(
        "nightly-export",
        "Nightly summary",
        "Every night at 02:00 UTC, count the records and log it.",
        """name: nightly-export
runs_on: server
triggers:
  schedule: {cron: "0 2 * * *"}
  record_updated: {schema: SCHEMA}
batch: true
steps:
  - id: summarise
    run: {script: steps/nightly-export.py, image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016}
""",
        """# /// script
# dependencies = ["civex-plugin-sdk"]
# ///
from civex_plugin_sdk.step import step


@step(batch=True)
def run(records):
    print(f"{len(records)} records")
""",
    ),
    Template(
        "resample-audio",
        "Resample attached audio (sox)",
        "Run an existing program, sox, on each record's audio file and keep the "
        "16 kHz result in another file field.",
        """name: resample-audio
triggers:
  record_created: {schema: SCHEMA}
steps:
  - id: resample
    run:
      image: ghcr.io/example/sox@sha256:REPLACE_WITH_DIGEST
      files: [audio]
      cmd: [sox, "{in.audio}", "{out.audio16k}", rate, "{param.hz}"]
      outputs: {audio16k: wav}
      params: {hz: 16000}
""",
    ),
    Template(
        "classify-with-a-model",
        "Classify with a model per group",
        "Each selection is classified with a model file chosen by a field of the "
        "encounter above it (here its location), kept in a separate collection. "
        "The model is loaded once per location.",
        """name: classify-with-a-model
triggers:
  record_created: {schema: SCHEMA}
batch: true
steps:
  - id: classify
    run:
      script: steps/classify-with-a-model.py
      image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
      context: {location: encounter.location}
      lookup:
        model:
          from: classifiers
          where: {location: "{context.location}"}
          file: model_file
          missing: skip
      group_by: context.location
""",
        """# /// script
# dependencies = ["civex-plugin-sdk"]
# ///
from civex_plugin_sdk.step import step


@step(batch=True)
def run(records):
    # Every record in the batch shares one location, so one model.
    model_path = records[0].lookup["model"]
    model = model_path.read_bytes()  # load your classifier here, once
    for rec in records:
        rec.label = f"{len(model)} bytes of model for {rec.context['location']}"
""",
    ),
    Template(
        "summarise-collection",
        "Summarise a collection",
        "Count records by a field once a day.",
        """name: summarise-collection
runs_on: server
triggers:
  schedule: {cron: "0 6 * * *"}
steps:
  - id: summarise
    run: {script: steps/summarise-collection.py, image: python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016}
""",
        """# /// script
# dependencies = ["civex-plugin-sdk"]
# ///
from collections import Counter

from civex_plugin_sdk.step import step


@step(batch=True)
def run(records):
    print(dict(Counter(r.fields.get("category") for r in records)))
""",
    ),
]


def template(template_id: str) -> Template:
    for t in TEMPLATES:
        if t.id == template_id:
            return t
    raise NotFoundError(f"No template '{template_id}'")
