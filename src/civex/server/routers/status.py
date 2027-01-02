from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from civex.context import AppContext
from civex.domain.features import FEATURES
from civex.project import Project
from civex.server.deps import current_project, get_ctx
from civex.server.models import DBStatusResponse

router = APIRouter(prefix="/status", tags=["status"])


@router.get("/db", response_model=DBStatusResponse)
def db_status(ctx: AppContext = Depends(get_ctx, scope="function")) -> DBStatusResponse:
    """
    Tests the database connection with a live round-trip. A bare
    Depends(get_ctx, scope="function") isn't enough on its own — SQLAlchemy Sessions connect
    lazily, so building the context doesn't prove a query would actually
    succeed. A failure here is caught by get_ctx() the same as any other
    route's query (auto-recovers a docker-managed container when possible).
    """
    ctx._session.execute(text("SELECT 1"))
    return DBStatusResponse(ok=True)


class FeaturesResponse(BaseModel):
    features: list[str] = Field(
        description="What this server does for this project, by name "
        "(see `all`). The app hides what isn't here."
    )
    all: dict[str, str] = Field(
        description="Every feature a civex server may offer, with what it means."
    )


@router.get("/features", response_model=FeaturesResponse)
def features(project: Project = Depends(current_project)) -> FeaturesResponse:
    """What this server does for this project: drives, workflows on this
    machine, a terminal, updates and so on. A hosted project has fewer; the
    app reads this once and shows only what applies."""
    return FeaturesResponse(features=sorted(project.features), all=dict(FEATURES))


class LastRunResponse(BaseModel):
    ended_unexpectedly_at: str | None = Field(
        description="When the last run of this server ended without stopping "
        "cleanly (UTC, from its log); null if it stopped cleanly. Given once: "
        "asking clears it."
    )


@router.post("/last-run", response_model=LastRunResponse)
def last_run() -> LastRunResponse:
    """Whether the last run of this server ended unexpectedly. The app asks
    when it opens and says so once; a second ask answers null."""
    from civex import crash
    from civex.config import find_project_root

    root = find_project_root()
    return LastRunResponse(
        ended_unexpectedly_at=crash.take_unexpected_stop(
            root / "_civex" if root else None
        )
    )
