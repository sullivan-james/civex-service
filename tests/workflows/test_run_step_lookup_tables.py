"""A `run:` step reads its `context:` and `lookup:` from `$CIVEX_RECORDS`, and
hands a table to a later built-in as `$CIVEX_OUT/tables/<name>.csv`."""

from __future__ import annotations

import sys

import pytest

from civex.workflows import executor
from civex.workflows.builtins import BUILTINS
from civex.workflows.definition import WorkflowDef
from civex.workflows.step_runner import LocalStepRunner
from civex.workflows.workflow_context import WorkflowContext
from workflows.test_context_lookup import tree  # noqa: F401

_LOOKUP_STEP = """\
import json, os
out = {}
base = os.path.dirname(os.environ["CIVEX_INPUT_DIR"])
with open(os.environ["CIVEX_RECORDS"]) as f:
    for line in f:
        rec = json.loads(line)
        model = open(os.path.join(base, rec["lookup"]["model"])).read()
        out[rec["id"]] = {"label": model + "@" + rec["context"]["location"]}
with open(os.path.join(os.environ["CIVEX_OUT"], "set.json"), "w") as f:
    json.dump(out, f)
"""


def _run(wf_def, ctx, rec, ds, batch=None):
    wf_ctx = WorkflowContext(
        record=rec,
        dataset=ds,
        _app_ctx=ctx,
        batch=batch or [],
        step_runner=LocalStepRunner(ctx.config.civex_dir),
    )
    wf = WorkflowDef.model_validate(wf_def)
    return executor.run(wf, wf_ctx, BUILTINS)


def test_a_run_step_reads_its_lookup_file_and_context(ctx, tree) -> None:  # noqa: F811
    ds, sels = tree
    north = [s for s in sels][:5]  # north (3) and south (2): both have a model
    _run(
        {
            "name": "w",
            "steps": [
                {
                    "id": "classify",
                    "run": f"{sys.executable} - <<'PY'\n{_LOOKUP_STEP}PY\n",
                    "context": {"location": "encounter.location"},
                    "lookup": {
                        "model": {
                            "from": "classifiers",
                            "where": {"location": "{context.location}"},
                            "file": "model_file",
                        }
                    },
                    "group_by": "context.location",
                }
            ],
        },
        ctx,
        north[0],
        ds,
        batch=north,
    )
    ctx.commit()
    labels = sorted(ctx.record_svc.get(str(s.id)).data["label"] for s in north)
    assert labels == ["model-north@north"] * 3 + ["model-south@south"] * 2


def test_a_table_a_run_step_writes_reaches_a_later_builtin(ctx, tree) -> None:  # noqa: F811
    ds, sels = tree
    ctx.schema_svc.create("item")
    ctx.schema_svc.add_field("item", "name", "string")
    ctx.commit()
    code = (
        "import os\n"
        "d = os.path.join(os.environ['CIVEX_OUT'], 'tables'); os.makedirs(d)\n"
        "open(os.path.join(d, 'rows.csv'), 'w').write('name\\nfoo\\nbar\\n')\n"
    )
    _run(
        {
            "name": "w",
            "steps": [
                {"id": "make", "run": f"{sys.executable} - <<'PY'\n{code}PY\n"},
                {
                    "id": "save",
                    "plugin": "civex.save_records@1",
                    "config": {"schema": "item", "dataset": "study"},
                    "inputs": {"rows": "make.rows"},
                },
            ],
        },
        ctx,
        sels[0],
        ds,
    )
    ctx.commit()
    names = sorted(
        r.data["name"] for r in ctx.record_svc.find("study", schema_name="item")
    )
    assert names == ["bar", "foo"]


def test_a_bad_table_name_is_refused(tmp_path) -> None:
    from civex.domain.exceptions import StepContractError
    from civex.workflows.step_contract import read_step_tables

    (tmp_path / "tables").mkdir()
    (tmp_path / "tables" / "a b.csv").write_text("x\n1\n")
    with pytest.raises(StepContractError, match="name"):
        read_step_tables(tmp_path, None)
