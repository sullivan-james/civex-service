"""`context:` (fields from records above) and `lookup:` (files from another
collection), `group_by`, and what the dry run shows."""

from __future__ import annotations

import textwrap

import pytest

from civex.domain import permissions as p
from civex.domain.permissions import Permissions
from civex.workflows.definition import StepRun


@pytest.fixture()
def tree(ctx, make_schema, make_collection):
    make_schema("encounter", fields=[("location", "string")])
    ctx.schema_svc.create("recording", parent="encounter")
    ctx.schema_svc.create("selection", parent="recording")
    ctx.schema_svc.add_field("selection", "label", "string")
    make_schema("classifier", fields=[("location", "string"), ("model_file", "file")])
    study = make_collection("study")
    classifiers = make_collection("classifiers")
    for loc in ("north", "south"):
        ref = ctx.file_svc.store_bytes(
            f"model-{loc}".encode(), "m.bin", str(classifiers.id)
        )
        ctx.record_svc.add(
            "classifiers", "classifier", {"location": loc, "model_file": ref.to_dict()}
        )
    sels = []
    for loc, n in (("north", 3), ("south", 2), ("east", 1)):
        enc = ctx.record_svc.add("study", "encounter", {"location": loc})
        rec = ctx.record_svc.add("study", "recording", {}, parent_record_id=str(enc.id))
        for _ in range(n):
            sels.append(
                ctx.record_svc.add(
                    "study", "selection", {}, parent_record_id=str(rec.id)
                )
            )
    ctx.commit()
    return study, sels


def _spec(**extra) -> StepRun:
    return StepRun.model_validate(
        {
            "script": "steps/c.py",
            "context": {"location": "encounter.location"},
            "lookup": {
                "model": {
                    "from": "classifiers",
                    "where": {"location": "{context.location}"},
                    "file": "model_file",
                    **extra.pop("lk", {}),
                }
            },
            **extra,
        }
    )


def test_format_checks_context_and_group_by() -> None:
    for bad in (
        {"command": "true", "context": {"x": "nofield"}},
        {
            "command": "true",
            "lookup": {"m": {"from": "c", "where": {"a": "{context.zz}"}, "file": "f"}},
        },
        {"command": "true", "group_by": "context.nope"},
    ):
        with pytest.raises(ValueError):
            StepRun.model_validate(bad)


def test_saving_refuses_a_lookup_the_actor_cannot_read(tree, ctx) -> None:
    from civex.config import FileConfigStore, load_config_at
    from civex.context import build_context
    from civex.domain.exceptions import WorkflowValidationError
    from civex.project import Project

    yaml_text = textwrap.dedent(
        """
        name: w
        steps:
          - id: s
            run:
              command: "true"
              context: {location: encounter.location}
              lookup: {model: {from: %s, where: {location: "{context.location}"}, file: model_file}}
        """
    )
    ctx.workflow_svc.check(yaml_text % "classifiers")
    with pytest.raises(WorkflowValidationError, match="no collection"):
        ctx.workflow_svc.check(yaml_text % "nowhere")
    classifiers = ctx.dataset_svc.get("classifiers")
    root = ctx.config.project_root
    limited = build_context(
        Project(
            config=load_config_at(root),
            config_store=FileConfigStore(root),
            permissions=Permissions.of(
                p.READ, read_collections=[ctx.dataset_svc.get("study").id]
            ),
        )
    )
    try:
        assert classifiers.id
        with pytest.raises(WorkflowValidationError, match="no collection"):
            limited.workflow_svc.check(yaml_text % "classifiers")
    finally:
        limited.close()
