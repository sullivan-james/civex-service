"""A step's live lookups (`lookups: true`): find, get and file, answered from
the run's own context through the step's socket, read only."""

from __future__ import annotations

import hashlib
import json

import pytest

from civex.config import FileConfigStore, load_config_at
from civex.context import build_context
from civex.domain import permissions as p
from civex.domain.exceptions import StepExecutionError
from civex.domain.permissions import Permissions
from civex.project import Project
from civex.workflows import executor, step_cli, step_find
from civex.workflows.definition import WorkflowDef
from civex.workflows.workflow_context import WorkflowContext

BODY = bytes(range(256)) * 41 + b"\n\r\x00end"  # not a multiple of a piece


@pytest.fixture
def world(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string"), ("att", "file")])
    open_, closed = make_collection("open"), make_collection("closed")
    ref = ctx.file_svc.store_bytes(BODY, "list.bin").to_dict()
    recs = [
        ctx.record_svc.add("open", "doc", {"title": f"t{i}", "att": ref})
        for i in range(5)
    ]
    hidden = ctx.record_svc.add("closed", "doc", {"title": "hidden", "att": ref})
    ctx.commit()
    root = ctx.config.project_root
    reader = build_context(
        Project(
            config=load_config_at(root),
            config_store=FileConfigStore(root),
            actor="someone",
            permissions=Permissions.of(p.READ, read_collections=[open_.id]),
        )
    )

    def go(command: str, lookups: bool = True) -> list[str]:
        wf = WorkflowDef.model_validate(
            {
                "format": 2,
                "name": "w",
                "steps": [{"id": "s", "run": command, "lookups": lookups}],
            }
        )
        (row,) = executor.run(wf, WorkflowContext(None, None, reader))
        go.row = row  # type: ignore[attr-defined]
        return row["outputs"].get("log") or []

    yield go, recs, hidden
    reader.close()


def test_a_step_finds_pages_and_reads_records(world, monkeypatch) -> None:
    go, recs, _ = world
    monkeypatch.setattr(step_find, "MAX_PAGE", 2)
    found = [json.loads(x) for x in go("civex records find doc --fields title")]
    assert {f["id"] for f in found} == {str(r.id) for r in recs}  # not the hidden one
    assert set(found[0]["fields"]) == {"title"}
    (one,) = go('civex records find doc --where "title=t1"')
    assert json.loads(one)["id"] == str(recs[1].id)
    (got,) = go(f"civex records get {recs[2].id}")
    assert json.loads(got)["fields"]["title"] == "t2"


def test_every_lookup_is_noted_with_what_it_was_answered(world, monkeypatch) -> None:
    go, recs, _ = world
    assert go("true") == [] and not go.row["provenance"].get("lookups")
    find = 'civex records find doc --where "title=t1"'
    get = f"civex records get {recs[2].id}"
    go(f"{find}; {find}; {get}; civex file get {recs[0].id} att --to out/x")
    one, again, two, file = go.row["provenance"]["lookups"]
    assert [x["verb"] for x in (one, two, file)] == ["find", "get", "file"]
    assert one["rows"] == 1 and "title=t1" in one["query"]["where"]
    assert file["sha256"] == hashlib.sha256(BODY).hexdigest()
    # The same answer has the same hash, so a later run can say what changed.
    assert one["sha256"] == again["sha256"] != two["sha256"]
    wf_ctx = WorkflowContext(None, None, None)
    step_find.note_lookup(
        wf_ctx, "find", {"schema": "doc", "where": ["x" * 3000]}, 0, ""
    )
    assert wf_ctx.lookups[0]["query"] == {"schema": "doc", "where": "…"}  # none is cut
    step_find.note_lookup(wf_ctx, "find", {f"k{i}": i for i in range(999)}, 0, "")
    assert wf_ctx.lookups[1]["query"] == {"…": 999}  # how many things it said
    monkeypatch.setattr(step_find, "MAX_NOTED", 1)
    go(f"{find}; {find}")
    kept = go.row["provenance"]
    assert len(kept["lookups"]) == 1 and kept["more_lookups"] == 1


def test_a_step_reads_a_records_file(world, tmp_path) -> None:
    go, recs, _ = world
    to = tmp_path / "copy.bin"
    go(f"civex file get {recs[0].id} att --to {to}")
    assert to.read_bytes() == BODY


def test_what_the_account_cannot_read_is_not_there(world) -> None:
    go, _, hidden = world
    for ask in ("records get {}", "file get {} att"):
        with pytest.raises(StepExecutionError, match="no record|can't read"):
            go("civex " + ask.format(hidden.id))


def test_a_refused_question_does_not_end_the_step(world) -> None:
    go, _, _ = world
    said = go("civex records find doc --fields nope || echo refused")
    assert said[-1] == "refused"


@pytest.mark.parametrize("ask", ["records find doc", "records get {}", "file get {} a"])
def test_a_step_without_lookups_is_told_what_to_say(world, ask) -> None:
    go, recs, _ = world
    with pytest.raises(StepExecutionError, match="needs `lookups: true` on the step"):
        go("civex " + ask.format(recs[0].id), lookups=False)


def test_bad_ids_names_and_a_dead_socket_are_refused(
    world, monkeypatch, capsys
) -> None:
    """The command's own checks, called in this process."""
    _, recs, _ = world
    monkeypatch.setenv("CIVEX_SOCKET", "/nowhere/s")
    assert step_cli.main(["records", "find", "doc"]) == 1
    assert "can't reach" in capsys.readouterr().err
    assert step_cli.main(["file", "get", "../../etc", "att"]) == 1
    assert "isn't a record id" in capsys.readouterr().err
    assert step_cli.main(["file", "get", str(recs[0].id), "../x"]) == 1
    assert "isn't a field name" in capsys.readouterr().err
