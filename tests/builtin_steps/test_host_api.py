"""The one table of what a step may ask of the project's records
(`civex.workflows.host_api`)."""

from __future__ import annotations

import pytest

from civex.domain.exceptions import CapabilityDeniedError, StepExecutionError
from civex.workflows import host_api
from civex.workflows.host_api import HOST_API, STEP_ACTIONS, granted


def test_an_action_grants_every_function_that_needs_it() -> None:
    allowed = granted(["read"])
    assert {"get_record", "find_records", "list_schemas"} <= allowed
    assert "update_record" not in allowed and "delete_record" not in allowed


def test_a_function_name_grants_just_that_function() -> None:
    allowed = granted(["find_records"])
    assert "find_records" in allowed
    assert "get_record" not in allowed


def test_every_function_needs_an_action_a_step_may_be_given() -> None:
    for fn in HOST_API.values():
        assert fn.action is None or fn.action in STEP_ACTIONS, fn.name


def test_unknown_capabilities_are_named() -> None:
    assert host_api.unknown_capabilities(["read", "find_records", "fly"]) == ["fly"]


def test_a_refusal_says_what_to_add() -> None:
    with pytest.raises(
        CapabilityDeniedError, match="add 'delete' \\(or 'delete_record'\\)"
    ):
        host_api.dispatch(None, granted(["read"]), "delete_record", {})  # type: ignore[arg-type]


def test_an_unknown_function_is_an_error_not_a_refusal() -> None:
    with pytest.raises(StepExecutionError, match="unknown host function"):
        host_api.dispatch(None, granted(["read"]), "fly", {})  # type: ignore[arg-type]
