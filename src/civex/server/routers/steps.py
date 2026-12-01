from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from civex.workflows.builtins import BUILTINS

router = APIRouter(prefix="/steps", tags=["steps"])


class StepIOSpec(BaseModel):
    name: str
    type: str
    required: bool
    description: str
    detail: bool = False


class StepInfo(BaseModel):
    """One built-in step's declared contract: `inputs`/`outputs` are None when
    it declares none in that direction, `[]` when it declares it has none."""

    id: str
    name: str
    description: str
    category: str
    capabilities: list[str]
    inputs: list[StepIOSpec] | None
    outputs: list[StepIOSpec] | None
    config_schema: dict[str, Any]


def _specs(specs: list | None) -> list[StepIOSpec] | None:
    return None if specs is None else [StepIOSpec(**asdict(s)) for s in specs]


@router.get("", response_model=list[StepInfo])
def list_steps():
    """civex's built-in steps, with their declared inputs, outputs and settings."""
    return [
        StepInfo(
            id=step.id,
            name=step.name,
            description=step.description,
            category=step.category,
            capabilities=list(step.capabilities),
            inputs=_specs(step.inputs),
            outputs=_specs(step.outputs),
            config_schema=step.Config.model_json_schema(),
        )
        for _, step in sorted(BUILTINS.items())
    ]
