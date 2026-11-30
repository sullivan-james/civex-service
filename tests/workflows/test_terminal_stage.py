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
