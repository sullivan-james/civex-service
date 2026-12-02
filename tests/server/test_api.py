from __future__ import annotations

from fastapi.testclient import TestClient


def test_api_schemas_empty(client: TestClient) -> None:
    response = client.get("/api/schemas")
    assert response.status_code == 200
    assert response.json() == []


def test_api_create_schema(client: TestClient) -> None:
    response = client.post(
        "/api/schemas", json={"name": "trial", "description": "A trial schema"}
    )
    assert response.status_code == 201
    assert response.json()["name"] == "trial"

    response = client.get("/api/schemas")
    assert any(s["name"] == "trial" for s in response.json())


def test_api_create_schema_duplicate_name_returns_409(client: TestClient) -> None:
    client.post("/api/schemas", json={"name": "trial"})
    response = client.post("/api/schemas", json={"name": "trial"})
    assert response.status_code == 409


def test_api_create_dataset(client: TestClient) -> None:
    response = client.post("/api/collections", json={"name": "study-2024"})
    assert response.status_code == 201
    assert response.json()["name"] == "study-2024"


def test_api_update_record_restriction_violation_returns_422(
    client: TestClient,
) -> None:
    """A restriction violation on PATCH must surface as a 422 ValidationError,
    not an unhandled 500 — the frontend maps this detail to a field-level
    message, which only works if the API returns it at all."""
    client.post("/api/schemas", json={"name": "trial"})
    client.post(
        "/api/schemas/trial/fields",
        json={"name": "age", "type": "integer", "restrictions": {"min": 0, "max": 120}},
    )
    client.post("/api/collections", json={"name": "study-2024"})
    create = client.post(
        "/api/collections/study-2024/records",
        json={"schema_name": "trial", "data": {"age": 30}},
    )
    assert create.status_code == 201
    record_id = create.json()["id"]

    response = client.patch(f"/api/records/{record_id}", json={"data": {"age": 200}})
    assert response.status_code == 422
    assert "age" in response.json()["detail"]


def test_api_update_record_replaces_data_rather_than_merging(
    client: TestClient,
) -> None:
    """PATCH replaces a record's data wholesale. The frontend's inline cell
    editing depends on this: it sends the full data dict with one field
    changed (or removed, to clear it), so a change here must be made there too."""
    client.post("/api/schemas", json={"name": "trial"})
    for name, type_ in (("age", "integer"), ("site", "string")):
        client.post("/api/schemas/trial/fields", json={"name": name, "type": type_})
    client.post("/api/collections", json={"name": "study-2024"})
    create = client.post(
        "/api/collections/study-2024/records",
        json={"schema_name": "trial", "data": {"age": 30, "site": "north"}},
    )
    record_id = create.json()["id"]

    # Full payload with one field changed keeps the rest.
    full = client.patch(
        f"/api/records/{record_id}", json={"data": {"age": 31, "site": "north"}}
    )
    assert full.status_code == 200
    assert full.json()["data"] == {"age": 31, "site": "north"}

    # Omitting a key clears it; a partial payload does not merge.
    partial = client.patch(f"/api/records/{record_id}", json={"data": {"age": 32}})
    assert partial.status_code == 200
    assert partial.json()["data"] == {"age": 32}


def test_api_update_record_with_merge_changes_only_the_fields_sent(
    client: TestClient,
) -> None:
    """`merge` keeps every field the body leaves out; null clears one."""
    client.post("/api/schemas", json={"name": "trial"})
    for name, type_ in (("age", "integer"), ("site", "string"), ("note", "string")):
        client.post("/api/schemas/trial/fields", json={"name": name, "type": type_})
    client.post("/api/collections", json={"name": "study-2024"})
    create = client.post(
        "/api/collections/study-2024/records",
        json={
            "schema_name": "trial",
            "data": {"age": 30, "site": "north", "note": "x"},
        },
    )
    record_id = create.json()["id"]

    res = client.patch(
        f"/api/records/{record_id}",
        json={"data": {"age": 31, "note": None}, "merge": True},
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["age"] == 31 and data["site"] == "north"
    assert data.get("note") is None


def _book(client: TestClient) -> str:
    client.post("/api/schemas", json={"name": "book"})
    for name in ("title", "status", "shelf"):
        client.post("/api/schemas/book/fields", json={"name": name, "type": "string"})
    client.post("/api/collections", json={"name": "library"})
    create = client.post(
        "/api/collections/library/records",
        json={"schema_name": "book", "data": {"title": "Dune", "status": "on shelf"}},
    )
    return create.json()["id"]


def test_two_editors_of_different_fields_both_keep_their_change(
    client: TestClient,
) -> None:
    """A and B open the book; B marks it on loan; A fixes the title: both stay."""
    record_id = _book(client)
    b = client.patch(
        f"/api/records/{record_id}",
        json={
            "data": {"status": "on loan"},
            "merge": True,
            "base": {"status": "on shelf"},
        },
    )
    assert b.status_code == 200, b.text
    a = client.patch(
        f"/api/records/{record_id}",
        json={
            "data": {"title": "Dune Messiah"},
            "merge": True,
            "base": {"title": "Dune"},
        },
    )
    assert a.status_code == 200, a.text
    data = a.json()["data"]
    assert data["title"] == "Dune Messiah" and data["status"] == "on loan"


def test_two_editors_of_the_same_field_get_a_conflict(client: TestClient) -> None:
    record_id = _book(client)
    client.patch(
        f"/api/records/{record_id}",
        json={
            "data": {"status": "on loan"},
            "merge": True,
            "base": {"status": "on shelf"},
        },
    )
    a = client.patch(
        f"/api/records/{record_id}",
        json={
            "data": {"status": "lost", "title": "Dune 2"},
            "merge": True,
            "base": {"status": "on shelf", "title": "Dune"},
        },
    )
    assert a.status_code == 409, a.text
    body = a.json()
    assert body["code"] == "conflict_moved"
    assert body["current"] == {"status": "on loan"}
    # Nothing was saved, not even the field that did not clash.
    data = client.get(f"/api/records/{record_id}").json()["data"]
    assert data["status"] == "on loan" and data["title"] == "Dune"


def test_a_base_compares_empty_and_absent_alike(client: TestClient) -> None:
    """A field the editor saw empty, still empty: the save goes through; one
    filled in since, by someone else, clashes."""
    record_id = _book(client)
    ok = client.patch(
        f"/api/records/{record_id}",
        json={"data": {"shelf": "A3"}, "merge": True, "base": {"shelf": None}},
    )
    assert ok.status_code == 200, ok.text
    clash = client.patch(
        f"/api/records/{record_id}",
        json={"data": {"shelf": "B1"}, "merge": True, "base": {"shelf": None}},
    )
    assert clash.status_code == 409
    assert clash.json()["current"] == {"shelf": "A3"}


def test_the_same_change_made_twice_is_no_conflict(client: TestClient) -> None:
    record_id = _book(client)
    for _ in range(2):
        res = client.patch(
            f"/api/records/{record_id}",
            json={
                "data": {"status": "on loan"},
                "merge": True,
                "base": {"status": "on shelf"},
            },
        )
        assert res.status_code == 200, res.text


def test_a_base_without_merge_is_refused(client: TestClient) -> None:
    record_id = _book(client)
    res = client.patch(
        f"/api/records/{record_id}",
        json={"data": {"title": "X"}, "base": {"title": "Dune"}},
    )
    assert res.status_code == 422
