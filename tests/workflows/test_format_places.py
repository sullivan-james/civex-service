"""`schedule`, `batch` and `needs` in the workflow format."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from civex.workflows.contract_validation import validate_workflow_contracts
from civex.workflows.definition import WorkflowDef, parse_workflow, trigger_summaries
from civex.workflows.schedule import parse_cron


def _wf(**extra) -> WorkflowDef:
    return WorkflowDef.model_validate({"name": "w", "steps": [], **extra})


def test_defaults_are_todays_behaviour() -> None:
    wf = _wf()
    assert wf.batch is False
    assert wf.permissions.network.is_none and wf.permissions.secrets == []
    assert wf.step_network == "none" and wf.setup_sites == []
    assert wf.needs.capabilities is None


def test_yaml_round_trip_of_all_keys() -> None:
    wf = parse_workflow(
        """
name: nightly
setup: {hub: {image: img:1}}
batch: true
needs:
  capabilities: [read]
  resources: {cpu: 1, memory: 512m, timeout: 60}
permissions:
  network: full
  secrets: [TOKEN]
triggers:
  schedule: {cron: "0 2 * * *"}
  record_created: {schema: sample}
steps: []
"""
    )
    assert wf.needs.resources.timeout == 60 and wf.permissions.secrets == ["TOKEN"]
    assert trigger_summaries(wf)[0] == "schedule 0 2 * * *"


@pytest.mark.parametrize(
    "extra",
    [
        {"runs_on": "cloud"},
        {
            "setup": {"hub": {"image": "img:1"}},
            "triggers": {"schedule": {"cron": "61 * * * *"}},
        },
        {
            "setup": {"hub": {"image": "img:1"}},
            "triggers": {"schedule": {"cron": "* * *"}},
        },
        {"batch": True},
        {"needs": {"secrets": ["X"]}},  # moved to permissions
        {"needs": {"resources": {"memory": "lots"}}},
        {"permissions": {"network": "all"}},
        {"permissions": {"network": {"steps": ["https://example.com/data"]}}},
        {"permissions": {"network": {"steps": ["10.0.0.1"]}}},
        {"permissions": {"network": {"setup": ["*"]}}},
        {"permissions": {"network": {"steps": "some"}}},
        {"permissions": {"network": {"wifi": True}}},
    ],
)
def test_refused(extra) -> None:
    with pytest.raises(ValidationError):
        _wf(**extra)


def test_cron_next_after() -> None:
    t = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    assert parse_cron("0 2 * * *").next_after(t) == datetime(
        2026, 11, 30, 2, 0, tzinfo=timezone.utc
    )
    assert parse_cron("*/15 * * * *").next_after(t).minute == 15
    # Mondays only: 2026-11-30 is a Monday
    assert parse_cron("0 9 * * 1").next_after(t).day == 30
    assert parse_cron("0 0 29 2 *").next_after(t).year == 2028


class _Reg:
    def __init__(self, caps):
        self.capabilities = caps
        self.inputs = None
        self.outputs = None
        self.config_schema = None
        self.config_model = None


def test_declared_capabilities_cap_the_plugins() -> None:
    wf = _wf(
        needs={"capabilities": ["read"]},
        steps=[{"id": "a", "plugin": "p@1"}],
    )
    from civex.workflows.contract_validation import _check_needs

    assert _check_needs(wf, wf.steps[0], _Reg(["read"])) == []
    errs = _check_needs(wf, wf.steps[0], _Reg(["read", "write_records"]))
    assert "write_records" in errs[0].message
    assert _check_needs(_wf(steps=wf.steps), wf.steps[0], _Reg(["delete"])) == []
    assert validate_workflow_contracts  # imported for the module's public use


@pytest.mark.parametrize(
    ("network", "steps", "setup"),
    [
        ("none", "none", []),
        ("setup", "none", []),
        ("full", "full", []),
        ({"steps": "any"}, "full", []),
        ({"steps": []}, "none", []),
        (
            {
                "setup": ["Downloads.Example.org"],
                "steps": ["api.example.com", "*.tiles.example.net:8443"],
            },
            ["api.example.com", "*.tiles.example.net:8443"],
            ["downloads.example.org"],
        ),
        (
            {"steps": ["https://api.example.com/", "api.example.com"]},
            ["api.example.com"],
            [],
        ),
    ],
)
def test_network_reads_the_old_words_and_the_new_shape(network, steps, setup) -> None:
    wf = _wf(permissions={"network": network})
    assert wf.step_network == steps
    assert wf.setup_sites == setup
