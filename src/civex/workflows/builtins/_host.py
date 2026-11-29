"""What the built-ins read of the project, as the plain dicts they work on."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from civex.domain.exceptions import PluginExecutionError

from civex.workflows.workflow_context import WorkflowContext


def context_record(ctx: WorkflowContext) -> dict[str, Any]:
    return ctx.get_context_record().to_dict()


def context_dataset_name(ctx: WorkflowContext) -> str:
    return ctx.get_context_dataset().name


def schema_dict(ctx: WorkflowContext, name: str) -> dict[str, Any]:
    """A schema with its live fields, inherited ones included."""
    dto = ctx.get_schema(name)
    fields = [f.to_dict() for f in ctx.schema_fields(dto.name)]
    return {**dto.to_dict(), "fields": fields}


def file_path(ctx: WorkflowContext, sha256: str) -> Path:
    """A read-only copy of a stored file in the run's folder (made once per
    run: asked again, the same copy). A copy, never a link: a step writing to
    it must not change what is stored."""
    if ctx.run_dir is None:
        raise PluginExecutionError(
            "this run has no folder to put files in", kind="protocol_error"
        )
    dest = Path(ctx.run_dir) / "files" / sha256
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        ctx.copy_file(sha256, dest)
        dest.chmod(0o444)
    return dest
