"""A run's log is short: repeated lines are written once, the engine's lines are
plain words, and what a step shows is not repeated in the run's own log."""

from __future__ import annotations

import logging

from civex.workflows.builtins._table_rows import skipped_summary
from civex.workflows.logs import (
    capture_output,
    collapse,
    concise,
    in_step_order,
    is_step_mark,
    step_lines,
)
from civex.workflows.trial import clamp_steps


def test_the_same_line_in_a_row_is_written_once_with_how_many() -> None:
    assert collapse(["a", "a", "a", "b", "a"]) == ["a ×3", "b", "a"]
    assert collapse(["", "", "x"]) == ["", "", "x"]
    assert concise("one\none\ntwo") == "one ×2\ntwo"
    assert concise(None) is None


def test_lines_that_differ_only_by_the_record_count_as_the_same() -> None:
    a = "6a467ddf-58bb-48e5-97fd-d6d92fa6303c: no contour file"
    b = "11eb9d41-2197-4dd3-b383-c01180937a47: no contour file"
    assert collapse([a, b, b]) == ["…: no contour file ×3"]
    assert collapse([a, "other"]) == [a, "other"]


def test_engine_lines_are_plain_words_without_level_or_module() -> None:
    log = logging.getLogger("civex.workflows.executor")
    with capture_output() as buf:
        log.info("  [table] ✓ 0.004s")
        log.debug("Execution order: ['table']")
        log.warning("Skipped 2 rows")
        log.error("  [run] ✗ the commands exited with 1 (clean.py line 3)")
        logging.getLogger("other.lib").warning("careful")
    assert buf.getvalue().splitlines() == [
        "  [table] ✓ 0.004s",
        "Warning: Skipped 2 rows",
        "  [run] ✗ the commands exited with 1 (clean.py line 3)",
        "WARNING other.lib: careful",
    ]


def test_skipped_rows_are_one_line_with_each_reason_once() -> None:
    rows = [
        f"Row {n}: Field 'annotation': 'no' must be one of: Y, M, N" for n in (1, 2, 3)
    ]
    rows.append("Row 9: Field 'view' is required")
    assert skipped_summary(rows) == (
        "Skipped 4 rows: Field 'annotation': 'no' must be one of: Y, M, N (rows 1-3); "
        "Field 'view' is required (row 9)"
    )
    many = [f"Row {n}: reason {n}" for n in range(1, 6)]
    assert skipped_summary(many).endswith("and 2 more reasons")


def test_a_hosts_whole_log_is_in_step_order_with_every_line() -> None:
    lines = [
        "[]   [apply] ✓ 0.690s",  # civex's own line, kept by the host
        "[compute] mean 4.2",
        "[] (setup) pip install",
        "[fetch] got 3 files",
        "[compute] done",
        "after compute",
    ]
    assert in_step_order(lines, ["fetch", "compute", "apply"]) == [
        "[fetch] got 3 files",
        "[compute] mean 4.2",
        "(setup) pip install",
        "[compute] done",
        "after compute",
        "[apply] ✓ 0.690s",
    ]
    assert step_lines(["[apply] ✓ 1s", "[applyx] no", "[apply] Saved"], "apply") == [
        "✓ 1s",
        "Saved",
    ]


def test_the_engines_own_step_lines_are_told_apart() -> None:
    assert is_step_mark("  [apply] ✓ 0.690s")
    assert is_step_mark("[s] ✗ StepExecutionError (step): boom")
    assert is_step_mark("[s] skipped: its condition was not met")
    assert is_step_mark("✓ done (1.2s total)")
    assert not is_step_mark("[s] mean 4.2")
    assert not is_step_mark("Selection 2 is louder")


def test_a_trial_step_keeps_runner_notes_apart_from_its_log() -> None:
    ok, bad = clamp_steps(
        [
            {"status": "success", "outputs": {"log": ["x", "x"], "notes": ["warm"]}},
            {"status": "failed", "outputs": {"log": [], "notes": ["warm"]}},
        ]
    )
    # Notes are shown under Setting up, not in the step's own log.
    assert ok["outputs"] == {"log": ["x ×2"], "notes": ["warm"]}
    assert bad["outputs"]["notes"] == ["warm"]
