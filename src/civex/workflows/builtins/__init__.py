"""civex's own steps: `BUILTINS` maps a step id to the instance that runs it.

Each is plain code in this process, called as `invoke(inputs, config, ctx)`.
`run_builtin` is the one place a call is wrapped: table/bytes inputs are read
into their working form (a DataFrame, bytes), outputs are put in the JSON-safe
form kept for later steps, and a failure is raised as a `StepExecutionError`
carrying the failure's kind.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from civex.domain.exceptions import StepExecutionError
from civex.workflows.builtins import apply, files, save_records, set_fields, table
from civex.workflows.builtins import value_from_filename
from civex.workflows.builtins.base import BuiltinStep
from civex.workflows.io_convert import convert_inputs, convert_outputs
from civex.workflows.run_folder import new_run_dir
from civex.workflows.workflow_context import WorkflowContext

_STEPS: tuple[type[BuiltinStep], ...] = (
    apply.Step,
    files.Step,
    save_records.Step,
    set_fields.Step,
    table.Step,
    value_from_filename.Step,
)

BUILTINS: dict[str, BuiltinStep] = {cls.id: cls() for cls in _STEPS}


def run_builtin(
    step: BuiltinStep, inputs: dict[str, Any], config: Any, ctx: WorkflowContext
) -> dict[str, Any]:
    """Run one built-in for a step and return its outputs in kept form.
    Files too large to inline go in the run's folder (`ctx.run_dir`; one is
    made for the call when the run has none)."""
    own = getattr(ctx, "run_dir", None)
    run_dir = Path(own) if own else new_run_dir()
    ctx.run_dir = run_dir
    try:
        try:
            ins = convert_inputs(step.inputs, inputs, scratch_dir=run_dir)
            outputs = step.invoke(ins, config, ctx) or {}
            return convert_outputs(step.outputs, outputs, scratch_dir=run_dir)
        except StepExecutionError:
            raise
        except Exception as e:
            kind = getattr(e, "kind", None)
            raise StepExecutionError(
                str(e) or type(e).__name__,
                kind=kind if isinstance(kind, str) else None,
                retryable=getattr(e, "retryable", False) is True,
            ) from e
    finally:
        if not own:
            ctx.run_dir = None
            shutil.rmtree(run_dir, ignore_errors=True)
