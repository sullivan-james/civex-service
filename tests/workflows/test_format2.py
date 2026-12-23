"""Workflow format 2: what parses, what is refused, and whether the ports of
the steps fit together (`definition`, `interface`, `contract_validation`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from civex.domain.library import sha256_of
from civex.services.workflow_service import WorkflowService
from civex.domain.exceptions import ValidationError, WorkflowValidationError
from civex.workflows.contract_validation import SAVES_NOT_SEEN, validate_workflow
from civex.workflows.definition import (
    MAX_CHUNKS,
    chunk_count,
    first_problem,
    parse_workflow,
)
from civex.workflows.upgrades import (
    FORMAT_ONE_MESSAGE,
    NeedsNewerCivex,
    OldWorkflowFormat,
)

RECORDS_TO_SAVE = """
format: 2
name: classify
triggers:
  record_updated: {schema: Selection}
steps:
  - id: selections
    uses: civex/records
    gives: {selections: records, models: files}
  - id: classify
    run: python3 classify.py in/selections.csv in/models out/votes.csv
    gets: [selections, models]
    gives: {votes: table}
  - id: save
    uses: civex/save
    gets: {rows: votes}
outputs: [votes]
"""


def _problems(text: str, civex_dir: Path | None = None) -> list[str]:
    return [p.message for p in validate_workflow(parse_workflow(text), civex_dir)]


def test_a_records_run_save_workflow_parses_and_fits():
    wf = parse_workflow(RECORDS_TO_SAVE)
    assert [s.id for s in wf.steps] == ["selections", "classify", "save"]
    assert wf.steps[1].gets == {"selections": "selections", "models": "models"}
    assert wf.steps[0].gives["selections"].slot == "records"
    assert wf.steps[1].gives["votes"].kind == "table"
    assert validate_workflow(wf, None) == []


def _step(**fields: object) -> str:
    lines = "\n".join(f"    {k}: {v}" for k, v in fields.items())
    return f"format: 2\nname: w\nsteps:\n  - id: s\n{lines}\n"


@pytest.mark.parametrize(
    ("text", "says"),
    [
        (_step(run="echo hi", batch="true"), "Extra inputs"),
        (_step(plugin="civex.table@1"), "Extra inputs"),
        (_step(run="echo hi", uses="civex/table"), "either `uses` or `run`"),
        (_step(name="nothing"), "either `uses` or `run`"),
        (_step(uses="acme/thing"), "names no step"),
        (_step(uses="./steps/../x"), "names no step"),
        (_step(run='"a\\nb"'), "one command line"),
        (_step(run="echo", gives="{out: tablet}"), "gives"),
        (_step(run="echo", gives="[out]"), "say what kind of port 'out' is"),
        (_step(run="echo", config="{a: 1}"), "takes no `config`"),
        (_step(run="echo", gets="['in/x']"), "letters, digits"),
        (_step(run="echo", split="{rows: 0}"), "split"),
        (_step(run="echo", split="column"), "split"),
        ("format: 2\nname: w\nbatch: true\nsteps: []\n", "Extra inputs"),
        ("format: 2\nname: w\nrecord_schema: S\nsteps: []\n", "Extra inputs"),
        ("format: 2\nname: w\nsetup: {hub: {image: x}}\nsteps: []\n", "Extra inputs"),
        ("format: 2\nname: w\nneeds: {capabilities: [read]}\nsteps: []\n", "Extra"),
        ("format: 2\nname: w\npermissions: {data: []}\nsteps: []\n", "Extra"),
        ("format: 2\nname: w\nsecrets: [KEY]\nsteps: []\n", "isn't supported yet"),
        (
            "format: 2\nname: w\nenvironment: {image: py, layers: x}\nsteps: []\n",
            "list",
        ),
        (
            "format: 2\nname: w\ntriggers: {where: {field: a, op: eq, value: 1}}\nsteps: []\n",
            "no trigger names one",
        ),
    ],
)
def test_refused_at_parse(text: str, says: str):
    with pytest.raises(ValueError) as e:
        parse_workflow(text)
    assert says in first_problem(e.value)


@pytest.mark.parametrize(
    "text",
    [
        _step(uses="civex/table", gets="{files: f}"),
        _step(run="echo", gives="{out: {kind: files, keep: true}}", lookups="true"),
        _step(run="echo", split="row", timeout=30),
        _step(run="echo", split="{rows: 500}", **{"if": "x > 1"}),
        _step(uses="./steps/x@sha256:" + "0" * 64),
        "format: 2\nname: w\nenvironment: {image: 'r-base:4', layers: ['apt-get update']}\n"
        "inputs: {threshold: {type: value, default: 3}}\nsteps: []\n",
    ],
)
def test_parses(text: str):
    parse_workflow(text)


def test_a_format_1_file_says_to_rewrite_it():
    old = "name: w\nsteps:\n  - id: a\n    plugin: civex.table@1\n"
    with pytest.raises(OldWorkflowFormat) as e:
        parse_workflow(old)
    assert str(e.value) == FORMAT_ONE_MESSAGE
    assert "format 1 workflow: rewrite it for format 2" in FORMAT_ONE_MESSAGE
    with pytest.raises(OldWorkflowFormat):
        parse_workflow("format: 1\n" + old)


def test_a_newer_format_needs_a_newer_civex():
    with pytest.raises(NeedsNewerCivex):
        parse_workflow("format: 3\nname: w\nsteps: []\n")


def test_a_folder_with_a_format_1_file_still_lists(tmp_path: Path):
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "old.yaml").write_text("name: old\nsteps: []\n")
    (tmp_path / "workflows" / "new.yaml").write_text(RECORDS_TO_SAVE)
    svc = WorkflowService(tmp_path, active_job_counter=lambda _: 0)
    assert [wf.name for _, wf in svc.list_defs()] == ["classify"]
    assert [(p.name, why) for p, why in svc.unreadable()] == [
        ("old.yaml", FORMAT_ONE_MESSAGE)
    ]
    with pytest.raises(ValidationError, match="format 1"):
        svc.get("old")


def test_a_forward_reference_is_refused_at_save(tmp_path: Path):
    text = """
format: 2
name: w
steps:
  - id: early
    run: cat in/late.csv
    gets: [late]
  - id: later
    run: echo
    gives: {late: table}
"""
    assert _problems(text) == [
        "Step 'early': the port 'late' is given by step 'later' below this one:"
        " data flows only down"
    ]
    svc = WorkflowService(tmp_path, active_job_counter=lambda _: 0)
    with pytest.raises(WorkflowValidationError):
        svc.save("w", text)
    assert not (tmp_path / "workflows" / "w.yaml").exists()


def test_an_undeclared_port_is_refused():
    text = _step(run="echo", gets="[nowhere]")
    assert _problems(text) == [
        "Step 's': the port 'nowhere' isn't given by any step above, nor an input"
    ]


def test_ports_of_a_uses_step_are_held_to_its_interface():
    text = """
format: 2
name: w
inputs: {threshold: {type: value}}
steps:
  - id: rec
    uses: civex/records
  - id: read
    uses: civex/table
    gets: {files: threshold, sheet: records}
    gives: {table: wrong}
  - id: save
    uses: civex/save
outputs: [missing]
"""
    assert _problems(text) == [
        "Step 'read': 'files' is a files, and 'threshold' is a value",
        "Step 'read': Table gets no 'sheet' (it gets: files)",
        "Step 'read': Table gives no 'wrong' (it gives: table)",
        "`outputs` names 'missing', which no step gives",
    ]


@pytest.mark.parametrize("wrong", ["[]", '[",", ""]'])
def test_a_built_ins_settings_are_held_to_its_schema(wrong):
    text = f"""
format: 2
name: w
inputs: {{drop: {{type: files}}}}
steps:
  - {{id: t, uses: civex/table, gets: {{files: drop}}, config: {{delimiters: {wrong}}}}}
"""
    (problem,) = _problems(text)
    assert "config: delimiters" in problem


def test_ports_are_unique_and_if_reads_values_above():
    text = """
format: 2
name: w
inputs: {limit: {type: value}}
steps:
  - id: a
    run: echo
    gives: {limit: value, t: table}
  - id: b
    run: echo
    if: t > 1 and limit > 2
  - id: c
    run: echo
    gets: [t]
    split: row
"""
    assert _problems(text) == [
        "Step 'a': the port 'limit' is given above already: name it differently",
        "Step 'b': `if` reads 't', a table: it reads values only",
    ]


def test_split_needs_one_table():
    assert _problems(_step(run="echo", split="row")) == [
        "Step 's': `split` cuts the step's table, and it gets none"
    ]


def test_split_row_is_capped():
    assert chunk_count("row", MAX_CHUNKS) == MAX_CHUNKS
    with pytest.raises(ValueError, match="1001 chunks"):
        chunk_count("row", MAX_CHUNKS + 1)
    parsed = parse_workflow(_step(run="echo", split="{rows: 500}")).steps[0].split
    assert parsed is not None
    assert chunk_count(parsed, 1001) == 3


def test_records_after_a_save_is_a_warning_that_does_not_block(tmp_path: Path):
    text = RECORDS_TO_SAVE.replace(
        "outputs: [votes]",
        "  - id: again\n    uses: civex/records\n    gives: {again: records}\n"
        "  - id: look\n    run: echo\n    lookups: true\noutputs: [votes]",
    )
    problems = validate_workflow(parse_workflow(text), None)
    assert [(p.step, p.level) for p in problems] == [
        ("again", "warning"),
        ("look", "warning"),
    ]
    assert all(SAVES_NOT_SEEN in p.message for p in problems)
    WorkflowService(tmp_path, active_job_counter=lambda _: 0).check(text)


SHARED = """
name: Classify
run: python3 classify.py in/rows.csv out/votes.csv
gets:
  - {name: rows, kind: table}
gives:
  - {name: votes, kind: table}
"""


def _shared_workflow(pin: str) -> str:
    return f"""
format: 2
name: w
steps:
  - id: rec
    uses: civex/records
  - id: classify
    uses: ./steps/classify{pin}
    gets: {{rows: records}}
"""


def test_a_shared_step_is_checked_against_its_pin(tmp_path: Path):
    folder = tmp_path / "steps" / "classify"
    folder.mkdir(parents=True)
    (folder / "step.yaml").write_text(SHARED)
    pin = sha256_of(SHARED)
    assert _problems(_shared_workflow(f"@sha256:{pin}"), tmp_path) == []

    unpinned = _problems(_shared_workflow(""), tmp_path)
    assert unpinned == [
        f"Step 'classify': pin the shared step 'classify': "
        f"`uses: ./steps/classify@sha256:{pin}`"
    ]

    (folder / "step.yaml").write_text(SHARED.replace("votes", "scores"))
    changed = _problems(_shared_workflow(f"@sha256:{pin}"), tmp_path)
    assert len(changed) == 1
    assert "changed since it was pinned" in changed[0]
    assert sha256_of(SHARED.replace("votes", "scores")) in changed[0]


def test_a_missing_shared_step_is_refused(tmp_path: Path):
    assert _problems(_shared_workflow("@sha256:" + "0" * 64), tmp_path) == [
        "Step 'classify': there is no shared step 'classify' "
        "(`steps/classify/step.yaml`)"
    ]
