"""What each step of a run took in and gave, as its page keeps it."""

from __future__ import annotations

import json

from civex.workflows.step_flow import FLOW_STEP_BYTES, step_flow


def test_a_step_over_its_budget_is_cut_and_says_so() -> None:
    huge = {f"p{n}": {"kind": "value", "value": "x" * 10_000} for n in range(400)}
    (s,) = step_flow([{"step_id": "s", "inputs": huge, "outputs": {}}])
    assert s["clipped"] in ("values", "names")
    assert len(json.dumps(s)) <= FLOW_STEP_BYTES


def test_a_step_within_it_is_kept_whole() -> None:
    port = {"kind": "table", "sha256": "0" * 64, "count": 50, "columns": ["a"]}
    out = {"ports": {"t": port}, "not_saved": [{"reason": "r", "examples": ["row 1"]}]}
    (s,) = step_flow([{"step_id": "s", "inputs": {"rows": port}, "outputs": out}])
    assert s["clipped"] is None and s["inputs"] == {"rows": port}
    assert s["outputs"] == out
