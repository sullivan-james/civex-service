from civex.workflows.definition import parse_workflow
import pytest

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")



def test_a_value_input_nobody_gave_takes_its_default() -> None:
    from civex.workflows.executor import _with_input_defaults

    wf = parse_workflow(
        """
name: w
inputs:
  threshold: {type: value, default: "40"}
  other: {type: value}
steps:
  - id: s
    plugin: civex.set_fields@1
    config: {fields: {a: b}}
"""
    )
    assert _with_input_defaults(wf, None) == {"__input__": {"threshold": "40"}}
    assert _with_input_defaults(wf, {"__input__": {"threshold": "55"}}) == {
        "__input__": {"threshold": "55"}
    }
    assert _with_input_defaults(wf, {"x": {"y": 1}})["x"] == {"y": 1}


def test_what_a_test_kept_is_not_used_for_other_values() -> None:
    """A step tested with one value is out of date for another: the values given
    are part of what a kept result depends on (none given: as before)."""
    import uuid
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from civex.workflows import trial_cache

    wf = parse_workflow(
        "name: w\ninputs:\n  n: {type: value, default: 1}\nsteps:\n"
        "  - id: s\n    plugin: civex.set_fields@1\n    config: {fields: {a: b}}\n"
    )
    rec = SimpleNamespace(id=uuid.uuid4(), updated_at=datetime(2026, 1, 1, tzinfo=UTC))
    plain = trial_cache.fingerprints(wf, rec, None)
    assert trial_cache.fingerprints(wf, rec, None, {}) == plain
    assert trial_cache.fingerprints(wf, rec, None, {"n": 2}) != plain
