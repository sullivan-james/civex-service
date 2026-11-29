"""Custom code is `run:` command steps only: a plugin that is not civex's own,
and `script:` / `cmd:` steps, are refused with a pointer to the guide."""

from __future__ import annotations

import pytest

from civex.workflows.builtins import BUILTINS
from civex.workflows.contract_validation import (
    REFUSED_PLUGIN_MESSAGE,
    custom_code_refusal,
    validate_workflow_contracts,
)
from civex.workflows.definition import WorkflowDef
from civex.plugins.registry import all_plugins


def _wf(step: dict) -> WorkflowDef:
    return WorkflowDef.model_validate({"name": "w", "steps": [{"id": "s", **step}]})


@pytest.mark.parametrize(
    "step",
    [
        {"plugin": "project.compute"},
        {"plugin": "someone.else@2"},
        {"run": {"script": "steps/a.py"}},
        {"run": {"image": "alpine", "cmd": ["true"]}},
        {"run": {"image": "alpine"}},
    ],
)
def test_custom_plugins_script_and_cmd_steps_are_refused(step: dict) -> None:
    errors = validate_workflow_contracts(_wf(step), all_plugins())
    assert [e.message for e in errors if REFUSED_PLUGIN_MESSAGE in e.message]
    assert "docs/guides/steps.md#from-a-plugin" in errors[0].message


def test_run_commands_and_builtin_steps_are_accepted() -> None:
    assert custom_code_refusal(_wf({"run": "echo hi"}).steps[0]) is None
    builtin = next(iter(BUILTINS))
    assert custom_code_refusal(_wf({"plugin": builtin}).steps[0]) is None
