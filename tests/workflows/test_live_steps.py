"""A test's steps as they go (`civex.workflows.live`): each step's state from
the executor, the last lines a step run here printed while it runs, and the
page's feed for a local test (`GET /workflows/try-many/{watch}/steps`)."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from civex.workflows import executor, live
from civex.workflows.definition import WorkflowDef
from civex.workflows.step_runner import LocalStepRunner
from civex.workflows.workflow_context import WorkflowContext

from workflows.may import anything_in, one_line_runs

pytestmark = pytest.mark.skip(reason="format 2: rewritten in C4")



def test_states_end_once_and_the_answer_is_bounded() -> None:
    seen: list[list[dict[str, Any]]] = []
    steps = live.LiveSteps(seen.append)
    steps.plan(["a", "b"])
    steps.state("a", "running")
    steps.tail("a", [f"line {n}" + "x" * 900 for n in range(100)])
    steps.state("a", "done", 1.23456)
    steps.state("a", "running")  # said again after the fact: it ended
    snap = steps.snapshot()
    assert [s["state"] for s in snap] == ["done", "waiting"]
    assert snap[0]["seconds"] == 1.235
    said = live.answer(snap)
    assert len(said[0]["log"]) == live.MAX_LINES
    assert all(len(x) <= live.MAX_LINE for x in said[0]["log"])
    assert "started" not in said[0]
    # Told on each change of state, never for log lines.
    assert len(seen) == 3


def test_a_step_still_going_says_how_long_by_its_own_clock() -> None:
    [s] = live.answer(
        [{"id": "a", "state": "running", "started": 100.0, "log": ["hi"]}], now=103.5
    )
    assert s == {"id": "a", "state": "running", "seconds": 3.5, "log": ["hi"]}
    [odd] = live.answer([{"id": "b", "state": "exploded"}, "junk"])  # type: ignore[list-item]
    assert odd["state"] == "waiting"


@pytest.fixture
def world(ctx, make_schema, make_collection):
    make_schema("doc", fields=[("title", "string")])
    ds = make_collection("study")
    rec = ctx.record_svc.add("study", "doc", {"title": "t"})
    ctx.commit()

    def go(steps: list[dict[str, Any]], watched: live.LiveSteps, **wf: Any):
        (ctx.config.civex_dir / "steps" / "w").mkdir(parents=True, exist_ok=True)
        wf_def = WorkflowDef.model_validate(
            {
                "name": "w",
                "steps": one_line_runs(steps),
                "permissions": {"data": anything_in("study")},
                **wf,
            }
        )
        wf_ctx = WorkflowContext(
            record=rec,
            dataset=ds,
            _app_ctx=ctx,
            step_runner=LocalStepRunner(),
            workflow_name="w",
        )
        with live.watching(watched):
            return executor.run(wf_def, wf_ctx, {})

    return go


class _Tails(live.LiveSteps):
    """Keeps every tail it was told."""

    def __init__(self) -> None:
        super().__init__()
        self.told: list[list[str]] = []

    def tail(self, step_id: str, lines: list[str]) -> None:
        self.told.append(list(lines))
        super().tail(step_id, lines)


_SLOW = 'echo first\nsleep 1.2\necho "socket:${CIVEX_SOCKET:+yes}"\n'


@pytest.mark.parametrize("needs", [{}, {"needs": {"capabilities": ["read"]}}])
def test_a_step_says_what_it_printed_while_it_runs(world, needs) -> None:
    """Also with the records socket served, where the step runs in a thread of
    its own (`step_find.serve_find`)."""
    watched = _Tails()
    out = world(
        [{"id": "slow", "run": _SLOW}, {"id": "after", "run": "true"}],
        watched,
        **needs,
    )
    assert [s["status"] for s in out] == ["success"] * 2
    assert ["first"] in watched.told  # before it printed the rest
    served = "socket:yes" in out[0]["outputs"]["log"]
    assert served == bool(needs)
    assert [s["state"] for s in watched.snapshot()] == ["done"] * 2
    assert watched.snapshot()[0]["seconds"] >= 1.0


def test_a_failed_step_and_the_ones_after_it(world) -> None:
    watched = live.LiveSteps()
    with pytest.raises(Exception):
        world([{"id": "bad", "run": "exit 3"}, {"id": "next", "run": "true"}], watched)
    assert [(s["id"], s["state"]) for s in watched.snapshot()] == [
        ("bad", "failed"),
        ("next", "waiting"),
    ]


def test_without_a_watcher_nothing_is_told(world) -> None:
    out = world([{"id": "a", "run": "echo hi"}], None)  # type: ignore[arg-type]
    assert out[0]["status"] == "success"


def _records(client: TestClient) -> str:
    client.post("/api/schemas", json={"name": "doc", "description": None})
    client.post(
        "/api/schemas/doc/fields",
        json={"name": "title", "type": "string", "required": False},
    )
    client.post("/api/collections", json={"name": "study", "description": None})
    return client.post(
        "/api/collections/study/records",
        json={"schema_name": "doc", "data": {"title": "old"}},
    ).json()["id"]


_WF = """\
name: label
record_schema: doc
steps:
  - id: save
    plugin: civex.set_fields@1
    config:
      field: title
    inputs:
      value: __record__.title
"""


def test_the_page_follows_a_local_test_by_its_token(client: TestClient) -> None:
    rid = _records(client)
    token = "watch-one"  # a page names its test with any short word
    url = f"/api/workflows/try-many/{token}/steps"
    assert client.get(url).json() == {"record_id": None, "steps": []}
    # While a test runs under that token, its steps are there.
    seen: dict[str, Any] = {}
    original = live.WATCHES.close

    def peek(project: str, watch: str) -> None:
        found = live.WATCHES.get(project, watch)
        seen["steps"] = found.snapshot() if found else None
        original(project, watch)

    live.WATCHES.close = peek  # type: ignore[method-assign]
    try:
        resp = client.post(
            "/api/workflows/try-many",
            json={"content": _WF, "record_ids": [rid], "watch": token},
        )
    finally:
        live.WATCHES.close = original  # type: ignore[method-assign]
    assert resp.status_code == 200, resp.text
    assert [(s["id"], s["state"]) for s in seen["steps"]] == [("save", "done")]
    # Ended: nothing is held for it any more.
    assert client.get(url).json()["steps"] == []
    bad = client.post(
        "/api/workflows/try-many",
        json={"content": _WF, "record_ids": [rid], "watch": "no spaces!"},
    )
    assert bad.status_code == 422


def test_the_watches_are_bounded() -> None:
    held = live.Watches(limit=2)
    for n in range(3):
        held.open("p", f"t{n}")
    assert held.get("p", "t0") is None and held.get("p", "t2") is not None


def test_a_reader_in_another_thread_sees_a_consistent_list() -> None:
    steps = live.LiveSteps()
    steps.plan([f"s{n}" for n in range(20)])
    stop = threading.Event()

    def churn() -> None:
        while not stop.is_set():
            for n in range(20):
                steps.tail(f"s{n}", ["x"] * 5)

    t = threading.Thread(target=churn)
    t.start()
    try:
        end = time.monotonic() + 0.2
        while time.monotonic() < end:
            assert len(steps.snapshot()) == 20
    finally:
        stop.set()
        t.join()
