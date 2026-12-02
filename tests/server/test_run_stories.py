"""`run_stories`: a host's step cards, merged from each record's step rows."""

from __future__ import annotations

from civex.server.models import run_stories


def _saving(created, skipped=0, reason="no match", ex="a.csv"):
    out = {"created": created, "updated": 0, "unchanged": 0, "skipped": skipped}
    if skipped:
        out["not_saved"] = [{"reason": reason, "count": skipped, "examples": [ex]}]
    return out


def test_saving_steps_add_up_and_problems_merge_by_reason() -> None:
    rows = [
        ("save", "completed", {"rows": [1, 2]}, _saving(2, 1, ex="x")),
        ("save", "completed", {"rows": [1]}, _saving(1, 2, ex="y")),
    ]
    st = run_stories(rows)["save"]
    assert st["saved"].created == 3 and st["saved"].not_saved == 3
    (p,) = st["problems"]
    assert p.count == 3 and p.examples[:2] == ["x", "y"]
    assert [(g.name, g.count) for g in st["got"]] == [("rows", 3)]
    assert st["gave"] == []


def test_save_to_record_says_what_it_saved() -> None:
    rows = [
        (
            "apply",
            "completed",
            {},
            {"records_set": 1, "records_created": 0, "records_deleted": 0},
        ),
        (
            "apply",
            "completed",
            {},
            {"records_set": 1, "records_created": 1, "records_deleted": 0},
        ),
    ]
    saved = run_stories(rows)["apply"]["saved"]
    assert (saved.created, saved.updated, saved.unit) == (1, 2, "record")


def test_gave_counts_records_and_items_and_skips_bookkeeping_and_empties() -> None:
    rows = [
        (
            "code",
            "completed",
            {},
            {"peaks": [1, 2, 3], "log": ["x"], "records_set": 0, "empty": []},
        ),
        ("code", "completed", {}, {"peaks": [4], "files": 2, "ok": True}),
        ("code", "skipped", {}, {"peaks": [9]}),
    ]
    (g,) = run_stories(rows)["code"]["gave"]
    assert (g.name, g.records, g.items) == ("peaks", 2, 4)


def test_counts_kept_in_place_of_the_flow_tell_the_same_story() -> None:
    from civex.workflows.step_counts import stored

    rows = [
        ("save", "completed", {"rows": [1, 2]}, _saving(2, 1, ex="x")),
        ("save", "completed", {"rows": None}, _saving(1, 2, ex="y")),
        ("apply", "completed", {}, {"records_set": 1, "records_created": 1}),
        (
            "code",
            "completed",
            {"t": {"encoding": "inline", "rows": 4}},
            {"peaks": [1, 2]},
        ),
        ("code", "skipped", {}, {"peaks": [9]}),
        ("code", "failed", {"t": [1]}, None),
    ]
    kept = []
    for step, status, inputs, outputs in rows:
        s = stored({"status": status, "inputs": inputs, "outputs": outputs})
        assert s["inputs"] is None and set(s["outputs"]) == {"civex:counts"}
        kept.append((step, status, s["inputs"], s["outputs"]))
    raw, digest = run_stories(rows), run_stories(kept)
    assert raw.keys() == digest.keys()
    for name in raw:
        a, b = raw[name], digest[name]
        assert a["got"] == b["got"] and a["saved"] == b["saved"]
        assert a["gave"] == b["gave"]
        assert [(p.reason, p.count) for p in a["problems"]] == [
            (p.reason, p.count) for p in b["problems"]
        ]
    # Examples are names from the data: not kept.
    assert (
        raw["save"]["problems"][0].examples
        and not digest["save"]["problems"][0].examples
    )
