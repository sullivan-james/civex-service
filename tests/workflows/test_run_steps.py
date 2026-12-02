"""Where each step of a run stands: every step from the start, in order."""

from __future__ import annotations

from datetime import UTC, datetime

from civex.workflows import run_steps as rs


def test_a_step_on_many_records_runs_until_it_has_been_on_all_of_them() -> None:
    assert rs.status_from_records({}, active=True, records=40) is None
    assert rs.status_from_records({"success": 12}, active=True, records=40) == "running"
    assert (
        rs.status_from_records({"success": 40}, active=True, records=40) == "completed"
    )
    assert (
        rs.status_from_records({"success": 39, "failed": 1}, active=False, records=40)
        == "failed"
    )
    assert rs.status_from_records({"skipped": 3}, active=False, records=3) == "skipped"


def test_a_step_never_reached_is_skipped_once_the_run_ends() -> None:
    assert rs.ended_status("pending", "failed") == "skipped"
    assert rs.ended_status("pending", "cancelled") == "skipped"
    assert rs.ended_status("pending", "completed") == "completed"
    assert rs.ended_status("failed", "failed") == "failed"


def test_the_listed_order_wins_and_counted_steps_take_their_place() -> None:
    assert rs.merge_order(["a", "b"], [("b", 1), ("a", 0)]) == ["a", "b"]
    assert rs.merge_order(["a", "c"], [("b", 1), ("apply", 9)]) == [
        "a",
        "b",
        "c",
        "apply",
    ]


DEFINED = [("a", "run", "Fetch"), ("b", "run", None), ("c", "set", None)]


def test_a_local_run_lists_every_step_with_the_current_one_running() -> None:
    since = datetime(2026, 1, 1, tzinfo=UTC)
    steps = rs.local_steps(
        DEFINED, [], run_status="running", current="b", current_since=since
    )
    assert [(s.id, s.status) for s in steps] == [
        ("a", "completed"),
        ("b", "running"),
        ("c", "pending"),
    ]
    assert steps[0].name == "Fetch" and steps[1].started_at == since

    queued = rs.local_steps(DEFINED, [], run_status="pending")
    assert [s.status for s in queued] == ["pending"] * 3


def test_an_ended_local_run_keeps_what_ran_and_skips_the_rest() -> None:
    ran = [
        {"step_id": "a", "plugin": "run", "status": "success"},
        {"step_id": "b", "plugin": "run", "status": "failed"},
    ]
    steps = rs.local_steps(DEFINED, ran, run_status="failed")
    assert [(s.id, s.status) for s in steps] == [
        ("a", "completed"),
        ("b", "failed"),
        ("c", "skipped"),
    ]
