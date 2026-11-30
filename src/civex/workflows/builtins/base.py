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


#: The vocabulary for `IOSpec.type`: coarse on purpose, naming the shape a
#: workflow author needs to know when wiring one step into the next. Nothing
#: validates a runtime value against it; contract checking matches names.
#:
#:     any      no constraint
#:     string   text scalar
#:     number   int or float
#:     boolean  true/false
#:     bytes    raw binary payload
#:     table    tabular data (a pandas DataFrame in-process)
#:     files    list of FileRef dicts ({sha256, filename, size})
#:     records  list of record dicts
#:     mapping  dict keyed by field/column name
#:     list     list of anything not covered by files/records
IO_TYPES = (
    "any",
    "string",
    "number",
    "boolean",
    "bytes",
    "table",
    "files",
    "records",
    "mapping",
    "list",
)


@dataclass(frozen=True)
class IOSpec:
    """One declared input or output of a step: `type` is a name from
    the vocabulary (`table`, `bytes`, `any`, ...)."""

    name: str
    type: str = "any"
    required: bool = True
    description: str = ""
    #: A result to show after a Try, not one a later step is offered as an input.
    detail: bool = False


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

    @property
    def config_model(self) -> type[BaseModel]:
        return self.Config

    def invoke(
        self, inputs: dict[str, Any], config: Any, ctx: WorkflowContext
    ) -> dict[str, Any]:
        raise NotImplementedError
