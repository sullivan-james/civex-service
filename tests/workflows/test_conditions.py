"""The restricted `if:` expression evaluator: comparisons/and/or/not over the
names of Value ports only -- never eval()/compile()'d."""

from __future__ import annotations

import pytest

from civex.workflows.conditions import (
    SKIPPED,
    ConditionError,
    condition_names,
    evaluate_condition,
)


def test_comparisons_and_logic():
    values = {"ok": True, "status": "done", "count": 5, "off": False}
    assert evaluate_condition("ok", values)
    assert evaluate_condition("status == 'done'", values)
    assert evaluate_condition("count > 1 and not off", values)
    assert evaluate_condition("off or 1 < count < 10", values)
    assert not evaluate_condition("count > 5", values)


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('echo hi')",
        "value + 1",
        "[x for x in range(3)]",
        "value()",
        "value[0]",
        "step.value",
        "lambda: True",
        "value ==",
    ],
)
def test_unsafe_or_malformed_expressions_are_rejected(expr):
    with pytest.raises(ConditionError):
        evaluate_condition(expr, {"value": 1})


def test_a_name_no_step_gave_errors():
    with pytest.raises(ConditionError, match="no step above has given"):
        evaluate_condition("missing", {})


def test_condition_names():
    assert condition_names("a and not b == 'x'") == ["a", "b"]


def test_skipped_marker_is_falsy():
    assert bool(SKIPPED) is False
