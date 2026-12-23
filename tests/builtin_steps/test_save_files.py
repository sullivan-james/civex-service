"""`civex/save` given files: a record's files by its table, or found by name.

A real run had 64 files for selections 1 to 156 and the pattern `sel_([0-9]{2})`,
which reads two digits: 103 and 108 came out as 10, and each overwrote the file of
a selection it had nothing to do with. So files that share a key are left alone.
Another (8 selections, each a .wav, a contour .csv and a .ctr, sent to three Saves)
warned "8 rows not saved" twice, without a reason, about the other Saves' files.
"""

from __future__ import annotations

import pytest
import yaml

from builtin_steps._steps import SAVE, about, reasons, run_step
from civex.domain.exceptions import StepExecutionError
from civex.workflows import executor, not_saved
from civex.workflows.definition import WorkflowDef

NAMES = [f"20210218_075000_min2_sel_{n:02d}" for n in range(1, 9)]


@pytest.fixture()
def place(ctx, make_collection, make_schema, make_record):
    make_collection("study")
    make_schema("recording", fields=[])
    parent = make_record("study", "recording", {})
    make_schema(
        "selection",
        parent="recording",
        fields=[("number", "integer"), ("contour", "file"), ("wavs", "file_list")],
    )
    for name, accept in (("wav", ".wav"), ("csv", ".csv,.xlsx"), ("ctr", ".ctr")):
        ctx.schema_svc.add_field(
            "selection", name, "file", restrictions={"accept": accept}
        )
    return about(ctx, parent)


def _match(wf_ctx, names, pattern=r"sel_([0-9]+)", field="contour", **config):
    given = {n: n.encode() for n in names}
    settings = {
        "schema": "selection",
        "match_on": ["number"],
        "file_field": field,
        "filename_pattern": pattern,
        **config,
    }
    return run_step(wf_ctx, SAVE, settings, files=given).outputs


def _held(wf_ctx, field="contour") -> dict:
    def names(v):
        return [f["filename"] for f in v] if isinstance(v, list) else v["filename"]

    found = wf_ctx._app_ctx.record_svc.find("study", schema_name="selection", limit=500)
    return {r.data.get("number"): names(r.data[field]) for r in found}


def test_a_pattern_that_reads_too_little_attaches_nothing_wrong(place) -> None:
    clash = ["pc_sel_14_a.csv", "pc_sel_149_a.csv", "pc_sel_142_a.csv"]
    out = _match(place, [*clash, "pc_sel_20_a.csv", "nope.csv"], r"sel_([0-9]{2})")

    assert (out["created"], out["updated"], out["skipped"]) == (1, 0, 4)
    assert _held(place) == {20: "pc_sel_20_a.csv"}
    named = {g["reason"]: g["examples"] for g in out["not_saved"]}
    assert named == {
        "another file has the same key": sorted(clash),
        "no name matched `sel_([0-9]{2})`": ["nope.csv"],
    }

    out = _match(place, clash)  # the whole number
    assert out["created"] == 3 and out["not_saved"] == []


def test_leading_zeros_still_mean_the_same_key(place) -> None:
    out = _match(place, ["x_sel_01_a.csv", "x_sel_1_b.csv"])
    assert reasons(out) == {"another file has the same key": 2} and _held(place) == {}


def test_a_record_already_there_gets_the_file(place) -> None:
    _match(place, ["old_sel_7.csv"])
    assert _match(place, ["new_sel_7.csv"])["updated"] == 1
    assert _match(place, ["new_sel_7.csv"])["unchanged"] == 1
    assert _held(place) == {7: "new_sel_7.csv"}


def test_a_list_of_files_gains_a_file_once(place) -> None:
    for name in ("sel_01_a.wav", "sel_01_b.wav", "sel_01_b.wav"):
        _match(place, [name], field="wavs")
    assert _held(place, "wavs") == {1: ["sel_01_a.wav", "sel_01_b.wav"]}


def test_a_field_that_holds_no_files_is_refused(place) -> None:
    with pytest.raises(StepExecutionError, match="file field"):
        _match(place, ["sel_1.csv"], field="number")


def test_files_can_each_make_a_record(ctx, place) -> None:
    out = _match(place, ["a.csv", "b.csv"], None, match_on=[], if_exists="add_new")
    assert out["created"] == 2 and out["unit"] == "file"
    ctx.schema_svc.add_field("selection", "why", "string", required=True)
    out = _match(place, ["c.csv"], None, match_on=[], if_exists="add_new")
    assert (out["created"], out["skipped"]) == (0, 1)


def test_a_pattern_that_cant_name_a_key_is_refused(place) -> None:
    for pattern in (r"sel_\d+", "sel_(", None):
        with pytest.raises(StepExecutionError):
            _match(place, ["sel_1.csv"], pattern)


# -- a table that names its files -------------------------------------------------------


def test_a_tables_file_cells_are_paths_in_the_files(ctx, place) -> None:
    rows = [
        {"number": 1, "contour": "in/1.csv", "wavs": '["a.wav", "b.wav"]'},
        {"number": 2, "contour": "in/2.csv", "wavs": None},
        {"number": 3, "contour": "in/lost.csv", "wavs": None},
    ]
    files = {
        "in/1.csv": b"1",
        "in/2.csv": b"2",
        "a.wav": b"a",
        "b.wav": b"b",
        "unused.bin": b"nobody names this",
    }
    config = {"schema": "selection", "match_on": ["number"]}

    out = run_step(place, SAVE, config, rows=rows, files=files).outputs

    assert (out["created"], out["skipped"]) == (2, 1)
    assert "lost.csv" in out["not_saved"][0]["examples"][0]
    one = ctx.record_svc.find("study", schema_name="selection", filters=["number=1"])[0]
    assert one.data["contour"]["filename"] == "1.csv"
    assert [f["filename"] for f in one.data["wavs"]] == ["a.wav", "b.wav"]
    held = ctx.file_svc.retrieve(one.data["contour"]["sha256"])
    assert held == b"1"
    import hashlib

    assert not ctx.file_svc.exists(hashlib.sha256(files["unused.bin"]).hexdigest())

    again = run_step(place, SAVE, config, rows=rows, files=files).outputs
    assert (again["unchanged"], again["updated"]) == (2, 0)


def test_a_file_column_with_no_files_is_passed_over_and_said(place) -> None:
    out = run_step(
        place,
        SAVE,
        {"schema": "selection", "match_on": ["number"]},
        rows=[{"number": 1, "contour": "1.csv"}],
    ).outputs
    assert out["created"] == 1 and "'contour'" in out["warnings"][0]["message"]


# -- what a run says of files it left out --------------------------------------------------


def _ocean(ctx, place, names: list[str]) -> dict[str, dict]:
    """The three Saves of the real run, each taking its own files."""
    kinds = {"wav": r"\.wav$", "csv": r"\.(?:csv|xlsx)$", "ctr": r"\.ctr$"}
    steps = [
        {
            "id": f"save-{field}",
            "uses": SAVE,
            "gets": {"files": "drop"},
            "config": {
                "schema": "selection",
                "match_on": ["number"],
                "filename_pattern": r"(?i)(?:^|[-_ ])(?:sel|contour)[-_ ]?0*(\d+)[^/]*"
                + end,
                "file_field": field,
            },
        }
        for field, end in kinds.items()
    ]
    wf = WorkflowDef.model_validate(
        yaml.safe_load(
            yaml.safe_dump(
                {
                    "format": 2,
                    "name": "ocean",
                    "inputs": {"drop": {"type": "files"}},
                    "steps": steps,
                }
            )
        )
    )
    given = [ctx.file_svc.store_bytes(n.encode(), n).to_dict() for n in names]
    done = executor.run(wf, place, {"__input__": {"drop": given}})
    return {s["step_id"]: s["outputs"] for s in done}


def test_each_save_takes_its_own_files_without_a_warning(ctx, place) -> None:
    out = _ocean(ctx, place, [f"{n}.{e}" for n in NAMES for e in ("wav", "csv", "ctr")])

    assert out["save-wav"]["created"] == 8
    # The Saves are one: the next finds the records the first just made.
    assert out["save-csv"]["updated"] == out["save-ctr"]["updated"] == 8
    for o in out.values():
        assert (o["not_for_step"], o["skipped"]) == (16, 0) and not o.get("warnings")
    assert len(place.affected_records) == 8


def test_files_no_save_takes_are_a_run_that_saved_nothing(ctx, place) -> None:
    out = _ocean(ctx, place, [f"{n}.txt" for n in NAMES])
    [warning] = [w for o in out.values() for w in o.get("warnings") or []]
    assert warning["message"] == (
        "Nothing was saved: none of the 8 files is of a type these steps take"
    )


def test_names_the_pattern_misses_are_one_reason_with_the_names(place) -> None:
    pattern = r"^sel_(\d+)\.wav$"  # anchored at the start: nothing matches
    out = _match(place, [f"{n}.wav" for n in NAMES], pattern, "wav")
    [warning] = out["warnings"]
    assert warning["message"] == (
        f"8 files not saved: no name matched `{pattern}`:"
        + "".join(f"\n  {n}.wav" for n in NAMES)
    )


def test_several_reasons_each_get_their_count() -> None:
    message = not_saved.summary(
        {
            "skipped": 5,
            "unit": "file",
            "not_saved": [
                {"reason": "no name matched `x`", "count": 3, "examples": ["a.wav"]},
                {
                    "reason": "another file has the same key",
                    "count": 2,
                    "examples": ["b.wav", "c.wav"],
                },
            ],
        }
    )
    assert message == (
        "5 files not saved:\n"
        "no name matched `x` (3):\n  a.wav\n  … and 2 more\n"
        "another file has the same key (2):\n  b.wav\n  c.wav"
    )


def test_a_count_with_no_reason_still_says_something() -> None:
    assert (
        not_saved.summary({"skipped": 2}) == "2 rows not saved; the step gave no reason"
    )


def test_a_run_that_saved_or_found_everything_saved_is_fine() -> None:
    zero = {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0}
    for outputs in ({**zero, "unchanged": 8}, {"files": 0}, zero):
        steps = [{"step_id": "s", "outputs": dict(outputs)}]
        not_saved.with_nothing_saved(steps)
        assert "warnings" not in steps[0]["outputs"]
