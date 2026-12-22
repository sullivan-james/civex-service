"""A step looked up by id and called the way the built-in step tests do:
`get_step(id).invoke(inputs, config, ctx)` answers a `StepResult`."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from civex.workflows.builtins import BUILTINS, run_builtin


@dataclass
class StepResult:
    outputs: dict[str, Any]
    logs: list[str] = field(default_factory=list)
    error: Any = None


class _Called:
    def __init__(self, step: Any) -> None:
        self._step = step
        self.config_model = step.Config
        self.inputs = step.inputs
        self.outputs = step.outputs
        self.id = step.id
        self.name = step.name
        self.description = step.description
        self.category = step.category
        self.capabilities = step.capabilities

    def invoke(self, inputs: dict, config: Any, ctx: Any, timeout: float = 60.0):
        return StepResult(outputs=run_builtin(self._step, inputs, config, ctx))


def get_plugin(step_id: str) -> _Called | None:
    step = BUILTINS.get(step_id)
    return None if step is None else _Called(step)
