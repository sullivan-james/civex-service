"""A test says what each command step was given in its variables."""

from __future__ import annotations

import dataclasses

from civex.context import build_context
from civex.domain import features as f
from civex.project import Project
from civex.workflows.definition import parse_workflow
from civex.workflows.step_runner import LocalStepRunner
from civex.workflows.trial import try_workflow
import pytest

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")



def test_a_try_shows_the_values_a_script_got(ctx) -> None:
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {"title": "t"})
    ctx.commit()
    here = build_context(
        dataclasses.replace(
            Project.local(ctx.config),
            features=frozenset({f.WORKFLOW_RUNS}),
            step_runner=LocalStepRunner(),
        )
    )
    wf = parse_workflow(
        'name: w\nrecord_schema: doc\nsteps:\n  - id: a\n    run: test -s "$CIVEX_RECORDS"\n'
    )
    result = try_workflow(here, wf, str(rec.id))
    assert result.ok
    got = result.steps[0]["outputs"]["variables"]
    assert got["CIVEX_RECORD_ID"] == str(rec.id)
    assert got["CIVEX_RECORD_COUNT"] == "1"
    assert {"CIVEX_RECORDS", "CIVEX_IN", "CIVEX_OUT", "CIVEX_ARTIFACTS"} <= set(got)
