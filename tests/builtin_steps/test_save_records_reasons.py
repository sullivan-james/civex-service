"""A saving step says why it left files or rows out, and passes over files
that are not for it.

A real run (8 selections of a recording, each a .wav, a contour .csv and a
.ctr, sent to three file steps) warned "8 rows not saved:  …" twice: the
reasons sat in `unmatched`, the warning read only `skipped_rows`. And each
step was handed the other steps' files, so the .wav step "failed" on every
.csv and .ctr."""

from __future__ import annotations

import pytest

from civex.workflows import not_saved
from civex.workflows.executor import _with_nothing_saved, _with_skip_warning
from civex.workflows.workflow_context import WorkflowContext
from builtin_steps._steps import get_plugin

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")


NAMES = [f"20210218_075000_min2_sel_{n:02d}" for n in range(1, 9)]


@pytest.fixture()
def setup(ctx, make_collection, make_schema, make_record):
    dataset = make_collection("study")
    make_schema("recording", fields=[])
    parent = make_record("study", "recording", {})
    ctx.schema_svc.create("selection", parent="recording")
    ctx.schema_svc.add_field("selection", "selection_number", "integer")
    for name, accept in (
        ("selection_file", ".wav"),
        ("contour_file", ".csv,.xlsx"),
        ("ctr_file", ".ctr"),
    ):
        ctx.schema_svc.add_field(
            "selection", name, "file", restrictions={"accept": accept}
        )
    ctx.commit()
    return WorkflowContext(record=parent, dataset=dataset, _app_ctx=ctx)


def _files(ctx, names: list[str]) -> list[dict]:
    return [ctx.file_svc.store_bytes(n.encode(), n).to_dict() for n in names]


def _save(wf_ctx, files, field: str, pattern: str) -> dict:
    registration = get_plugin("civex.save_records@1")
    config = registration.config_model(
        schema="selection",
        match_on=["selection_number"],
        file_field=field,
        filename_pattern=pattern,
        if_exists="update",
    )
    out = registration.invoke({"files": files}, config, wf_ctx, 60.0).outputs
    return _with_skip_warning(out)


def _all(ctx) -> list[dict]:
    return _files(
        ctx,
        [f"{n}.wav" for n in NAMES]
        + [f"{n}_contour.csv" for n in NAMES]
        + [f"{n}.ctr" for n in NAMES],
    )


def test_files_of_another_type_are_passed_over_without_a_warning(ctx, setup) -> None:
    files = _all(ctx)

    wavs = _save(setup, files, "selection_file", r"sel_(\d+)\.wav$")
    contours = _save(setup, files, "contour_file", r"sel_(\d+)_contour\.csv$")
    ctrs = _save(setup, files, "ctr_file", r"sel_(\d+)\.ctr$")

    assert wavs["created"] == 8 and wavs["not_for_step"] == 16
    for out in (contours, ctrs):
        assert out["updated"] == 8 and out["skipped"] == 0
        assert out["not_for_step"] == 16
    for out in (wavs, contours, ctrs):
        assert not out.get("warnings")
        assert out["not_saved"] == []
    assert {r["action"] for r in ctrs["records_saved"]} == {"updated"}
    assert len(wavs["records_saved"]) == 8


def test_a_wav_sent_to_the_ctr_step_is_not_a_problem(ctx, setup) -> None:
    files = _files(ctx, [f"{NAMES[0]}.wav"])

    out = _save(setup, files, "ctr_file", r"sel_(\d+)")  # no extension in it

    assert out["not_for_step"] == 1 and out["skipped"] == 0
    assert not out.get("warnings")


def test_names_the_pattern_misses_are_grouped_with_an_example(ctx, setup) -> None:
    files = _files(ctx, [f"{n}.wav" for n in NAMES])
    pattern = r"^sel_(\d+)\.wav$"  # anchored at the start: nothing matches

    out = _save(setup, files, "selection_file", pattern)

    assert out["skipped"] == 8
    assert out["not_saved"] == [
        {
            "reason": f"no name matched `{pattern}`",
            "count": 8,
            "examples": [f"{n}.wav" for n in NAMES],
        }
    ]
    [warning] = out["warnings"]
    assert warning["message"] == (
        f"8 files not saved: no name matched `{pattern}`:"
        + "".join(f"\n  {n}.wav" for n in NAMES)
    )


def test_several_reasons_each_get_their_count() -> None:
    message = not_saved.summary(
        {
            "skipped": 5,
            "unmatched": [],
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


def _run(*outputs: dict) -> list[dict]:
    return [{"step_id": f"s{i}", "outputs": o} for i, o in enumerate(outputs)]


def _warnings(steps: list[dict]) -> list[str]:
    return [w["message"] for s in steps for w in s["outputs"].get("warnings") or []]


def test_a_run_that_saved_nothing_is_finished_with_problems() -> None:
    steps = _run(
        {"files": 8},
        {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0, "not_for_step": 8},
        {"created": 0, "updated": 0, "unchanged": 0, "skipped": 0, "not_for_step": 8},
    )
    _with_nothing_saved(steps)
    assert _warnings(steps) == [
        "Nothing was saved: none of the 8 files is of a type these steps take"
    ]


def test_a_run_that_saved_or_found_everything_saved_is_fine() -> None:
    unchanged = _run({"created": 0, "updated": 0, "unchanged": 8, "skipped": 0})
    nothing_to_save = _run({"files": 0})
    nothing_given = _run({"created": 0, "updated": 0, "unchanged": 0, "skipped": 0})
    for steps in (unchanged, nothing_to_save, nothing_given):
        _with_nothing_saved(steps)
        assert _warnings(steps) == []


OCEAN = r"""
name: Match selection files
record_schema: recording
steps:
  - id: files
    plugin: civex.files@1
    config: {source: run}
  - id: save-wavs
    plugin: civex.save_records@1
    inputs: {files: files.files}
    config:
      schema: selection
      if_exists: update
      match_on: [selection_number]
      filename_pattern: '(?i)(?:^|[-_ ])(?:sel|selection)[-_ ]?0*(\d+)[^/]*\.wav$'
      file_field: selection_file
  - id: save-contours
    plugin: civex.save_records@1
    inputs: {files: files.files}
    config:
      schema: selection
      if_exists: update
      match_on: [selection_number]
      filename_pattern: '(?i)(?:^|[-_ ])(?:sel|selection|contour)[-_ ]?0*(\d+)[^/]*\.(?:csv|xlsx)$'
      file_field: contour_file
  - id: save-ctr
    plugin: civex.save_records@1
    inputs: {files: files.files}
    config:
      schema: selection
      if_exists: update
      match_on: [selection_number]
      filename_pattern: '(?i)(?:^|[-_ ])(?:sel|selection|ctr)[-_ ]?0*(\d+)[^/]*\.ctr$'
      file_field: ctr_file
"""


def _ocean(ctx, setup, names: list[str]) -> dict[str, dict]:
    import yaml

    from civex.workflows import executor
    from civex.workflows.builtins import BUILTINS
    from civex.workflows.definition import WorkflowDef
    from civex.workflows.definition import run_inputs

    wf = WorkflowDef.model_validate(yaml.safe_load(OCEAN))
    (asked,) = run_inputs(wf)
    seed = {"__input__": {asked: _files(ctx, names)}}
    steps = executor.run(wf, setup, BUILTINS, initial_outputs=seed)
    return {s["step_id"]: s["outputs"] for s in steps}


def test_the_ocean_run_of_eight_wavs_saves_them_and_warns_of_nothing(
    ctx, setup
) -> None:
    out = _ocean(ctx, setup, [f"{n}.wav" for n in NAMES])

    assert out["save-wavs"]["created"] == 8
    for step in ("save-contours", "save-ctr"):
        assert out[step]["not_for_step"] == 8 and out[step]["skipped"] == 0
    assert not any(o.get("warnings") for o in out.values())


def test_the_ocean_run_of_files_no_step_takes_saved_nothing(ctx, setup) -> None:
    out = _ocean(ctx, setup, [f"{n}.txt" for n in NAMES])

    [warning] = [w for o in out.values() for w in o.get("warnings") or []]
    assert warning["message"] == (
        "Nothing was saved: none of the 8 files is of a type these steps take"
    )
