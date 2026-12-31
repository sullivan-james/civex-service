"""Shared helpers for AiTool implementations: JSON error/proposal envelope
builders, and the validate-then-rollback pattern act tools use to check a
proposal against real service validation without persisting it (CIVEX-49).
"""

from __future__ import annotations

import json
from abc import abstractmethod
from typing import Any
from urllib.parse import quote

from civex.domain.exceptions import CivexError
from civex.domain.dtos import RecordDTO
from civex.services.ai.tools.base import AiTool, AiToolContext


def tool_error(message: str) -> str:
    return json.dumps({"status": "error", "message": message})


def q(v: Any) -> str:
    return quote(str(v), safe="")


def record_or_none(ctx: AiToolContext, rid: str):
    try:
        return ctx.record_svc.get(str(rid))
    except Exception:
        return None


def record_summary(r) -> dict:
    """Compact, file-safe view of a record for tool results (ids + field data)."""
    data: dict[str, Any] = {}
    for k, v in r.data.items():
        if isinstance(v, dict) and "sha256" in v:
            data[k] = f"<file: {v.get('filename', 'unknown')}>"
        elif isinstance(v, list) and v and isinstance(v[0], dict) and "sha256" in v[0]:
            data[k] = [f"<file: {f.get('filename', 'unknown')}>" for f in v]
        else:
            data[k] = v
    return {"id": str(r.id), "schema": r.schema_name, "data": data}


def propose(
    action: str,
    summary: str,
    method: str,
    path: str,
    *,
    body: dict | None = None,
    destructive: bool = False,
    preview: dict | None = None,
) -> str:
    request: dict[str, Any] = {"method": method, "path": path}
    if body is not None:
        request["body"] = body
    out: dict[str, Any] = {
        "status": "proposed",
        "action": action,
        "summary": summary,
        "destructive": destructive,
        "request": request,
    }
    if preview is not None:
        out["preview"] = preview
    return json.dumps(out)


class Refused(Exception):
    """Why an act tool proposes nothing, told to the model."""


class ActTool(AiTool):
    """A tool that proposes a change: `run` answers with the proposal, or with
    what it was refused for."""

    mutating = True

    def run(self, tool_input: dict[str, Any], ctx: AiToolContext) -> str:
        try:
            return self.propose_from(tool_input, ctx)
        except Refused as e:
            return tool_error(str(e))

    @abstractmethod
    def propose_from(self, tool_input: dict[str, Any], ctx: AiToolContext) -> str: ...


def validate_via(ctx: AiToolContext, fn, *args, **kwargs) -> None:
    """Call a real service method inside ctx.validation_scope() -- a SQL
    SAVEPOINT that's always rolled back on exit, success or failure. What it
    refuses is `Refused`."""
    try:
        with ctx.validation_scope():
            fn(*args, **kwargs)
    except (CivexError, ValueError) as e:
        raise Refused(str(e)) from e


def schema_names(ctx: AiToolContext) -> set[str]:
    return {s.name for s in ctx.schema_svc.list_all()}


def collection_names(ctx: AiToolContext) -> set[str]:
    return {d.name for d in ctx.collection_svc.list_all(with_count=False)}


def need_schema(ctx: AiToolContext, name: str) -> None:
    if name not in schema_names(ctx):
        raise Refused(f"Schema '{name}' does not exist.")


def need_collection(ctx: AiToolContext, name: str) -> None:
    if name not in collection_names(ctx):
        raise Refused(f"Collection '{name}' does not exist.")


def need_record(ctx: AiToolContext, rid: str) -> RecordDTO:
    if (record := record_or_none(ctx, rid)) is None:
        raise Refused(f"Record '{rid}' not found.")
    return record


def given(tool_input: dict[str, Any], *names: str) -> dict[str, Any]:
    """Those of `names` the model gave a value for."""
    return {k: tool_input[k] for k in names if tool_input.get(k) is not None}


def filled(tool_input: dict[str, Any], *names: str) -> dict[str, Any]:
    """Those of `names` the model gave something in."""
    return {k: tool_input[k] for k in names if tool_input.get(k)}
