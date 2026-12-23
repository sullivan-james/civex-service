"""Running a workflow's steps: ports handed down, conditions, what each step's
row keeps, and what a run that stops or fails leaves."""

from __future__ import annotations

import dataclasses
import hashlib
import textwrap
from typing import Any

import pytest
import yaml

from civex.domain.library import sha256_of
from civex.domain.exceptions import JobCancelled, StepExecutionError
from civex.workflows import executor
from civex.workflows.definition import WorkflowDef
from civex.workflows.ports import PortError
from civex.workflows.progress import RUNS
from civex.workflows.workflow_context import WorkflowContext
from workflows.tasks import FakeRunner


@pytest.fixture
def go(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    dataset = make_collection("study")
    record = ctx.record_svc.add("study", "doc", {"title": "t"})
    ctx.commit()

    def run(text: str, given: dict[str, Any] | None = None, **kw: Any):
        wf = WorkflowDef.model_validate(
            {"format": 2, "name": "w", **yaml.safe_load(textwrap.dedent(text))}
        )
        extra = {k: kw.pop(k) for k in ("step_runner", "place", "job_id") if k in kw}
        wf_ctx = WorkflowContext(
            record=record, dataset=dataset, _app_ctx=ctx, workflow_name="w", **extra
        )
        return executor.run(wf, wf_ctx, {"__input__": given or {}}, **kw)

    run.folder = ctx.config.civex_dir / "steps" / "w"  # type: ignore[attr-defined]
    run.folder.mkdir(parents=True)  # type: ignore[attr-defined]
    run.ctx = ctx  # type: ignore[attr-defined]
    return run


CHAIN = """
steps:
  - id: make
    run: sh make.sh
    gives: {scores: {kind: table}, parts: {kind: files}, best: {kind: value}}
  - id: use
    run: sh use.sh
    gets: {rows: scores, parts: parts, top: best}
    gives: {said: {kind: value}}
"""


def test_every_kind_of_port_is_handed_down(go) -> None:
    (go.folder / "make.sh").write_text(
        "echo id,score > out/scores.csv; echo 001,0.9 >> out/scores.csv\n"
        "printf 'name,dtype\\nid,string\\nscore,float\\n' > out/scores.types.csv\n"
        "mkdir -p out/parts/deep; echo hello > out/parts/deep/a.txt\n"
        "printf 0.9 > out/best.txt; echo made\n"
        "echo 'one row only' > out/warnings.txt\n"
    )
    # A slot's name is what the step sees, whatever the port is called.
    (go.folder / "use.sh").write_text(
        'set -e; test -f in/rows.types.csv; test "$(cat in/top.txt)" = 0.9\n'
        "cat in/parts/deep/a.txt > out/said.txt\n"
    )
    make, use = go(CHAIN)
    assert (make["status"], use["status"]) == ("success", "success")
    assert (make["depends_on"], use["depends_on"]) == ([], ["make"])
    assert make["outputs"]["ports"]["scores"]["count"] == 1
    assert make["outputs"]["ports"]["scores"]["columns"] == ["id", "score"]
    assert make["outputs"]["ports"]["parts"]["count"] == 1
    assert make["outputs"]["log"] == ["made"]
    assert [w["message"] for w in make["outputs"]["warnings"]] == ["one row only"]
    assert use["depends_on"] == ["make"]
    assert use["inputs"]["rows"] == make["outputs"]["ports"]["scores"]
    assert use["outputs"]["ports"]["said"]["value"] == "hello"


def test_a_step_that_gives_less_than_it_says_fails(go) -> None:
    with pytest.raises(PortError, match="gave no n: write out/n.txt") as e:
        go('steps: [{id: s, run: "true", gives: {n: {kind: value}}}]')
    (row,) = e.value.step_executions  # type: ignore[attr-defined]
    assert row["status"] == "failed" and row["outputs"]["exit_code"] == 0


COND = """
inputs: {go: {type: value, default: %s}}
steps:
  - {id: a, run: "echo 5 > out/n.txt", gives: {n: {kind: value}}, if: "%s"}
  - {id: b, run: "cat in/n.txt", gets: {n: n}}
  - {id: c, run: "true"}
"""


@pytest.mark.parametrize(
    "default,cond,runs",
    [("true", "go", True), ("false", "go", False), ("3", "go > 2", True)],
)
def test_a_condition_reads_values_as_what_they_look_like(
    go, default, cond, runs
) -> None:
    rows = go(COND % (default, cond))
    # What gets a skipped step's port is skipped with it; the rest run.
    ran = "success" if runs else "skipped"
    assert [r["status"] for r in rows] == [ran, ran, "success"]


def test_a_condition_on_a_step_above(go) -> None:
    rows = go("""
        steps:
          - {id: a, run: "echo 5 > out/n.txt", gives: {n: {kind: value}}}
          - {id: b, run: "true", if: "n > 4"}
          - {id: c, run: "true", if: "n > 9"}
        """)
    assert [r["status"] for r in rows] == ["success", "success", "skipped"]


def test_a_step_is_skipped_when_any_port_it_gets_was(go) -> None:
    # Optional slots too: a Save short of its rows would write to the run's own
    # record, and a step of one's own would work on half of what it was given.
    folder = go.folder.parent / "tally"
    folder.mkdir()
    step = "name: tally\nrun: 'true'\ngets: [{name: n, kind: value, required: false}]\n"
    (folder / "step.yaml").write_text(step)
    pin = "sha256:" + sha256_of(step)
    rows = go(f"""
        inputs: {{go: {{type: value, default: false}}}}
        steps:
          - {{id: a, run: "exit 1", if: go,
              gives: {{t: {{kind: table}}, n: {{kind: value}}}}}}
          - {{id: b, uses: ./steps/tally@{pin}, gets: {{n: n}}}}
          - {{id: c, uses: civex/save, gets: {{rows: t}}, config: {{fields: {{title: x}}}}}}
          - {{id: d, uses: ./steps/tally@{pin}}}
        """)
    assert [r["status"] for r in rows] == ["skipped"] * 3 + ["success"]
    (record,) = go.ctx.record_svc.recently_changed("doc", 1)
    assert record.data == {"title": "t"}


def test_inputs_are_ports_values_and_stored_files(go) -> None:
    ctx = go.ctx
    refs = []
    for body in (b"first", b"second"):
        refs.append(ctx.file_svc.store_bytes(body, "x.txt").to_dict())
    assert refs[0]["sha256"] == hashlib.sha256(b"first").hexdigest()
    text = """
        inputs: {scans: {type: files}, cut: {type: value, default: 0.5}}
        steps:
          - id: s
            run: cat in/scans/x.txt in/scans/x-2.txt in/cut.txt > out/all.txt
            gets: {scans: scans, cut: cut}
            gives: {all: {kind: value}}
        """
    (row,) = go(text, {"scans": refs})
    assert row["outputs"]["ports"]["all"]["value"] == "firstsecond0.5"
    with pytest.raises(PortError, match="Give 'scans' when starting"):
        go(text)


def test_a_failed_step_ends_the_run_and_says_where(go) -> None:
    with pytest.raises(StepExecutionError) as e:
        go("""
            steps:
              - {id: one, run: echo fine}
              - {id: bad, run: "echo oops; exit 3"}
              - {id: never, run: "true"}
            """)
    rows = e.value.step_executions  # type: ignore[attr-defined]
    assert [(r["step_id"], r["status"]) for r in rows] == [
        ("one", "success"),
        ("bad", "failed"),
    ]
    assert rows[1]["outputs"]["log"] == ["oops"] and rows[1]["error"]
    envelope = e.value.envelope  # type: ignore[attr-defined]
    assert (envelope.step, envelope.kind) == ("bad", "process_exit")


def test_a_run_told_to_stop_ends_before_its_next_step(go) -> None:
    asked = iter([False, True])
    with pytest.raises(JobCancelled) as e:
        go(
            'steps: [{id: a, run: "true"}, {id: b, run: "true"}]',
            should_stop=lambda: next(asked),
        )
    assert [r["step_id"] for r in e.value.step_executions] == ["a"]  # type: ignore[attr-defined]


SAVE_TITLE = "steps: [{id: keep, uses: civex/save, config: {fields: {title: %s}}}]"


@pytest.mark.parametrize("asked", [1, 2])
def test_a_run_told_to_stop_saves_nothing(go, asked) -> None:
    # Before its save, and while it was saving.
    answers = iter([False] * asked + [True])
    with pytest.raises(JobCancelled) as e:
        go(SAVE_TITLE % "x", should_stop=lambda: next(answers))
    assert [r["step_id"] for r in e.value.step_executions] == ["keep"]  # type: ignore[attr-defined]
    (record,) = go.ctx.record_svc.recently_changed("doc", 1)
    assert record.data == {"title": "t"}


@pytest.mark.parametrize("deleted", [False, True])
def test_a_job_stopped_in_its_last_step_saves_nothing(go, deleted) -> None:
    ctx = go.ctx

    def stop(doc, work) -> None:
        from sqlalchemy import text

        with ctx._session.get_bind().begin() as other:  # another process
            if deleted:
                other.execute(text("DELETE FROM workflow_jobs"))
            else:
                other.execute(text("UPDATE workflow_jobs SET status='cancelled'"))

    ctx.project = dataclasses.replace(ctx.project, step_runner=FakeRunner(stop))
    _drain(
        ctx,
        "format: 2\nname: q\nsteps:\n"
        "  - {id: keep, uses: civex/save, config: {fields: {title: x}}}\n"
        "  - {id: last, run: 'true'}\n",
    )
    (record,) = ctx.record_svc.recently_changed("doc", 1)
    assert record.data == {"title": "t"}


def test_a_run_says_which_step_it_is_on_and_forgets_it_when_done(go) -> None:
    seen = []
    runner = FakeRunner(lambda doc, work: seen.append(RUNS.of(["job-1"])))
    go('steps: [{id: a, run: "true"}]', step_runner=runner, job_id="job-1")
    assert len(seen[0]) == 1 and RUNS.of(["job-1"]) == []
    assert runner.docs[0]["env"] == {"CIVEX_RUN_ID": "job-1"}


def test_a_shared_step_brings_its_own_files_and_command(go) -> None:
    folder = go.folder.parent / "count"
    folder.mkdir()
    (folder / "step.yaml").write_text(
        "name: count\nrun: sh count.sh\n"
        "gets:\n  - {name: rows, kind: table}\ngives:\n  - {name: n, kind: value}\n"
    )
    (folder / "count.sh").write_text("wc -l < in/rows.csv > out/n.txt\n")
    pin = "sha256:" + sha256_of((folder / "step.yaml").read_text())
    rows = go(f"""
        steps:
          - {{id: a, run: "echo x > out/t.csv", gives: {{t: {{kind: table}}}}}}
          - id: c
            uses: ./steps/count@{pin}
            gets: {{rows: t}}
            gives: {{lines: {{slot: n}}}}
        """)
    assert rows[1]["outputs"]["ports"]["lines"]["value"].strip() == "1"


def test_a_server_without_a_runner_runs_nothing_itself(go) -> None:
    with pytest.raises(StepExecutionError, match="no step runner"):
        go('steps: [{id: s, run: "true"}]', place="server")


def test_the_runs_time_budget_covers_all_its_steps(go) -> None:
    runner = FakeRunner()
    go(
        'needs: {resources: {timeout: 5}}\nsteps: [{id: s, run: "true", timeout: 90}]',
        step_runner=runner,
    )
    assert 0 < runner.docs[0]["timeout"] <= 5


# -- through the queue ---------------------------------------------------------


def _drain(ctx, text: str):
    from civex.cli.utils import drain_jobs

    folder = ctx.workflow_svc._dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "q.yaml").write_text(text)
    (record,) = ctx.record_svc.recently_changed("doc", 1)
    job = ctx.job_svc.enqueue_manual("q", record)
    ctx.commit()
    drain_jobs(ctx)
    return ctx.job_svc.get_job(job.id)


def test_a_finished_job_keeps_its_steps(go) -> None:
    job = _drain(
        go.ctx,
        "format: 2\nname: q\nsteps:\n"
        "  - {id: s, run: 'echo 7 > out/n.txt', gives: {n: {kind: value}}}\n",
    )
    assert job.status == "completed" and job.error_details is None
    (row,) = job.step_executions
    assert row["outputs"]["ports"]["n"]["value"] == "7"


def test_a_failed_job_keeps_the_envelope_and_its_steps(go) -> None:
    text = (
        "format: 2\nname: q\nsteps:\n"
        "  - {id: ok, run: 'true'}\n  - {id: bad, run: 'exit 4'}\n"
    )
    job = _drain(go.ctx, text)
    assert job.status == "failed"
    assert job.error_details == {
        "kind": "process_exit",
        "message": job.error,
        "retryable": False,
        "step": "bad",
    }
    assert [s["status"] for s in job.step_executions] == ["success", "failed"]
    _drain(go.ctx, text)
    assert go.ctx.job_svc.failure_counts_by_step() == {"run": 2}
