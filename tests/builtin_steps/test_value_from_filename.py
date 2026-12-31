"""`civex/value_from_filename`."""

from __future__ import annotations

import pytest

from builtin_steps._steps import SAVE, about, run_step
from civex.domain.exceptions import StepExecutionError

NAME = "NRKW_20210218_075000.wav"


def _value(ctx, pattern, **config):
    files = {NAME: b"x"}
    uses = "civex/value_from_filename"
    return run_step(
        about(ctx), uses, {"pattern": pattern, **config}, files=files
    ).value()


def test_the_bracketed_part_is_taken(ctx) -> None:
    assert _value(ctx, r"^([A-Z]+)_") == "NRKW"


def test_it_is_read_as_a_date_or_a_wall_clock_time(ctx) -> None:
    got = _value(ctx, r"_(\d{8})_", read_as="date", date_format="YYYYMMDD")
    assert got == "2021-02-18"
    got = _value(
        ctx, r"_(\d{8}_\d{6})", read_as="datetime", date_format="YYYYMMDD_HHmmSS"
    )
    assert got == "2021-02-18T07:50:00"  # no zone: the collection's, when saved


def test_a_name_that_does_not_match_stops_the_step(ctx) -> None:
    with pytest.raises(StepExecutionError):
        _value(ctx, r"^(\d+)$")


def test_a_time_is_read_in_the_collections_timezone_when_saved(
    ctx, make_collection, make_schema, make_record
) -> None:
    make_collection("study")
    ctx.collection_svc.update("study", timezone="America/Vancouver")
    make_schema("recording", fields=[("at", "datetime")])
    record = make_record("study", "recording", {})
    run_step(
        about(ctx, record), SAVE, {"value_field": "at"}, value="2021-02-18T07:50:00"
    )
    assert "15:50" in str(ctx.record_svc.get(str(record.id)).data["at"])


def test_a_run_about_several_records_is_refused(
    ctx, make_schema, make_collection
) -> None:
    """One value is read, from one file: saved, every record would get it."""
    make_schema("sample", fields=[("code", "string")])
    make_collection("survey")
    records = [ctx.record_svc.add("survey", "sample", {"code": c}) for c in "ab"]
    with pytest.raises(StepExecutionError, match="one record at a time"):
        run_step(
            about(ctx, records=records),
            "civex/value_from_filename",
            {"pattern": r"_(\d+)"},
            files={"a_1.csv": b"", "b_2.csv": b""},
        )
