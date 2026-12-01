from civex.workflows.definition import parse_workflow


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
