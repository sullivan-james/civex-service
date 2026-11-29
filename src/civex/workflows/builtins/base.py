"""What a built-in step is: declared metadata plus one plain function.

A built-in runs in this process, called as `invoke(inputs, config, ctx)` with
the run's `WorkflowContext`; there is no protocol, process or capability list
between it and the services. Its permission checks are the services' own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from civex.workflows.workflow_context import WorkflowContext


@dataclass(frozen=True)
class IOSpec:
    """One declared input or output of a step: `type` is a name from
    the vocabulary (`table`, `bytes`, `any`, ...)."""

    name: str
    type: str = "any"
    required: bool = True
    description: str = ""


class BuiltinStep:
    """Subclass per built-in. `inputs`/`outputs` declare which `inputs:` keys
    a workflow step may supply and which output names later steps may read;
    `[]` means "takes none" (anything wired in is an error), `None` means
    undeclared (no checking)."""

    id: str
    name: str
    description: str = ""
    category: str = "general"
    capabilities: list[str] = []
    inputs: list[IOSpec] | None = None
    outputs: list[IOSpec] | None = None

    class Config(BaseModel):
        pass

    def invoke(
        self, inputs: dict[str, Any], config: Any, ctx: WorkflowContext
    ) -> dict[str, Any]:
        raise NotImplementedError
