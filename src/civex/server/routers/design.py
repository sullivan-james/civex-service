"""A project's design (its schemas, fields and collections) as a document,
the changes that would bring it to another version of a design, and making
some of them (`domain/design`, `services/design_service.py`).

  GET  /design          this project's design, with ids
  POST /design/changes  what turns `base` (default: this design) into `wanted`,
                        harmful changes with the records here they could affect
  POST /design/apply    make the changes named by `keys`

Only for someone who can see every collection: a design names them all, and
the counts reach every record. Making a change takes what a person's edit of
it takes (changing the structure; removing a field also deleting).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from civex.context import AppContext
from civex.server.deps import get_ctx, reads_whole_project
from civex.server.models import (
    DesignApplyResponse,
    DesignChangeResponse,
    DesignChangesResponse,
)

router = APIRouter(tags=["design"], dependencies=[reads_whole_project()])


class DesignChangesRequest(BaseModel):
    wanted: dict[str, Any] = Field(description="The design to compare with.")
    base: dict[str, Any] | None = Field(
        default=None,
        description="The design this project is at, in `wanted`'s terms "
        "(default: this project's own).",
    )


class DesignApplyRequest(DesignChangesRequest):
    keys: list[str] = Field(
        description="The changes to make (`key`s from /design/changes)."
    )


@router.get("/design", response_model=dict[str, Any])
def get_design(ctx: AppContext = Depends(get_ctx, scope="function")) -> dict[str, Any]:
    return ctx.design_svc.current()


@router.post("/design/changes", response_model=DesignChangesResponse)
def design_changes(
    body: DesignChangesRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> DesignChangesResponse:
    found = ctx.design_svc.changes(body.base, body.wanted)
    return DesignChangesResponse(changes=[DesignChangeResponse.of(c) for c in found])


@router.post("/design/apply", response_model=DesignApplyResponse)
def design_apply(
    body: DesignApplyRequest, ctx: AppContext = Depends(get_ctx, scope="function")
) -> DesignApplyResponse:
    result = ctx.design_svc.apply(body.base, body.wanted, body.keys)
    return DesignApplyResponse(**result.to_dict())
