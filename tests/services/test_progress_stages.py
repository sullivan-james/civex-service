"""One bar per action: an action declares its stages up front and the bar
(`overall`) fills once, from start to end, through all of them; it never goes
back, whatever a stage's own count does."""

from __future__ import annotations

import pytest

from civex.services import record_service
from civex.services.progress import ProgressRegistry


def _watched(registry: ProgressRegistry, pid: str = "p-00000001"):
    """A Progress and the list of `overall` values seen after each report."""
    progress = registry.start(pid)
    seen: list[float] = []
    for name in ("phase", "advance", "add_bytes", "finish"):
        method = getattr(progress, name)

        def spy(*a, _m=method, **k):
            _m(*a, **k)
            seen.append(registry.get(pid)["overall"])

        setattr(progress, name, spy)
    return progress, seen


def _rising(values: list[float]) -> bool:
    return all(b >= a for a, b in zip(values, values[1:]))


def test_stages_fill_one_bar_in_their_shares():
    reg = ProgressRegistry()
    p, seen = _watched(reg)
    p.plan(("Finding", 1), ("Counting", 1), ("Writing", 2))
    p.phase("Finding", 10)
    p.advance(5)
    assert reg.get("p-00000001")["overall"] == pytest.approx(0.125)
    p.phase("Counting")  # no total: the bar waits at the stage's start
    assert reg.get("p-00000001")["overall"] == pytest.approx(0.25)
    p.phase("Writing", 100)
    p.advance(50)
    got = reg.get("p-00000001")
    assert got["overall"] == pytest.approx(0.75)
    assert [s["state"] for s in got["stages"]] == ["done", "done", "current"]
    assert [(s["start"], s["end"]) for s in got["stages"]] == [
        (0, 0.25),
        (0.25, 0.5),
        (0.5, 1.0),
    ]
    p.finish()
    assert seen[-1] == 1.0
    assert _rising(seen)


def test_a_skipped_stage_counts_as_done_and_a_repeated_one_does_not_reset():
    reg = ProgressRegistry()
    p, seen = _watched(reg)
    p.plan(("A", 1), ("B", 1), ("C", 1), ("D", 1))
    p.phase("A", 4)
    p.advance(4)
    p.phase("C", 10)  # B was not needed
    assert reg.get("p-00000001")["overall"] == pytest.approx(0.5)
    p.advance(8)
    p.phase("C", 10)  # named again (a helper announcing the same stage)
    p.advance(1)
    assert reg.get("p-00000001")["overall"] == pytest.approx(0.7)
    p.phase("A", 2)  # an earlier stage named later moves nothing back
    p.advance(1)
    assert _rising(seen)
    assert reg.get("p-00000001")["overall"] == pytest.approx(0.7)


def test_a_growing_total_and_an_unplanned_step_never_move_it_back():
    reg = ProgressRegistry()
    p, seen = _watched(reg)
    p.plan(("Deleting", 1))
    p.phase("Deleting", 10)
    p.advance(8)
    p.advance(8, 20)  # more found meanwhile
    p.phase("Tidying up", 3)  # not a stage: names a step, moves no bar
    assert reg.get("p-00000001")["phase"] == "Tidying up"
    p.advance(1)
    assert reg.get("p-00000001")["overall"] == pytest.approx(0.8)
    assert _rising(seen)


def test_a_failure_or_a_stop_leaves_the_bar_where_it_got():
    reg = ProgressRegistry()
    p, _ = _watched(reg)
    p.plan(("Only", 1))
    p.phase("Only", 4)
    p.advance(1)
    p.finish("failed")
    assert reg.get("p-00000001")["overall"] == pytest.approx(0.25)


def test_without_a_plan_nothing_changes():
    reg = ProgressRegistry()
    p = reg.start("p-00000002")
    p.phase("Saving", 4)
    p.advance(2)
    got = reg.get("p-00000002")
    assert got["overall"] is None and got["stages"] == []
    assert (got["done"], got["total"]) == (2, 4)


def test_the_first_plan_wins():
    reg = ProgressRegistry()
    p = reg.start("p-00000003")
    p.plan(("Outer", 1), ("Inner", 1))
    p.plan(("Something else", 1))
    assert [s["label"] for s in reg.get("p-00000003")["stages"]] == ["Outer", "Inner"]


# -- the actions ---------------------------------------------------------------


@pytest.fixture()
def many(ctx, make_schema, make_collection):
    make_schema("site", fields=[("name", "string")])
    make_collection("a")
    ids = [
        str(ctx.record_svc.add("a", "site", {"name": f"s{i}"}).id) for i in range(12)
    ]
    ctx.commit()
    return ids


def _drive(ctx, chunks) -> None:
    with ctx.chunked_writes() as turn:
        for _ in chunks:
            turn()
    ctx.commit()


def test_a_bulk_delete_then_its_restore_each_fill_one_bar_batch_by_batch(
    ctx, many, monkeypatch
):
    # Far fewer records than a chunk: the bar still moves batch by batch.
    monkeypatch.setattr(record_service, "_WRITE_SLICE", 3)
    reg = ProgressRegistry()
    p, seen = _watched(reg, "del-0000001")
    _drive(ctx, ctx.record_svc.delete_many_chunks(many, progress=p))
    p.finish()
    assert _rising(seen) and seen[-1] == 1.0
    inside = {v for v in seen if 0.3 < v < 1.0}  # within the deleting stage
    assert len(inside) >= 3

    p, seen = _watched(reg, "res-0000001")
    _drive(ctx, ctx.record_svc.restore_records_chunks(many, progress=p))
    p.finish()
    assert _rising(seen) and seen[-1] == 1.0
    assert len({v for v in seen if 0.5 < v < 1.0}) >= 3
    labels = [s["label"] for s in reg.get("res-0000001")["stages"]]
    assert labels[0] == "Finding the records" and labels[-1] == "Restoring records"


def test_a_bulk_edit_and_a_move_fill_one_bar(ctx, many, make_collection, monkeypatch):
    monkeypatch.setattr(record_service, "_WRITE_SLICE", 3)
    monkeypatch.setattr(record_service, "BULK_EDIT_PAGE", 4)
    reg = ProgressRegistry()
    p, seen = _watched(reg, "edit-000001")
    _drive(ctx, ctx.record_svc.bulk_edit_chunks({"name": "x"}, ids=many, progress=p))
    p.finish()
    assert _rising(seen) and seen[-1] == 1.0
    assert len({v for v in seen if 0.1 < v < 1.0}) >= 2

    make_collection("b")
    p, seen = _watched(reg, "move-000001")
    _drive(ctx, ctx.record_svc.move_chunks("b", ids=many, progress=p))
    p.finish()
    assert _rising(seen) and seen[-1] == 1.0
    assert len({v for v in seen if 0.1 < v < 1.0}) >= 3
