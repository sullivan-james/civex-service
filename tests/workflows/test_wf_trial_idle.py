"""A trial holds no database transaction while a program step waits on the
host's step runner (when it has written nothing yet), and still writes nothing."""

from __future__ import annotations

import dataclasses

from civex.domain import features as f
from civex.project import Project
from civex.context import build_context
from civex.workflows.definition import parse_workflow
from civex.workflows.trial import try_workflow
import pytest

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


_WF = """
name: w
setup: {hub: {image: img:1}}
record_schema: doc
steps:
  - id: s
    run: ls
"""
_WRITES_FIRST = """
name: w
setup: {hub: {image: img:1}}
record_schema: doc
steps:
  - id: read
    plugin: civex.value_from_filename@1
    config: {field: subject}
  - id: save
    plugin: civex.set_fields@1
    config: {fields: {title: changed}}
  - id: s
    run: ls
"""


def _setup(ctx):
    ctx.schema_svc.create("doc")
    ctx.schema_svc.add_field("doc", "subject", "string")
    ctx.schema_svc.add_field("doc", "title", "string")
    ctx.collection_svc.create("c")
    rec = ctx.record_svc.add("c", "doc", {"subject": "Whale", "title": "old"})
    ctx.commit()
    return rec


def _host(ctx, seen):
    class Runner:
        def run(self, spec, request, work, timeout):
            # what a remote step is waiting in: is a transaction open?
            seen.append(host_ctx._session.in_transaction())
            return {"contract": 1, "set": {}}

    project = dataclasses.replace(
        Project.local(ctx.config),
        features=frozenset({f.WORKFLOW_RUNS}),
        step_runner=Runner(),
    )
    host_ctx = build_context(project)
    return host_ctx


def test_no_transaction_is_open_while_the_step_waits_and_nothing_is_kept(ctx) -> None:
    rec = _setup(ctx)
    seen: list[bool] = []
    host_ctx = _host(ctx, seen)
    try:
        result = try_workflow(host_ctx, parse_workflow(_WF), str(rec.id))
        assert result.ok, result.error
        assert seen == [False]
        # the trial left nothing, and the context is usable after it
        assert host_ctx.record_svc.get(str(rec.id)).data["title"] == "old"
    finally:
        host_ctx.close()


def test_a_trial_that_has_written_keeps_its_transaction(ctx) -> None:
    rec = _setup(ctx)
    seen: list[bool] = []
    host_ctx = _host(ctx, seen)
    try:
        result = try_workflow(host_ctx, parse_workflow(_WRITES_FIRST), str(rec.id))
        assert result.ok, result.error
        assert seen == [True]  # the earlier step's change must stay visible
        assert host_ctx.record_svc.get(str(rec.id)).data["title"] == "old"
    finally:
        host_ctx.close()
