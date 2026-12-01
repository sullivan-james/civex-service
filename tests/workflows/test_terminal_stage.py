"""`terminal.stage` stages a commands step and runs nothing: a host takes it from there."""

from __future__ import annotations


import pytest

from civex.domain import features as f
from civex.workflows import terminal
from workflows.test_trial_only_step import _WF, world  # noqa: F401


def test_stage_gives_the_spec_request_and_folder_and_cleans_up(world) -> None:  # noqa: F811
    ctx, rec, ran = world
    staged = terminal.stage(ctx, _WF, "a", str(rec.id), {})
    try:
        assert staged.spec.command == "first" and staged.request["context"]["step"] == "a"
        assert staged.root.is_dir() and ran == []  # nothing was run
    finally:
        staged.cleanup()
    assert not staged.root.exists()


def test_a_step_that_gets_an_earlier_output_needs_a_try_first(world) -> None:  # noqa: F811
    from civex.domain.exceptions import ValidationError

    ctx, rec, _ = world
    with pytest.raises(ValidationError, match="Try it first"):
        terminal.stage(ctx, _WF, "b", str(rec.id), {})


def test_the_hosted_feature_is_named_and_not_local() -> None:
    assert f.HOSTED_TERMINAL in f.FEATURES and f.HOSTED_TERMINAL not in f.LOCAL_FEATURES


_ASKS = _WF.replace(
    "steps:",
    "inputs:\n  n: {type: value, default: 3}\n  m: {type: value}\nsteps:",
    1,
)


def test_a_step_after_a_test_with_values_is_staged_with_the_same_values(world) -> None:  # noqa: F811
    from civex.domain.exceptions import ValidationError
    from civex.workflows.definition import parse_workflow
    from civex.workflows.trial import try_workflow

    ctx, rec, _ = world
    wf = parse_workflow(_ASKS)
    assert try_workflow(ctx, wf, str(rec.id), {"__input__": {"n": 5}}).ok
    staged = terminal.stage(ctx, _ASKS, "b", str(rec.id), {}, {"n": 5})
    staged.cleanup()
    # other values: what the test kept is not theirs
    with pytest.raises(ValidationError, match="Try it first"):
        terminal.stage(ctx, _ASKS, "b", str(rec.id), {}, {"n": 6})


def test_a_step_gets_the_values_given_at_start_or_their_defaults(world) -> None:  # noqa: F811
    from civex.domain.exceptions import ValidationError

    ctx, rec, _ = world
    wf = _ASKS.replace("    inputs: {x: a.out}\n", "    inputs: {x: __input__.n}\n")
    staged = terminal.stage(ctx, wf, "b", str(rec.id), {})  # n's default
    staged.cleanup()
    blank = wf.replace("__input__.n", "__input__.m")
    with pytest.raises(ValidationError, match="Give a value for 'm'"):
        terminal.stage(ctx, blank, "b", str(rec.id), {}, {"m": " "})
    staged = terminal.stage(ctx, blank, "b", str(rec.id), {}, {"m": "x"})
    staged.cleanup()
    with pytest.raises(ValidationError, match="isn't a value"):
        terminal.stage(ctx, blank, "b", str(rec.id), {}, {"zz": 1})
