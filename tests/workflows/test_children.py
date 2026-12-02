"""`children:` on a workflow or a step: the child records of the run's records
staged in `$CIVEX_CHILDREN`, their files only when asked for, changes to them
applied like the records' own."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from civex.context import _children_checker
from civex.domain.exceptions import StepExecutionError, WorkflowValidationError
from civex.workflows.workflow_context import WorkflowContext
from civex.services.workflow_service import WorkflowService
from civex.workflows import executor
from civex.workflows.definition import WorkflowDef, effective_run, parse_workflow
from civex.workflows.jobs import segments
from civex.workflows.step_runner import LocalStepRunner

from workflows.may import anything_in

# -- the definition


def _wf(extra: str = "", step: str = "{id: a, run: ls}") -> WorkflowDef:
    return parse_workflow(f"name: w\n{extra}steps:\n  - {step}\n")


def test_children_as_a_list_or_a_mapping() -> None:
    wf = _wf("record_schema: recording\nchildren: [selection]\n")
    assert list(wf.children) == ["selection"]
    assert wf.children["selection"].files == []
    wf = _wf(
        "record_schema: recording\n"
        "children: {selection: {where: {label: whistle}, files: [table], limit: 50}}\n"
    )
    c = wf.children["selection"]
    assert (c.where, c.files, c.limit) == ({"label": "whistle"}, ["table"], 50)
    assert list(_wf("record_schema: r\nchildren: {selection: }\n").children) == [
        "selection"
    ]


def test_children_need_a_record_schema_and_a_program() -> None:
    with pytest.raises(ValueError, match="needs `record_schema`"):
        _wf("children: [selection]\n")
    with pytest.raises(ValueError, match="needs `record_schema`"):
        _wf("", "{id: a, run: {command: ls, children: [selection]}}")
    with pytest.raises(ValueError, match="at most|less than or equal"):
        _wf("record_schema: r\nchildren: {s: {limit: 999999}}\n")


def test_a_steps_own_children_win_over_the_workflows() -> None:
    wf = _wf(
        "record_schema: r\nchildren: [a]\n",
        "{id: s, run: {command: ls, children: [b]}}",
    )
    assert list(effective_run(wf, wf.steps[0].run).children) == ["b"]  # type: ignore[arg-type]
    wf = _wf("record_schema: r\nchildren: [a]\n")
    assert list(effective_run(wf, wf.steps[0].run).children) == ["a"]  # type: ignore[arg-type]


def test_steps_with_other_children_do_not_share_a_sandbox() -> None:
    wf = parse_workflow(
        "name: w\nrecord_schema: r\nsteps:\n"
        "  - {id: a, run: {command: ls, children: [x]}}\n"
        "  - {id: b, run: {command: ls, children: [y]}}\n"
    )
    deps = executor._build_dependency_graph(wf.steps)
    found = segments(wf, executor.topological_sort(wf.steps), deps)
    assert [[s.id for s in seg] for seg in found] == [["a"], ["b"]]


# -- a world: encounter > recording > selection


@pytest.fixture()
def world(ctx, make_schema, make_collection):
    make_schema("recording", fields=[("name", "string")])
    ctx.schema_svc.create("selection", parent="recording")
    ctx.schema_svc.add_field("selection", "label", "string")
    ctx.schema_svc.add_field("selection", "clip", "file")
    ctx.schema_svc.create("note", parent="recording")
    make_schema("elsewhere")
    ds = make_collection("study")
    rec = ctx.record_svc.add("study", "recording", {"name": "r1"})
    other = ctx.record_svc.add("study", "recording", {"name": "r2"})
    kids = []
    for i, label in enumerate(("whistle", "click", "whistle")):
        ref = ctx.file_svc.store_bytes(f"clip{i}".encode(), f"c{i}.wav", str(ds.id))
        kids.append(
            ctx.record_svc.add(
                "study",
                "selection",
                {"label": label, "clip": ref.to_dict()},
                parent_record_id=str(rec.id),
            )
        )
    stray = ctx.record_svc.add(
        "study", "selection", {"label": "stray"}, parent_record_id=str(other.id)
    )
    ctx.commit()

    def go(definition: dict[str, Any], **kw: Any):
        (ctx.config.civex_dir / "steps" / "w").mkdir(parents=True, exist_ok=True)
        wf = WorkflowDef.model_validate(
            {
                "name": "w",
                "record_schema": "recording",
                "may_change": anything_in("study"),
                **definition,
            }
        )
        wf_ctx = WorkflowContext(
            record=kw.get("record", rec),
            dataset=ds,
            _app_ctx=ctx,
            step_runner=LocalStepRunner(),
            workflow_name="w",
        )
        return executor.run(wf, wf_ctx, {}), wf_ctx

    return go, rec, kids, stray, ctx


def _step(command: str, **run: Any) -> list[dict[str, Any]]:
    return [{"id": "a", "run": {"command": command, **run}}]


def test_children_are_staged_as_jsonl_without_files(world) -> None:
    go, rec, kids, stray, ctx = world
    out, _ = go(
        {
            "children": ["selection"],
            "steps": _step(
                'echo "count=$CIVEX_CHILD_COUNT records=$CIVEX_RECORD_COUNT"\n'
                'cat "$CIVEX_CHILDREN"\n'
                'ls "$CIVEX_INPUT_DIR"\n'
            ),
        }
    )
    log = out[0]["outputs"]["log"]
    assert "count=3 records=1" in log
    lines = [json.loads(x) for x in log if x.startswith("{")]
    assert {x["id"] for x in lines} == {str(k.id) for k in kids}
    assert all(x["schema"] == "selection" and x["parent"] == str(rec.id) for x in lines)
    assert {x["fields"]["label"] for x in lines} == {"whistle", "click"}
    assert str(stray.id) not in " ".join(log)  # another recording's child
    # no file was staged: only the records, children, schemas and collections files
    assert sorted(x for x in log if x.startswith("_")) == [
        "_children.jsonl",
        "_collections.json",
        "_records.jsonl",
        "_schemas.json",
    ]


def test_child_files_only_for_the_fields_asked(world) -> None:
    go, rec, kids, stray, ctx = world
    out, _ = go(
        {
            "children": {"selection": {"files": ["clip"]}},
            "steps": _step(
                "for id in $(civex records list --children --ids); do "
                'f=$(civex file get "$id" clip); echo "$(cat "$f")"; done\n'
                'ls "$CIVEX_INPUT_DIR" | wc -l\n'
            ),
        }
    )
    log = out[0]["outputs"]["log"]
    assert sorted(log[:3]) == ["clip0", "clip1", "clip2"]
    # three child folders, the records, children, schemas and collections files
    assert log[3] == "7"


def test_where_filters_children(world) -> None:
    go, *_ = world
    out, _ = go(
        {
            "children": {"selection": {"where": {"label": "whistle"}}},
            "steps": _step('echo "n=$(civex records list --children --ids | wc -l)"'),
        }
    )
    assert "n=2" in out[0]["outputs"]["log"]


def test_records_list_defaults_to_the_run_records(world) -> None:
    go, rec, *_ = world
    out, _ = go(
        {
            "children": ["selection"],
            "steps": _step(
                "civex records list --ids\n"
                "echo ---\n"
                "civex records list --schema selection --ids | wc -l\n"
                'civex records get "$(civex records list --children --ids | head -1)" --field label\n'
            ),
        }
    )
    log = out[0]["outputs"]["log"]
    assert log[0] == str(rec.id) and log[1] == "---" and log[2] == "3"
    assert log[3] in ("whistle", "click")


def test_a_set_on_a_child_is_applied_with_history(world) -> None:
    go, rec, kids, stray, ctx = world
    out, wf_ctx = go(
        {
            "children": ["selection"],
            "steps": _step(
                "for id in $(civex records list --children --ids); do "
                'civex records set "$id" label=reviewed; done\n'
                'echo hi > t.txt; civex file put "$(civex records list --children --ids | head -1)" clip t.txt\n'
            ),
        }
    )
    assert out[0]["status"] == "success"
    assert [ctx.record_svc.get(str(k.id)).data["label"] for k in kids] == [
        "reviewed"
    ] * 3
    assert ctx.record_svc.get(str(stray.id)).data["label"] == "stray"
    assert {a["record_id"] for a in wf_ctx.affected_records} == {
        str(k.id) for k in kids
    }
    history = ctx.history_svc.page(
        **ctx.history_svc.scope_of("record", str(kids[1].id))
    )
    assert any(e.action == "update" for e in history)  # changed by the workflow


def test_a_step_cannot_name_a_record_it_was_not_given(world) -> None:
    go, rec, kids, stray, ctx = world
    with pytest.raises(StepExecutionError):
        go(
            {
                "children": ["selection"],
                "steps": _step(f"civex records set {stray.id} label=x"),
            }
        )
    assert ctx.record_svc.get(str(stray.id)).data["label"] == "stray"


def test_without_children_a_child_id_is_unknown(world) -> None:
    go, rec, kids, *_ = world
    with pytest.raises(StepExecutionError):
        go({"steps": _step(f"civex records set {kids[0].id} label=x")})


def test_more_children_than_the_limit_is_an_error(world) -> None:
    go, *_ = world
    with pytest.raises(StepExecutionError, match="more than 2 'selection' children"):
        go(
            {
                "children": {"selection": {"limit": 2}},
                "steps": _step("echo never"),
            }
        )


def test_the_childrens_files_count_toward_the_scratch_space(world) -> None:
    go, *_ = world
    with pytest.raises(StepExecutionError, match="scratch"):
        go(
            {
                "needs": {"resources": {"scratch": "1"}},
                "children": {"selection": {"files": ["clip"]}},
                "steps": _step("echo never"),
            }
        )


def test_a_field_the_schema_lacks_is_named(world) -> None:
    go, *_ = world
    with pytest.raises(StepExecutionError, match="no field nope"):
        go(
            {
                "children": {"selection": {"files": ["nope"]}},
                "steps": _step("echo never"),
            }
        )


def test_a_batch_stages_every_records_children(world) -> None:
    go, rec, kids, stray, ctx = world
    (ctx.config.civex_dir / "steps" / "w").mkdir(parents=True, exist_ok=True)
    other = ctx.record_svc.get(str(stray.parent_record_id))
    wf = WorkflowDef.model_validate(
        {
            "name": "w",
            "record_schema": "recording",
            "children": ["selection"],
            "steps": _step("echo n=$CIVEX_CHILD_COUNT"),
        }
    )
    wf_ctx = WorkflowContext(
        record=rec,
        batch=[rec, other],
        dataset=ctx.dataset_svc.get("study"),
        _app_ctx=ctx,
        step_runner=LocalStepRunner(),
        workflow_name="w",
    )
    out = executor.run(wf, wf_ctx, {})
    assert "n=4" in out[0]["outputs"]["log"]


# -- saving


def test_saving_refuses_a_schema_that_is_not_a_child(world, tmp_path: Path) -> None:
    _, _, _, _, ctx = world
    svc = WorkflowService(
        tmp_path,
        lambda _s: 0,
        children_checker=_children_checker(ctx.schema_svc),
    )
    base = "name: w\nrecord_schema: recording\n%ssteps:\n  - {id: a, run: ls}\n"
    svc.check(base % "children: [selection, note]\n")
    for bad, why in (
        ("elsewhere", "aren't children"),
        ("recording", "aren't children"),
        ("nothing", "not found|no schema|doesn't exist"),
    ):
        with pytest.raises(WorkflowValidationError, match=why) as e:
            svc.check(base % f"children: [{bad}]\n")
        assert bad in e.value.errors[0]["message"]
    with pytest.raises(WorkflowValidationError, match="aren't children") as e:
        svc.check(
            "name: w\nrecord_schema: recording\nsteps:\n"
            "  - {id: a, run: {command: ls, children: [elsewhere]}}\n"
        )
    assert e.value.errors[0]["step"] == "a"
