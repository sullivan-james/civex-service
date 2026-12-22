"""Where the host keeps what each step took in and gave itself (`KeepsStepFlow`,
`Project.keeps_step_flow`), civex's runs keep none of it: only status, timing,
errors and how many (for the page's step cards). The host gets the steps as
they ran on the runs `run_pending` returns. Here (no such host) they are kept.
Running again on the failed records works either way."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from workflows.may import on_this_machine, python_line
from civex.config import FileConfigStore, load_config_at
from civex.context import build_context, build_local_context
from civex.db.models import StepExecution
from civex.domain import features, permissions as p
from civex.domain.permissions import Permissions
from civex.project import Project, scaffold_project
from civex.workflows.definition import WorkflowDef
from civex.workflows.hosted_runs import host_keeps_step_flow
from civex.workflows.run import run_job, run_pending
from civex.workflows.step_counts import COUNTS_KEY
from civex.workflows.step_runner import LocalStepRunner

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


SECRET = "hunter2-sekrit"

# Prints a secret, and fails on a record
# labelled "bad" until the file `fixed` exists in the project.
_CODE = (
    "import json, os, sys\n"
    "recs = [json.loads(l) for l in open(os.environ['CIVEX_RECORDS'])]\n"
    "bad = [r for r in recs if r['fields'].get('label') == 'bad']\n"
    f"if bad and not os.path.exists({{fixed!r}}):\n"
    "    sys.exit('bad record')\n"
    "out = os.environ['CIVEX_OUT']\n"
    f"print({SECRET!r})\n"
)


def _wf(fixed: Path) -> WorkflowDef:
    code = _CODE.replace("{fixed!r}", repr(str(fixed)))
    return WorkflowDef.model_validate(
        {
            "name": "tag",
            "setup": {"hub": {"image": "img:1"}},
            "triggers": {"record_created": {"schema": "sample"}},
            "steps": [
                {
                    "id": "s",
                    "run": python_line(code),
                }
            ],
        }
    )


@pytest.fixture()
def world(tmp_path: Path):
    root = tmp_path / "p"
    scaffold_project(root)
    owner = build_local_context(load_config_at(root))
    owner.schema_svc.create("sample")
    owner.schema_svc.add_field("sample", "label", "string")
    owner.collection_svc.create("c")
    recs = [
        owner.record_svc.add("c", "sample", {"label": label}) for label in ("ok", "bad")
    ]
    owner.commit()

    def project(keeps: bool) -> Project:
        return Project(
            config=load_config_at(root),
            config_store=FileConfigStore(root),
            actor="bot",
            permissions=Permissions.of(p.READ, p.WRITE_RECORDS),
            features=frozenset({features.WORKFLOW_RUNS}),
            step_runner=on_this_machine(LocalStepRunner(root / "_civex")),
            keeps_step_flow=keeps,
        )

    yield owner, recs, project, root
    owner.close()


def _run(project: Project, wf: WorkflowDef, recs) -> list:
    ctx = build_context(project)
    for r in recs:
        ctx.job_svc.enqueue_run(wf, [r], place="server")
    ctx.commit()
    ctx.close()
    return run_pending(project, workflows={wf.name: wf}, place="server")


def _rows(project: Project) -> list[StepExecution]:
    ctx = build_context(project)
    try:
        return list(ctx._session.query(StepExecution).all())
    finally:
        ctx.close()


@pytest.mark.parametrize("keeps", [True, False])
def test_step_flow_is_kept_only_where_the_host_does_not_keep_it(
    world, keeps: bool
) -> None:
    _, recs, project, root = world
    pr = project(keeps)
    assert host_keeps_step_flow(pr) is keeps
    done = _run(pr, _wf(root / "fixed"), recs)
    assert sorted(r.status for r in done) == ["completed", "failed"]

    # The host gets the steps as they ran, either way.
    ok = next(r for r in done if r.status == "completed")
    step = next(s for s in ok.step_executions if s["step_id"] == "s")
    assert SECRET in step["outputs"]["log"]

    # The failed run carries its own steps: the failing one, with its error
    # and what it was given.
    bad = next(r for r in done if r.status == "failed")
    assert bad.step_executions is not None
    bad_step = next(s for s in bad.step_executions if s["step_id"] == "s")
    assert bad_step["status"] == "failed" and bad_step["error"]
    assert SECRET not in repr(bad_step["outputs"])

    every = _rows(pr)
    rows = [r for r in every if r.step_id == "s"]
    assert sorted(r.status for r in rows) == ["failed", "success"]
    assert all(r.duration_seconds is not None for r in rows)
    failed = next(r for r in rows if r.status == "failed")
    assert failed.error
    stored = repr([(r.inputs, r.outputs) for r in every])
    if keeps:
        assert SECRET not in stored and "'v'" not in stored
        assert all(r.inputs is None for r in every)
        assert all(set(r.outputs or {}) <= {COUNTS_KEY} for r in every)
    else:
        assert SECRET in stored


@pytest.mark.parametrize("keeps", [True, False])
def test_running_again_on_the_failed_records_works_without_stored_flow(
    world, keeps: bool
) -> None:
    _, recs, project, root = world
    pr = project(keeps)
    wf = _wf(root / "fixed")
    done = _run(pr, wf, recs)
    failed = [r for r in done if r.status == "failed"]
    assert [str(r.record_id) for r in failed] == [str(recs[1].id)]

    (root / "fixed").write_text("")
    ctx = build_context(pr)
    try:
        again = [
            ctx.job_svc.enqueue_run(
                wf, [ctx.record_svc.get(str(r.record_id))], place="server"
            )
            for r in failed
        ]
        ctx.commit()
    finally:
        ctx.close()
    (rerun,) = run_pending(
        pr, workflows={wf.name: wf}, place="server", job_ids=[j.id for j in again]
    )
    assert rerun.status == "completed", rerun.error
    step = next(s for s in rerun.step_executions if s["step_id"] == "s")
    assert SECRET in step["outputs"]["log"]


def test_a_host_project_with_kept_flow_hosted_runs_counts_as_keeping_it() -> None:
    class Keeps:
        def step_flow(self, run_id, step_id, record_id):
            return None

    plain = Project(config=None, config_store=None)  # type: ignore[arg-type]
    assert host_keeps_step_flow(plain) is False
    assert host_keeps_step_flow(dataclasses.replace(plain, hosted_runs=Keeps()))
    assert (
        host_keeps_step_flow(dataclasses.replace(plain, hosted_runs=object())) is False
    )


def test_run_job_hands_the_host_the_steps_as_they_ran(world) -> None:
    _, recs, project, root = world
    pr = project(True)
    wf = _wf(root / "fixed")
    ctx = build_context(pr)
    job = ctx.job_svc.enqueue_run(wf, [recs[0]], place="server")
    ctx.commit()
    ctx.close()
    run = run_job(pr, job.id, workflows={wf.name: wf})
    assert run is not None and run.status == "completed", run
    step = next(s for s in run.step_executions if s["step_id"] == "s")
    assert SECRET in step["outputs"]["log"]
    assert all(r.inputs is None for r in _rows(pr))
