"""GET /api/steps: the built-in step catalogue."""

from __future__ import annotations

from fastapi.testclient import TestClient

from civex.workflows.builtins import BUILTINS


def test_steps_lists_every_builtin_with_its_contract(client: TestClient) -> None:
    resp = client.get("/api/steps")
    assert resp.status_code == 200
    by_id = {s["id"]: s for s in resp.json()}
    assert set(by_id) == set(BUILTINS)
    table = by_id["civex.table@1"]
    assert {o["name"] for o in table["outputs"]} == {"table"}
    assert "properties" in table["config_schema"]
