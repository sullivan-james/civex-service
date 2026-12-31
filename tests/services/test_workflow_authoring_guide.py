"""GetWorkflowAuthoringGuideTool's built-in plugin reference table (CIVEX-144)
is generated from the steps' `step.yaml` per call rather than
hand-maintained -- these tests assert it can't drift from what a plugin's
declared contract actually is, which is the whole reason the old hardcoded
table was a problem in the first place.
"""

from __future__ import annotations

from civex.context import AppContext
from civex.workflows.interface import builtin_names
from civex.services.ai.tools.base import AiToolContext
from civex.services.ai.tools.builtins.workflow_tools import (
    GetWorkflowAuthoringGuideTool,
    _format_builtin_reference,
)


def _tool_ctx(ctx: AppContext) -> AiToolContext:
    return AiToolContext(
        schema_svc=ctx.schema_svc,
        collection_svc=ctx.collection_svc,
        record_svc=ctx.record_svc,
        job_svc=ctx.job_svc,
        workflow_svc=ctx.workflow_svc,
        _app_ctx=ctx,
    )


def test_guide_lists_every_builtin_with_its_declared_config_and_io(
    ctx: AppContext,
) -> None:
    guide = GetWorkflowAuthoringGuideTool().run({}, _tool_ctx(ctx))
    for step_id in builtin_names():
        assert step_id in guide

    # Save: every port may be left out, and it gives nothing.
    assert "gets: rows?, files?, value?" in guide
    # Every setting it takes, none of them needed.
    assert "config: {pattern?, read_as?, date_format?}" in guide


def test_format_builtin_reference_marks_optional_keys_with_question_mark():
    registered = [
        {
            "id": "civex.example",
            "config_schema": {
                "properties": {"required_key": {}, "optional_key": {"default": 1}},
                "required": ["required_key"],
            },
            "gets": [{"name": "in", "kind": "table", "required": False}],
            "gives": [{"name": "out", "kind": "table", "required": True}],
        }
    ]
    line = _format_builtin_reference(registered)
    assert "config: {required_key, optional_key?}" in line
    assert "gets: in?" in line and "gives: out" in line


def test_format_builtin_reference_omits_config_and_io_segments_when_empty():
    """A plugin with no config keys and no ports (an edge case, but
    a legal one) renders as just its id -- no dangling 'config: {}' or
    'gets: '."""
    registered = [
        {
            "id": "civex.bare",
            "config_schema": {"properties": {}, "required": []},
            "gets": [],
            "gives": [],
        }
    ]
    assert _format_builtin_reference(registered) == "civex.bare"


def test_guide_teaches_only_the_format_there_is(ctx: AppContext) -> None:
    guide = GetWorkflowAuthoringGuideTool().run({}, _tool_ctx(ctx))
    assert "format: 2" in guide and "in/NAME.csv" in guide
    # Nothing of format 1 is taught, as a step or as a way to hand things over.
    for old in ("plugin:", "record_schema", "CIVEX_OUT", "set.json", "civex."):
        assert old not in guide, old
