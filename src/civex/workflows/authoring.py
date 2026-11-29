"""What helps someone write a workflow: sample records to try it on, types of
a schema for a step's code, and saved test cases.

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
