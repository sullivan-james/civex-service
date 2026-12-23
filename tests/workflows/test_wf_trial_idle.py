"""A trial holds no database transaction while a step waits on the host's step
runner (when it has written nothing yet), and still writes nothing."""

from __future__ import annotations

import dataclasses

import pytest

from civex.context import build_context
from civex.domain import features as f
from civex.project import Project
from civex.workflows.definition import parse_workflow
from civex.workflows.trial import try_workflow
from workflows.tasks import FakeRunner

_WF = """
format: 2
name: w
environment: {image: "img:1"}
triggers: {record_created: {schema: doc}}
steps:
  - {id: s, run: ls, lookups: %s}
"""


@pytest.mark.parametrize(
    "lookups,wrote,held",
    [
        ("false", False, False),
        ("false", True, True),  # what was written must stay visible
        ("true", False, True),  # its lookups are answered from it
    ],
)
def test_a_transaction_is_open_only_when_it_must_be(ctx, lookups, wrote, held) -> None:
    ctx.schema_svc.create("doc")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {})
    ctx.commit()
    seen: list[bool] = []
    runner = FakeRunner(lambda *_: seen.append(here._session.in_transaction()))
    project = dataclasses.replace(
        Project.local(ctx.config),
        features=frozenset({f.WORKFLOW_RUNS}),
        step_runner=runner,
    )
    here = build_context(project)
    try:
        wf = parse_workflow(_WF % lookups)
        result = try_workflow(here, wf, str(rec.id), wrote=wrote)
        assert result.ok, result.error
        assert seen == [held]
        assert here.record_svc.get(str(rec.id)).data == {}
    finally:
        here.close()
