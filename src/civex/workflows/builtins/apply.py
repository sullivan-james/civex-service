from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from civex.workflows.builtins.base import BuiltinStep, IOSpec
from civex.workflows.builtins.hints import says
from civex.workflows.pending import APPLY_STEP
from civex.workflows.workflow_context import WorkflowContext


class Step(BuiltinStep):
    id = APPLY_STEP
    name = "Save to record"
    description = (
        "Save to the record what the code steps above made. Until this step, "
        "nothing they change is written."
    )
    category = "save"
    capabilities: list[str] = []
    inputs: list[IOSpec] = []
    outputs = [
        IOSpec(name="records_set", type="number", description="Records changed."),
        IOSpec(name="records_created", type="number", description="Records made."),
        IOSpec(name="records_deleted", type="number", description="Records deleted."),
    ]

    class Config(BaseModel):
        model_config = ConfigDict(
            json_schema_extra=says("Saves what the steps above made.")
        )

    def invoke(
        self, inputs: dict[str, Any], config: Any, ctx: WorkflowContext
    ) -> dict[str, Any]:
        return ctx.pending.apply(ctx)
