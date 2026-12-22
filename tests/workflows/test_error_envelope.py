"""The structured error envelope (CIVEX-143): one {kind, message, retryable,
step} shape for a failed step. That it reaches the job's record is
`test_executor.test_a_failed_job_keeps_the_envelope_and_its_steps`."""

from __future__ import annotations

import pytest

from civex.domain.dtos import ErrorEnvelope
from civex.domain.exceptions import (
    StepExecutionError,
    StepTimeoutError,
    ValidationError,
)


def test_unclassified_exception_is_never_reported_as_retryable():
    """A bare ValueError from a built-in carries no classification. Guessing
    "retryable" for it is how a permanently broken step gets re-run
    forever."""
    envelope = ErrorEnvelope.from_exception(ValueError("boom"), step="one")
    assert envelope.kind == "step_error"
    assert envelope.retryable is False
    assert envelope.message == "boom"
    assert envelope.step == "one"


def test_timeout_is_the_one_plugin_failure_classed_retryable():
    """A blown wall-clock budget is about the machine, not the code -- unlike
    every other plugin failure class, the same run can succeed next time."""
    assert ErrorEnvelope.from_exception(StepTimeoutError("too slow")).retryable is True
    assert ErrorEnvelope.from_exception(StepTimeoutError("too slow")).kind == "timeout"


@pytest.mark.parametrize(
    "exc,kind",
    [
        (ValidationError("bad field"), "validation_error"),
        (StepExecutionError("crashed"), "step_error"),
        (
            StepExecutionError("rate limited", kind="rate_limited", retryable=True),
            "rate_limited",
        ),
    ],
)
def test_domain_exceptions_classify_themselves(exc, kind):
    assert ErrorEnvelope.from_exception(exc).kind == kind


def test_a_plugin_declared_retryable_flag_is_believed():
    """Only the plugin knows whether its own failure was transient, so a
    subprocess plugin saying retryable=True is passed through, not
    re-derived."""
    exc = StepExecutionError("upstream 503", kind="upstream_error", retryable=True)
    assert ErrorEnvelope.from_exception(exc).retryable is True


def test_envelope_survives_a_dict_round_trip():
    envelope = ErrorEnvelope(
        kind="timeout", message="too slow", retryable=True, step="parse"
    )
    assert ErrorEnvelope.from_dict(envelope.to_dict()) == envelope
