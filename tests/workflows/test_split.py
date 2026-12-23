"""`split`: a step run once per chunk of its table, and what the chunks gave
put back together; and a shared step's `config`."""

from __future__ import annotations

import csv
import json

import pytest

from civex.domain.exceptions import StepExecutionError
from civex.domain.library import sha256_of
from civex.workflows import executor, ports, split
from civex.workflows.definition import WorkflowDef
from civex.workflows.run_folder import new_run_dir
from civex.workflows.workflow_context import WorkflowContext

MAKE = {
    "id": "make",
    "run": "printf 'n,name\\n1,a\\n2,b\\n3,c\\n4,d\\n5,e\\n' > out/rows.csv",
    "gives": {"rows": {"kind": "table"}},
}


@pytest.fixture()
def run(ctx):
    """The row of the last step, the ports each gave, and their store."""

    def go(*steps: dict):
        wf = WorkflowDef.model_validate({"format": 2, "name": "w", "steps": steps})
        store = ports.PortStore(new_run_dir() / "ports")
        gave: dict = {}
        rows = executor.run(
            wf, WorkflowContext(None, None, ctx), gave=gave, store=store
        )
        return rows[-1], gave, store

    return go


def _lines(gave, store, step: str, port: str) -> list[list[str]]:
    path = store.path(gave[step][port].files[0].sha256)
    with path.open(newline="") as f:
        return list(csv.reader(f))


@pytest.mark.parametrize(
    "by, chunks", [({"rows": 2}, 3), ("row", 5), ({"rows": 9}, None)]
)
def test_tables_are_joined_in_order_and_files_in_one_folder(run, by, chunks) -> None:
    row, gave, store = run(
        MAKE,
        {
            "id": "work",
            "run": "mkdir -p out/parts; cp in/rows.csv out/again.csv; "
            'wc -l < in/rows.csv > "out/parts/${CIVEX_CHUNK:-0}.txt"',
            "gets": ["rows"],
            "split": by,
            "gives": {"again": {"kind": "table"}, "parts": {"kind": "files"}},
        },
    )
    assert _lines(gave, store, "work", "again") == [
        ["n", "name"],
        ["1", "a"],
        ["2", "b"],
        ["3", "c"],
        ["4", "d"],
        ["5", "e"],
    ]
    assert dict(gave["work"]["again"].types)["n"] == "integer"
    assert len(gave["work"]["parts"].files) == (chunks or 1)
    assert row["provenance"].get("chunks") == chunks


def test_a_table_with_no_rows_is_one_empty_chunk(run) -> None:
    none = {**MAKE, "run": "echo n,name > out/rows.csv"}
    work = {
        "id": "work",
        "run": "cp in/rows.csv out/again.csv",
        "gets": ["rows"],
        "split": "row",
        "gives": {"again": {"kind": "table"}},
    }
    _, gave, store = run(none, work)
    assert _lines(gave, store, "work", "again") == [["n", "name"]]


def test_a_chunk_that_fails_is_named_and_ends_the_step(run) -> None:
    work = {
        "id": "work",
        "run": "! grep -q c in/rows.csv",
        "gets": ["rows"],
        "split": {"rows": 2},
    }
    with pytest.raises(StepExecutionError, match="chunk 2 of 3"):
        run(MAKE, work)


def test_chunks_that_disagree_are_refused(run) -> None:
    same = {
        "id": "work",
        "run": "echo $CIVEX_CHUNK > out/f.txt; mkdir out/d; mv out/f.txt out/d/",
        "gets": ["rows"],
        "split": "row",
        "gives": {"d": {"kind": "files"}},
    }
    with pytest.raises(ports.PortError, match="name each chunk's files apart"):
        run(MAKE, same)
    columns = {
        "id": "work",
        "run": "echo c$CIVEX_CHUNK > out/t.csv",
        "gets": ["rows"],
        "split": "row",
        "gives": {"t": {"kind": "table"}},
    }
    with pytest.raises(ports.PortError, match="different columns"):
        run(MAKE, columns)


def test_more_chunks_than_a_step_may_have_are_refused(run, monkeypatch) -> None:
    monkeypatch.setattr("civex.workflows.definition.MAX_CHUNKS", 4)
    with pytest.raises(ports.PortError, match="more rows per chunk"):
        run(MAKE, {"id": "w", "run": "true", "gets": ["rows"], "split": "row"})


def test_types_of_chunks_widen(tmp_path) -> None:
    assert split._wider({"integer", "float"}) == "float"
    assert split._wider({"integer", "date"}) == "string"


def test_a_shared_steps_config_reaches_it_as_a_file(ctx, run) -> None:
    folder = ctx.config.civex_dir / "steps" / "say"
    folder.mkdir(parents=True)
    (folder / "step.yaml").write_text(
        "name: say\nrun: cp in/config.json out/got.txt\n"
        "gives:\n  - {name: got, kind: value}\n"
        "config:\n  type: object\n  properties: {word: {type: string}}\n"
    )
    pin = sha256_of((folder / "step.yaml").read_text())
    uses = f"./steps/say@sha256:{pin}"
    row, _, _ = run({"id": "s", "uses": uses, "config": {"word": "hi"}})
    assert json.loads(row["outputs"]["ports"]["got"]["value"]) == {"word": "hi"}
