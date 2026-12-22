"""What a run hands each step (`step_flow.GIVEN_KEY`), as its page shows it: the
records a step got with their fields, the steps it took from, and for Save to
record the changes it saved. A run of many records keeps every step whole
while it fits, and the page can narrow a step to one record."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from workflows.may import on_this_machine, python_line
from civex.config import FileConfigStore, load_config_at
from civex.context import build_context, build_local_context
from civex.domain import features, permissions as p
from civex.domain.permissions import Permissions
from civex.project import Project, scaffold_project
from civex.server.models import run_stories
from civex.workflows.definition import WorkflowDef
from civex.workflows.run import run_pending
from civex.workflows.step_flow import (
    FLOW_STEP_MAX_BYTES,
    GIVEN_KEY,
    given_of,
    narrow_to_record,
    step_flow,
)
from civex.workflows.step_runner import LocalStepRunner

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


BOOKS = 50

# Gives `shelves` (a count) and proposes a new shelf mark for every book.
_CODE = (
    "import json, os\n"
    "recs = [json.loads(l) for l in open(os.environ['CIVEX_RECORDS'])]\n"
    "out = os.environ['CIVEX_OUT']\n"
    "open(os.path.join(out, 'shelves'), 'w').write(str(len(recs)))\n"
    "json.dump({r['id']: {'shelf': 'B-' + r['fields']['title'][-2:]}\n"
    "           for r in recs}, open(os.path.join(out, 'set.json'), 'w'))\n"
)


def _wf() -> WorkflowDef:
    return WorkflowDef.model_validate(
        {
            "name": "shelve",
            "setup": {"hub": {"image": "img:1"}},
            "triggers": {"record_created": {"schema": "book"}},
            "batch": True,
            "steps": [
                {
                    "id": "mark",
                    "run": python_line(_CODE),
                },
            ],
            "permissions": {
                "data": [{"kind": "book", "fields": ["shelf"], "can": ["update"]}]
            },
        }
    )


@pytest.fixture()
def library(tmp_path: Path):
    root = tmp_path / "p"
    scaffold_project(root)
    owner = build_local_context(load_config_at(root))
    owner.schema_svc.create("book")
    for f in ("title", "author", "summary", "shelf"):
        owner.schema_svc.add_field("book", f, "string")
    owner.collection_svc.create("catalogue")
    books = [
        owner.record_svc.add(
            "catalogue",
            "book",
            {
                "title": f"Book {i:02d}",
                "author": f"Author {i}",
                "summary": "A long summary. " * 40,
            },
        )
        for i in range(BOOKS)
    ]
    owner.commit()
    project = Project(
        config=load_config_at(root),
        config_store=FileConfigStore(root),
        actor="bot",
        permissions=Permissions.of(p.READ, p.WRITE_RECORDS),
        features=frozenset({features.WORKFLOW_RUNS}),
        step_runner=on_this_machine(LocalStepRunner(root / "_civex")),
    )
    yield books, project
    owner.close()


def test_a_batch_run_keeps_what_each_step_got_and_gave(library) -> None:
    books, project = library
    wf = _wf()
    ctx = build_context(project)
    ctx.job_svc.enqueue_run(wf, books, place="server")
    ctx.commit()
    ctx.close()
    (run,) = run_pending(project, workflows={wf.name: wf}, place="server")
    assert run.status == "completed", run.error
    steps = {s["step_id"]: s for s in run.step_executions}

    given = steps["mark"]["inputs"][GIVEN_KEY]
    assert given["count"] == BOOKS
    assert given["records"][0]["fields"]["author"] == "Author 0"
    assert given["files"] == [] and given["staged"] == 0
    assert set(steps) == {"mark"}  # saving is the run's last phase, not a step
    ctx = build_context(project)
    try:
        shelves = [ctx.record_svc.get(str(b.id)).data.get("shelf") for b in books]
    finally:
        ctx.close()
    assert all(str(s).startswith("B-") for s in shelves)

    # Kept for the page: every book and every proposed value, nothing cut.
    kept = {s["step_id"]: s for s in step_flow(run.step_executions)}
    assert kept["mark"]["clipped"] is None
    assert len(kept["mark"]["inputs"][GIVEN_KEY]["records"]) == BOOKS
    rows = kept["mark"]["outputs"]["updates"]["kinds"][0]["rows"]
    assert len(rows) == BOOKS
    assert rows[0]["values"]["shelf"]["new"].startswith("B-")
    assert "…" not in json.dumps(kept)

    # One book's view of the same steps.
    one = narrow_to_record(kept["mark"], str(books[3].id))
    assert [r["id"] for r in one["inputs"][GIVEN_KEY]["records"]] == [str(books[3].id)]
    (k,) = one["outputs"]["updates"]["kinds"]
    assert [r["record"] for r in k["rows"]] == [str(books[3].id)]
    assert k["updated"] == 1 and one["outputs"]["updates"]["records"] == 1

    # The step cards count records got.
    ctx = build_context(project)
    try:
        cards = run_stories(ctx.job_svc.step_outputs([run.id]))
    finally:
        ctx.close()
    got = {g.name: g.count for g in cards["mark"]["got"]}
    assert got["records"] == BOOKS


def test_a_step_over_its_budget_is_cut_and_says_so() -> None:
    record = {"id": "r", "name": "Book", "fields": {"summary": "x" * 10_000}}
    huge = {"count": 1, "records": [record] * 400}
    (s,) = step_flow([{"step_id": "s", "inputs": {GIVEN_KEY: huge}, "outputs": {}}])
    assert s["clipped"] in ("values", "names")
    assert len(json.dumps(s)) <= FLOW_STEP_MAX_BYTES


def test_given_names_the_steps_it_took_from() -> None:
    assert given_of(refs={"rows": "read.rows", "n": "read.count"}) == {
        "from": {"read": ["rows", "count"]}
    }


def test_a_change_names_the_file_it_attaches_and_keeps_long_values() -> None:
    from types import SimpleNamespace

    from civex.workflows.step_contract import StepChanges, summarize_updates

    book = SimpleNamespace(
        id="b1", natural_name="Book 01", schema_name="book", data={"blurb": "old"}
    )
    changes = StepChanges()
    changes.set = {"b1": {"blurb": "y" * 400}}
    changes.files = [{"record": "b1", "field": "cover", "path": "b1/cover.png"}]
    summary = summarize_updates(changes, [book])
    assert summary is not None
    (kind,) = summary["kinds"]
    (row,) = kind["rows"]
    assert row["values"]["blurb"]["new"] == "y" * 400
    assert row["values"]["cover"]["new"] == {"file": "cover.png"}
    assert kind["files"] == 1 and kind["fields"] == ["blurb", "cover"]


def test_records_from_collections_the_caller_cannot_read_are_left_out() -> None:
    from civex.workflows.step_flow import readable_given

    given = {
        "count": 2,
        "records": [
            {"id": "a", "collection": "open", "fields": {"title": "A"}},
            {"id": "b", "collection": "closed", "fields": {"title": "B"}},
        ],
    }
    row = {"op": "update", "values": {"title": {"old": "A", "new": "B"}}}
    updates = {
        "records": 2,
        "kinds": [
            {
                "kind": "book",
                "updated": 2,
                "rows": [
                    {**row, "record": "a", "collection": "open"},
                    {**row, "record": "b", "collection": "closed"},
                ],
            }
        ],
    }
    step = {
        "step_id": "s",
        "inputs": {GIVEN_KEY: given},
        "outputs": {"updates": updates},
    }
    kept = readable_given(step, lambda c: c == "open")
    shown = kept["inputs"][GIVEN_KEY]
    assert [r["id"] for r in shown["records"]] == ["a"] and shown["count"] == 2
    (kind,) = kept["outputs"]["updates"]["kinds"]
    assert [r["record"] for r in kind["rows"]] == ["a"] and kind["updated"] == 2
    assert readable_given(step, lambda c: True) is step
