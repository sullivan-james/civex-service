"""Code steps hold their changes until the workflow's Apply step."""

from __future__ import annotations

from civex.workflows.definition import StepDef
from civex.workflows.pending import APPLY_STEP, implicit_apply_steps


def _code(sid: str, **run) -> StepDef:
    return StepDef.model_validate({"id": sid, "run": {"command": "true", **run}})


def _builtin(sid: str) -> StepDef:
    return StepDef(id=sid, plugin="civex.set_fields@1")


def _shape(steps: list[StepDef]) -> list[str]:
    return ["APPLY" if s.plugin == APPLY_STEP else s.id for s in steps]


def test_an_old_workflow_gets_apply_where_its_changes_were_written() -> None:
    steps = [_code("a"), _code("b"), _builtin("c"), _code("d")]
    assert _shape(implicit_apply_steps(steps)) == ["a", "b", "APPLY", "c", "d", "APPLY"]
    assert _shape(implicit_apply_steps([_builtin("c")])) == ["c"]


def test_apply_comes_before_a_step_handed_child_records() -> None:
    steps = [_code("a"), _code("b", children={"sample": {}})]
    assert _shape(implicit_apply_steps(steps)) == ["a", "APPLY", "b", "APPLY"]
    # children: at the top of the workflow give them to every code step
    both = [_code("a"), _code("b")]
    assert _shape(implicit_apply_steps(both, children=True)) == [
        "a",
        "APPLY",
        "b",
        "APPLY",
    ]


def test_a_workflow_with_an_apply_is_left_as_written() -> None:
    steps = [_code("a"), StepDef(id="save", plugin=APPLY_STEP), _code("b")]
    assert implicit_apply_steps(steps) == steps


def test_implicit_apply_ids_never_clash() -> None:
    steps = [_code("apply"), _builtin("x")]
    assert [s.id for s in implicit_apply_steps(steps)][1] == "apply_2"


def test_apply_says_what_each_step_saved_without_values() -> None:
    from civex.workflows.pending import said_of
    from civex.workflows.step_contract import Proposal

    said = said_of(
        [
            Proposal(
                step="score",
                set={"a": {"mean": 4.2, "label": "x"}, "b": {"mean": 1.0}},
                create=[{"data": {}}],
                delete=[],
                anchor={},
            ),
            Proposal(step="tidy", set={}, create=[], delete=["c"], anchor={}),
        ]
    )
    assert said == [
        "Saved from score: changed 2 records (label, mean); made 1 record",
        "Saved from tidy: deleted 1 record",
    ]
    assert "4.2" not in " ".join(said)
