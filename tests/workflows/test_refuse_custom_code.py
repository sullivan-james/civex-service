"""Custom code is `run:` command steps only: a plugin that is not civex's own,
and `script:` / `cmd:` steps or an image alone, are refused with a pointer to
the guide (the last three at parse, the plugin at contract validation)."""

from __future__ import annotations

import pytest

from civex.workflows.builtins import BUILTINS
from civex.workflows.contract_validation import (
    custom_code_refusal,
    validate_workflow_contracts,
)
from civex.workflows.definition import REFUSED_PLUGIN_MESSAGE, WorkflowDef


def _wf(step: dict) -> WorkflowDef:
    return WorkflowDef.model_validate({"name": "w", "steps": [{"id": "s", **step}]})


@pytest.mark.parametrize(
    "step", [{"plugin": "project.compute"}, {"plugin": "someone.else@2"}]
)
def test_a_custom_plugin_is_refused(step: dict) -> None:
    errors = validate_workflow_contracts(_wf(step), BUILTINS)
    assert errors and REFUSED_PLUGIN_MESSAGE in errors[0].message
    assert "docs/guides/steps.md#from-a-plugin" in errors[0].message


@pytest.mark.parametrize(
    "run",
    [
        {"script": "steps/a.py"},
        {"image": "alpine", "cmd": ["true"]},
        {"image": "alpine"},
    ],
)
def test_script_cmd_and_image_only_steps_do_not_parse(run: dict) -> None:
    with pytest.raises(ValueError, match="custom plugins were removed"):
        _wf({"run": run})


def test_run_commands_and_builtin_steps_are_accepted() -> None:
    assert custom_code_refusal(_wf({"run": "echo hi"}).steps[0]) is None
    builtin = next(iter(BUILTINS))
    assert custom_code_refusal(_wf({"plugin": builtin}).steps[0]) is None
