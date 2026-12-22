"""GET /api/steps: the built-in step catalogue."""

from __future__ import annotations

from fastapi.testclient import TestClient

from civex.workflows.interface import builtin_names


def test_steps_lists_every_builtin_with_its_contract(client: TestClient) -> None:
    resp = client.get("/api/steps")
    assert resp.status_code == 200
    by_id = {s["id"]: s for s in resp.json()}
    assert set(by_id) == set(builtin_names())
    table = by_id["civex/table"]
    assert {o["name"] for o in table["gives"]} == {"table"}
    assert "properties" in table["config_schema"]
    for step in by_id.values():  # what a person picks and fills in is said
        assert step["description"], step["id"]
        for slot in (*step["gets"], *step["gives"]):
            assert slot["description"], (step["id"], slot["name"])
        for name, setting in step["config_schema"]["properties"].items():
            assert setting["title"], (step["id"], name)
