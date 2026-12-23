from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from civex.workflows.interface import Slot, described

router = APIRouter(prefix="/steps", tags=["steps"])


class StepInfo(BaseModel):
    """One built-in step's `step.yaml`: the ports it gets and gives, and the
    JSON Schema of its settings (`x-civex` says how to ask for one)."""

    id: str
    name: str
    description: str
    gets: list[Slot]
    gives: list[Slot]
    config_schema: dict[str, Any]


@router.get("", response_model=list[StepInfo])
def list_steps():
    """civex's built-in steps, with what they get, give and take as settings."""
    return described()
