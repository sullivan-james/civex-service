"""What helps someone write a workflow: sample records to try it on, types of
a schema for a step's code.

Nothing here runs a step by itself: trying goes through `trial.try_workflow`
(the real executor in a transaction that is always rolled back).
"""

from __future__ import annotations

from typing import TYPE_CHECKING


from civex.domain.dtos import RecordDTO
from civex.domain.exceptions import ValidationError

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
