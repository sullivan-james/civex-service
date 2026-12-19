"""The host surface: definitions, trigger matching over the feed, schedules."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from civex.config import FileConfigStore, load_config_at
from civex.domain import permissions as p
from civex.domain.permissions import Permissions
from civex.project import Project
from civex.workflows.host import (
    feed_head,
    list_definitions,
    match_triggers,
    next_fire,
    passing,
    run_pending,
    save_capabilities,
)

_WF = """
name: tag
setup: {hub: {image: img:1}}
batch: true
needs: {capabilities: [read]}
permissions: {secrets: [T]}
triggers:
  record_created: {schema: doc}
  schedule: {cron: "0 2 * * *", schema: doc, limit: 10}
steps:
  - id: s
    run: ls
"""


def test_definitions_have_summary_and_a_stable_hash() -> None:
    defs, problems = list_definitions(
        {"tag": _WF, "bad": "name: [", "dev": "name: d\nsteps: []"}
    )
    assert set(problems) == {"bad"}
    tag = next(d for d in defs if d.name == "tag")
    assert tag.places == ["hub", "computers"] and tag.schedule == "0 2 * * *"
    assert tag.batch and tag.permissions["secrets"] == ["T"]
    again, _ = list_definitions({"tag": _WF})
    assert again[0].sha256 == tag.sha256
    changed, _ = list_definitions({"tag": _WF + "# x\n"})
    assert changed[0].sha256 != tag.sha256


def test_saving_needs_what_the_data_rules_allow_not_only_the_capabilities() -> None:
    # A step that only finds records while it runs, but whose changes update
    # one kind: whoever saves them must be able to write records.
    wf = _WF.replace(
        "permissions: {secrets: [T]}",
        "permissions:\n  data:\n    - {kind: doc, fields: [a], can: [update]}\n"
        "    - {collection: old, can: [delete]}",
    ).replace("capabilities: [read]", "capabilities: [find_records]")
    (d,), _ = list_definitions({"tag": wf})
    assert save_capabilities(d) == ["delete", "find_records", "write_records"]
    (plain,), _ = list_definitions({"tag": _WF})
    assert save_capabilities(plain) == ["read"]
    (open_,), _ = list_definitions(
        {"tag": _WF.replace("needs: {capabilities: [read]}\n", "")}
    )
    assert save_capabilities(open_) is None


def test_next_fire() -> None:
    t = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    assert next_fire("0 2 * * *", t) == datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)


@pytest.fixture()
def project(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    make_collection("c")
    return ctx, Project(
        config=load_config_at(ctx.config.project_root),
        config_store=FileConfigStore(ctx.config.project_root),
        actor="bot",
        permissions=Permissions.of(p.READ, p.WRITE_RECORDS),
    )


def test_match_triggers_reads_the_feed_range_in_bulk(project) -> None:
    ctx, proj = project
    defs, _ = list_definitions({"tag": _WF})
    recs = [ctx.record_svc.add("c", "doc", {"title": str(i)}) for i in range(3)]
    ctx.commit()
    scan = match_triggers(proj, defs, after=0)
    created = next(m for m in scan.matches if m.event == "record_created")
    assert created.workflow == "tag"
    assert sorted(created.record_ids) == sorted(str(r.id) for r in recs)
    assert not scan.more and scan.through > 0
    # Who made the entries: written on this server, so its actor, no device.
    assert created.causes and all(d is None for _, d in created.causes)
    # Nothing after the end; a device workflow isn't matched for "server".
    assert match_triggers(proj, defs, after=scan.through).matches == []
    dev, _ = list_definitions(
        {
            "d": _WF.replace("setup: {hub: {image: img:1}}\n", "")
            .replace('  schedule: {cron: "0 2 * * *", schema: doc, limit: 10}\n', "")
            .replace("permissions: {secrets: [T]}\n", "")
        }
    )
    assert match_triggers(proj, dev, after=0).matches == []
    limited = match_triggers(proj, defs, after=0, max_entries=1)
    assert limited.more


def test_match_triggers_keeps_the_records_its_condition_lets_through(project) -> None:
    ctx, proj = project
    held = _WF.replace(
        "  schedule:", '  where: {field: title, op: eq, value: "1"}\n  schedule:'
    )
    defs, problems = list_definitions(
        {"tag": held, "other": _WF.replace("tag", "other")}
    )
    assert problems == {}
    recs = [ctx.record_svc.add("c", "doc", {"title": str(i)}) for i in range(3)]
    ctx.commit()
    scan = match_triggers(proj, defs, after=0)
    by = {m.workflow: m for m in scan.matches if m.event == "record_created"}
    assert by["tag"].record_ids == [str(recs[1].id)]
    assert len(by["other"].record_ids) == 3  # no condition: every record
    ids = [str(r.id) for r in recs]
    (tag,) = [d for d in defs if d.name == "tag"]
    assert passing(proj, tag, ids) == [str(recs[1].id)]
    (other,) = [d for d in defs if d.name == "other"]
    assert passing(proj, other, ids) == ids
    assert passing(proj, other.workflow, ids) == ids
    none = held.replace('value: "1"', 'value: "9"')
    defs, _ = list_definitions({"tag": none})
    assert [
        m
        for m in match_triggers(proj, defs, after=0).matches
        if m.event == "record_created"
    ] == []


def test_scheduled_runs_select_records_or_none(project) -> None:
    ctx, proj = project
    from civex.workflows.definition import parse_workflow

    wf = parse_workflow(_WF)
    assert ctx.job_svc.enqueue_scheduled(wf) == []  # no docs yet: nothing to do
    for i in range(3):
        ctx.record_svc.add("c", "doc", {"title": str(i)})
    ctx.commit()
    jobs = ctx.job_svc.enqueue_scheduled(wf)
    assert len(jobs) == 1 and jobs[0].batch_size == 3 and jobs[0].trigger == "schedule"
    bare = parse_workflow(
        "name: n\nsetup: {hub: {image: img:1}}\ntriggers:\n  schedule: {cron: '* * * * *'}\n"
        "steps:\n  - id: s\n    plugin: civex.files@1\n    config: {source: run}\n"
    )
    (job,) = ctx.job_svc.enqueue_scheduled(bare)
    ctx.commit()
    assert job.record_id is None and job.schema_name == ""
    got = ctx.job_svc.get_job(job.id)
    assert got is not None and got.record_id is None


def test_a_recordless_run_executes(project) -> None:
    ctx, proj = project
    from civex.workflows.definition import parse_workflow

    wf = parse_workflow(
        "name: n\nsetup: {hub: {image: img:1}}\ntriggers:\n  schedule: {cron: '* * * * *'}\n"
        "steps:\n  - id: s\n    plugin: civex.files@1\n    config: {source: folder, folder: '.'}\n"
    )
    ctx.job_svc.enqueue_scheduled(wf)
    ctx.commit()
    (run,) = run_pending(proj, workflows={"n": wf}, place="server")
    assert run.record_id is None and run.status in ("completed", "failed")


def test_an_edit_to_a_named_field_matches_record_updated(
    ctx, make_schema, make_collection
) -> None:
    """Records keep values under field ids and an edit travels as a delta; a
    trigger names fields. The edit of `title` starts the workflow, an edit of
    another field does not."""
    make_schema("note", fields=[("title", "string"), ("body", "string")])
    make_collection("n")
    proj = Project(
        config=load_config_at(ctx.config.project_root),
        config_store=FileConfigStore(ctx.config.project_root),
        actor="bot",
        permissions=Permissions.of(p.READ, p.WRITE_RECORDS),
    )
    defs, _ = list_definitions(
        {
            "t": "name: t\nsetup: {hub: {image: img:1}}\ntriggers:\n  record_updated: {schema: note, fields: [title]}\n"
            "steps:\n  - id: s\n    run: ls\n"
        }
    )
    rec = ctx.record_svc.add("n", "note", {"title": "a", "body": "x"})
    ctx.commit()
    start = feed_head(proj)
    ctx.record_svc.update(str(rec.id), {"title": "a", "body": "y"})
    ctx.commit()
    after_body = match_triggers(proj, defs, after=start)
    assert after_body.matches == []
    mid = feed_head(proj)
    ctx.record_svc.update(str(rec.id), {"title": "b", "body": "y"})
    ctx.commit()
    scan = match_triggers(proj, defs, after=mid)
    assert [(m.workflow, m.event, m.record_ids) for m in scan.matches] == [
        ("t", "record_updated", [str(rec.id)])
    ]


def test_undoing_a_run_does_not_start_its_workflow_again(
    ctx, make_schema, make_collection
) -> None:
    """A run's undo puts back the fields the run set: that change starts other
    workflows watching those fields, but not the one whose run it undoes."""
    make_schema("note", fields=[("title", "string")])
    make_collection("n")
    proj = Project(
        config=load_config_at(ctx.config.project_root),
        config_store=FileConfigStore(ctx.config.project_root),
        actor="bot",
        permissions=Permissions.of(p.READ, p.WRITE_RECORDS),
    )
    wf = (
        "name: {}\nsetup: {{hub: {{image: img:1}}}}\ntriggers:\n  record_updated: {{schema: note, "
        "fields: [title]}}\nsteps:\n  - id: s\n    run: ls\n"
    )
    defs, _ = list_definitions({"t": wf.format("t"), "other": wf.format("other")})
    rec = ctx.record_svc.add("n", "note", {"title": "a"})
    run = "00000000-0000-0000-0000-000000000001"
    with ctx.history_svc.batch("workflow", "t", run):
        ctx.record_svc.update(str(rec.id), {"title": "b"})
    ctx.commit()
    start = feed_head(proj)
    for _ in ctx.history_svc.revert_run_chunks(
        [run], "Undo t run", dry_run=False, undoes={"job_id": run, "workflow": "t"}
    ):
        ctx.commit()
    assert ctx.record_svc.get(str(rec.id)).data["title"] == "a"
    scan = match_triggers(proj, defs, after=start)
    assert [m.workflow for m in scan.matches] == ["other"]
