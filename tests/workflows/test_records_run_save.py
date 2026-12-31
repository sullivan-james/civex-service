"""The whole of a workflow, run for real on this machine: Records reads the
project, a `run:` step works on its table with Python, Save saves it when the
run ends. (Its image is not used: no Docker here.)"""

from __future__ import annotations

import json
import textwrap

import pytest

from builtin_steps._steps import about
from civex.domain.exceptions import CivexError
from civex.services import table_files
from civex.workflows import executor
from civex.workflows.definition import parse_workflow
from civex.workflows.run import process_job
from civex.workflows.step_runner import LocalStepRunner
from workflows.may import on_this_machine, python_line

GRADE = """
import csv
rows = list(csv.DictReader(open('in/rows.csv', newline='')))
with open('out/graded.csv', 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['id', 'grade'])
    for r in rows:
        w.writerow([r['id'], 'high' if int(r['score']) > 5 else 'low'])
"""


@pytest.fixture
def lab(ctx, make_schema, make_collection):
    make_schema(
        "plate",
        fields=[
            ("code", "string"),
            ("score", "integer"),
            ("grade", "string"),
            ("raw", "file"),
            ("tags", "tags"),
            ("due", "date"),
            ("ok", "boolean"),
            ("depth", "float"),
        ],
    )
    make_collection("study")
    ctx.project.step_runner = on_this_machine(LocalStepRunner())
    ref = ctx.file_svc.store_bytes(b"raw bytes", "a.raw").to_dict()
    lab.records = [  # type: ignore[attr-defined]
        ctx.record_svc.add(
            "study",
            "plate",
            {
                "code": f"P{n}",
                "score": n,
                "raw": ref,
                "tags": ["x", "y, z"],
                "due": "2026-01-02",
                "ok": n % 2 == 0,
                "depth": n / 4,
            },
        )
        for n in (3, 7, 9)
    ]
    ctx.commit()

    def run(text: str, record: int = 0):
        folder = ctx.config.civex_dir / "workflows"
        folder.mkdir(parents=True, exist_ok=True)
        head = "format: 2\nname: grade\nenvironment: {image: python:3.12-slim}\n"
        (folder / "grade.yaml").write_text(head + textwrap.dedent(text))
        ctx.job_svc.enqueue_manual("grade", lab.records[record])  # type: ignore[attr-defined]
        ctx.commit()
        job = ctx.job_svc.claim_pending()
        ctx.commit()
        assert process_job(ctx, job, ctx.job_svc.find_workflow)
        return ctx.job_svc.get_job(job.id)

    run.ctx = ctx  # type: ignore[attr-defined]
    return run


def _grades(ctx) -> dict[str, str | None]:
    rows = ctx.record_svc.find("study", schema_name="plate")
    return {r.data["code"]: r.data.get("grade") for r in rows}


def test_records_then_python_then_save(lab) -> None:
    job = lab(f"""
    steps:
      - id: read
        uses: civex/records
        config: {{schema: plate, fields: [code, score]}}
        gives: {{plates: {{slot: records}}}}
      - id: work
        run: {json.dumps(python_line(GRADE))}
        gets: {{rows: plates}}
        gives: {{graded: {{kind: table}}}}
      - id: keep
        uses: civex/save
        gets: {{rows: graded}}
        config: {{schema: plate}}
    """)

    assert job.status == "completed", job.error
    assert _grades(lab.ctx) == {"P3": "low", "P7": "high", "P9": "high"}
    read, work, keep = job.step_executions
    assert read["outputs"]["ports"]["plates"]["count"] == 3
    # Not in the image it names, and the run says what that means.
    said = [w["message"] for w in work["outputs"]["warnings"]]
    assert any(
        "Docker isn't installed here" in m
        and "could reach your files and the internet" in m
        for m in said
    )
    assert (keep["outputs"]["updated"], keep["outputs"]["created"]) == (3, 0)
    assert {a["action"] for a in job.affected_records} == {"updated"}
    assert job.saving["save"]["saved"] == 3
    [looked] = read["provenance"]["lookups"]
    assert (looked["verb"], looked["rows"]) == ("records", 3)
    assert len(looked["sha256"]) == 64
    assert (
        len(work["provenance"]["task"]) == 64 and "run" in work["provenance"]["phases"]
    )
    batch = lab.ctx.history_svc.batch_of_run(str(job.id))
    assert batch is not None


SAME = """
    steps:
      - id: read
        uses: civex/records
        config: {schema: plate}
        gives: {plates: {slot: records}, held: {slot: files}}
      - id: same
        run: mkdir -p out/raw; cp in/rows.csv out/again.csv; cp in/rows.types.csv out/again.types.csv; cp -r in/raw/. out/raw/
        gets: {rows: plates, raw: held}
        gives: {again: {kind: table}, raw: {kind: files}}
      - id: keep
        uses: civex/save
        gets: {rows: again, files: raw}
        config: {schema: plate}
"""


def test_saving_what_was_read_changes_nothing(lab) -> None:
    job = lab(SAME)

    assert job.status == "completed", job.error
    keep = job.step_executions[-1]["outputs"]
    assert (keep["unchanged"], keep["updated"], keep["skipped"]) == (3, 0, 0), keep
    assert "warnings" not in keep
    assert lab.ctx.history_svc.batch_of_run(str(job.id)) is None


def test_a_step_that_fails_after_a_save_leaves_nothing_saved(lab) -> None:
    job = lab("""
    steps:
      - id: keep
        uses: civex/save
        config: {fields: {grade: low}}
      - id: break
        run: exit 3
    """)

    assert job.status == "failed" and job.error_details["step"] == "break"
    assert _grades(lab.ctx) == {"P3": None, "P7": None, "P9": None}
    assert not job.affected_records


def test_two_saves_are_one_change_and_a_later_refusal_undoes_the_first(lab) -> None:
    job = lab("""
    steps:
      - id: keep
        uses: civex/save
        config: {fields: {grade: low}}
      - id: table
        run: echo code,score > out/t.csv; echo P7,x >> out/t.csv
        gives: {t: {kind: table}}
      - id: more
        uses: civex/save
        gets: {rows: t}
        config:
          schema: plate
          match_on: [code]
          value_maps: {score: {values: {a: 1}, other: fail}}
    """)

    assert job.status == "failed" and job.error_details["step"] == "more"
    assert _grades(lab.ctx)["P3"] is None
    by_step = {s["step_id"]: s["status"] for s in job.step_executions}
    assert by_step == {"keep": "success", "table": "success", "more": "failed"}


LONG = """
format: 2
name: long
steps:
  - id: read
    uses: civex/records
    config: {schema: track, fields: [name, notes]}
    gives: {rows: {slot: records}}
  - id: work
    run: cat in/rows.csv > out/graded.csv
    gets: {rows: rows}
    gives: {graded: {kind: table}}
    split: row
  - id: keep
    uses: civex/save
    gets: {rows: graded}
    config: {schema: track, fields: {name: read}}
"""


def test_a_very_long_cell_goes_all_the_way_and_too_long_is_said(
    ctx, make_schema, make_collection, monkeypatch
) -> None:
    make_schema("track", fields=[("name", "string"), ("notes", "longtext")])
    make_collection("c")
    notes = "word " * 40_000 + "end"  # more than Python's own csv limit
    recs = [ctx.record_svc.add("c", "track", {"name": n, "notes": notes}) for n in "ab"]
    ctx.commit()
    wf_ctx = about(ctx, records=recs)
    *_, kept = executor.run(parse_workflow(LONG), wf_ctx)
    assert kept["outputs"]["updated"] == 2, kept["outputs"]
    assert ctx.record_svc.get(str(recs[0].id)).data == {"name": "read", "notes": notes}

    monkeypatch.setattr(table_files, "MAX_CELL_CHARS", 150_000)
    with pytest.raises(CivexError) as e:
        executor.run(parse_workflow(LONG), wf_ctx)
    assert str(e.value) == (
        "A cell in line 2 of the table is over 150,000 characters, the most one can "
        "hold: keep long content in a file"
    )
    (row,) = e.value.step_executions  # type: ignore[attr-defined]
    assert (row["step_id"], row["status"]) == ("read", "failed")


def test_a_run_held_for_review_saves_when_approved(lab) -> None:
    from civex.workflows.review import approve

    ctx = lab.ctx
    job = lab("""
    permissions: {review: true}
    steps:
      - id: table
        run: echo code,score > out/t.csv; echo P7,70 >> out/t.csv; echo P8,8 >> out/t.csv
        gives: {t: {kind: table}}
      - id: keep
        uses: civex/save
        gets: {rows: t}
        config: {schema: plate, collection: study, match_on: [code]}
    """)

    assert job.status == "review" and job.saving["held_count"] == 2
    assert set(_grades(ctx)) == {"P3", "P7", "P9"}
    assert "records_saved" not in job.step_executions[-1]["outputs"]
    done = approve(ctx, job.id, ctx.job_svc.find_workflow)
    scores = {
        r.data["code"]: r.data["score"]
        for r in ctx.record_svc.find("study", schema_name="plate")
    }
    assert done.status == "completed" and done.saving["approved_count"] == 2
    assert scores == {"P3": 3, "P7": 70, "P9": 9, "P8": 8}
