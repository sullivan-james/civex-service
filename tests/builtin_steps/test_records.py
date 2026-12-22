"""`civex/records`: the project's records as a table, and their files."""

from __future__ import annotations

import hashlib

import pytest

from builtin_steps._steps import RECORDS, about, run_step
from civex.domain.exceptions import StepExecutionError


@pytest.fixture()
def study(ctx, make_collection, make_schema, make_record):
    make_collection("study")
    make_collection("other")
    make_schema("recording", fields=[("site", "string")])
    make_schema(
        "selection",
        parent="recording",
        fields=[
            ("number", "integer"),
            ("where", "geo"),
            ("clip", "file"),
            ("clips", "file_list"),
        ],
    )
    recs = [make_record("study", "recording", {"site": s}) for s in ("north", "south")]
    for r in recs:
        for n in (1, 2):
            ref = ctx.file_svc.store_bytes(f"{r.id}{n}".encode(), "clip.wav").to_dict()
            ctx.record_svc.add(
                "study",
                "selection",
                {"number": n, "clip": ref, "clips": [ref]},
                parent_record_id=str(r.id),
            )
    return recs


def test_a_kind_of_record_is_a_typed_table(ctx, study) -> None:
    ran = run_step(about(ctx), RECORDS, {"schema": "selection"})
    types, rows = ran.table("records")
    assert list(types)[:3] == ["id", "parent_record_id", "number"]
    assert types["number"] == "integer" and types["clip"] == "file"
    assert len(rows) == 4 and {r["number"] for r in rows} == {1, 2}
    assert {r["parent_record_id"] for r in rows} == {str(r.id) for r in study}


def test_it_reads_the_records_as_they_are_now(ctx, study) -> None:
    ctx.record_svc.add("other", "recording", {"site": "new"})
    _, rows = run_step(about(ctx), RECORDS, {"schema": "recording"}).table("records")
    assert {r["site"] for r in rows} == {"north", "south", "new"}


def test_a_collection_and_a_filter_narrow_it(ctx, study) -> None:
    ctx.record_svc.add("other", "recording", {"site": "north"})
    where = {"field": "site", "op": "eq", "value": "north"}
    config = {"schema": "recording", "collection": "study", "where": where}
    _, rows = run_step(about(ctx), RECORDS, config).table("records")
    assert [r["id"] for r in rows] == [str(study[0].id)]


def test_only_what_is_inside_the_runs_records(ctx, study) -> None:
    config = {"schema": "selection", "inside_run": True}
    _, rows = run_step(about(ctx, study[0]), RECORDS, config).table("records")
    assert {r["parent_record_id"] for r in rows} == {str(study[0].id)}
    _, rows = run_step(about(ctx, records=study), RECORDS, config).table("records")
    assert len(rows) == 4
    with pytest.raises(StepExecutionError, match="about no record"):
        run_step(about(ctx), RECORDS, config)


def test_with_no_kind_it_is_the_runs_own_records(ctx, study) -> None:
    _, rows = run_step(about(ctx, study[1]), RECORDS).table("records")
    assert [r["site"] for r in rows] == ["south"]
    with pytest.raises(StepExecutionError, match="Choose the kind"):
        run_step(about(ctx, study[1]), RECORDS, {"collection": "study"})


def test_only_the_fields_asked_for(ctx, study) -> None:
    config = {"schema": "selection", "fields": ["number"]}
    ran = run_step(about(ctx), RECORDS, config)
    assert list(ran.table("records")[0]) == ["id", "parent_record_id", "number"]
    assert ran.files() == {}


def test_files_of_one_name_keep_apart_and_the_rows_say_which(ctx, study) -> None:
    ran = run_step(about(ctx), RECORDS, {"schema": "selection"})
    files, (_, rows) = ran.files(), ran.table("records")
    assert len(files) == 4 and all(p.endswith("clip.wav") for p in files)
    selections = {
        str(r.id): r for r in ctx.record_svc.find("study", schema_name="selection")
    }
    for row in rows:
        want = selections[row["id"]].data["clip"]["sha256"]
        assert hashlib.sha256(files[row["clip"]]).hexdigest() == want


def test_what_was_read_is_noted_on_the_step(ctx, study) -> None:
    ran = run_step(about(ctx), RECORDS, {"schema": "recording"})
    (read,) = ran.row["provenance"]["lookups"]
    assert (read["verb"], read["rows"]) == ("records", 2)
    assert read["query"] == '{"schema": "recording"}' and len(read["sha256"]) == 64
