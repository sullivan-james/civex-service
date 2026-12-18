"""Renaming a volume over HTTP (`PATCH /api/store/volumes/{key}` with `label`),
and file values that no longer carry the name of the volume they were stored
on, while old values that do are kept as they are."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.context import AppContext

BODY = b"time,value\n09:30,1\n"
SHA = hashlib.sha256(BODY).hexdigest()
DERIVED = ("location", "resolved_filename")


def _add(client: TestClient, tmp_path: Path, name: str) -> None:
    drive = tmp_path / "mnt" / name
    drive.mkdir(parents=True)
    r = client.post("/api/store/volumes", json={"name": name, "path": str(drive)})
    assert r.status_code == 201, r.text


def test_a_volume_is_renamed_and_keeps_its_key(
    client: TestClient, tmp_path: Path
) -> None:
    _add(client, tmp_path, "ext")

    r = client.patch("/api/store/volumes/ext", json={"label": "Lab archive"})

    assert r.status_code == 200, r.text
    assert r.json()["name"] == "ext" and r.json()["label"] == "Lab archive"
    listed = {v["name"]: v for v in client.get("/api/store/volumes").json()}
    assert listed["ext"]["label"] == "Lab archive"
    assert listed["default"]["label"] == "default"


def test_a_name_another_volume_has_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    _add(client, tmp_path, "ext")
    _add(client, tmp_path, "usb")
    client.patch("/api/store/volumes/ext", json={"label": "Archive"})

    taken = client.patch("/api/store/volumes/usb", json={"label": "ARCHIVE"})
    assert taken.status_code == 409
    blank = client.patch("/api/store/volumes/usb", json={"label": "  "})
    assert blank.status_code == 422
    missing = client.patch("/api/store/volumes/nope", json={"label": "X"})
    assert missing.status_code == 404
    # The address takes the key only: a label there changes nothing.
    by_label = client.patch("/api/store/volumes/Archive", json={"label": "Y"})
    assert by_label.status_code == 404
    listed = {v["name"]: v for v in client.get("/api/store/volumes").json()}
    assert listed["ext"]["label"] == "Archive"


@pytest.fixture()
def samples(ctx: AppContext, make_schema, make_collection):
    make_collection("survey")
    make_schema("sample", fields=[("reading", "file"), ("note", "string")])
    ctx.commit()


def _value(client: TestClient, record_id: str) -> dict:
    data = client.get(f"/api/records/{record_id}").json()["data"]
    return {k: v for k, v in data["reading"].items() if k not in DERIVED}


def test_a_file_saved_with_a_record_does_not_name_its_volume(
    client: TestClient, samples
) -> None:
    r = client.post(
        "/api/collections/survey/records",
        json={"schema_name": "sample", "data": {}},
    )
    record_id = r.json()["id"]
    r = client.put(
        f"/api/records/{record_id}/files/reading?name=r.csv&size={len(BODY)}",
        content=BODY,
        headers={"content-length": str(len(BODY))},
    )
    assert r.status_code == 200, r.text

    assert _value(client, record_id) == {
        "sha256": SHA,
        "filename": "r.csv",
        "size": len(BODY),
    }
    # The file is still found where it is: the inventory says, not the value.
    location = client.get(f"/api/records/{record_id}").json()["data"]["reading"][
        "location"
    ]
    assert location["volume"] == "default" and location["available"] is True


def test_an_old_value_naming_a_volume_is_kept_and_still_found(
    client: TestClient, samples
) -> None:
    up = client.put(
        "/api/files/stream?filename=r.csv",
        content=BODY,
        headers={"content-length": str(len(BODY))},
    )
    assert up.status_code == 201, up.text
    # As an older version saved it: with a volume, here one this computer has
    # never heard of (it was added on another).
    old = {"sha256": SHA, "filename": "r.csv", "size": len(BODY), "volume": "their-usb"}
    r = client.post(
        "/api/collections/survey/records",
        json={"schema_name": "sample", "data": {"reading": old}},
    )
    assert r.status_code == 201, r.text
    record_id = r.json()["id"]
    assert _value(client, record_id) == old

    # Editing another field leaves the file value (and so the record's hash
    # over it) exactly as it was.
    r = client.patch(
        f"/api/records/{record_id}", json={"data": {"note": "hi"}, "merge": True}
    )
    assert r.status_code == 200, r.text
    assert _value(client, record_id) == old
    location = client.get(f"/api/records/{record_id}").json()["data"]["reading"][
        "location"
    ]
    assert location["volume"] == "default" and location["available"] is True


def test_a_value_without_a_volume_is_found_on_whichever_drive_has_it(
    client: TestClient, tmp_path: Path, samples
) -> None:
    _add(client, tmp_path, "ext")
    assert client.put("/api/store/queue", json={"queue": ["ext"]}).status_code == 200
    up = client.put(
        "/api/files/stream?filename=r.csv",
        content=BODY,
        headers={"content-length": str(len(BODY))},
    )
    assert up.status_code == 201 and up.json()["volume"] == "ext"
    client.patch("/api/store/volumes/ext", json={"label": "Lab archive"})

    value = {"sha256": SHA, "filename": "r.csv", "size": len(BODY)}
    r = client.post(
        "/api/collections/survey/records",
        json={"schema_name": "sample", "data": {"reading": value}},
    )
    assert r.status_code == 201, r.text

    reading = client.get(f"/api/records/{r.json()['id']}").json()["data"]["reading"]
    assert reading["location"]["volume"] == "ext"
    assert reading["location"]["available"] is True


def test_requests_name_a_volume_by_key_or_label(
    client: TestClient, tmp_path: Path, samples
) -> None:
    _add(client, tmp_path, "ext")
    client.patch("/api/store/volumes/ext", json={"label": "Lab archive"})

    queued = client.put("/api/store/queue", json={"queue": ["LAB ARCHIVE"]})
    assert queued.status_code == 200, queued.text
    gc = client.post("/api/store/gc", json={"volume": "lab archive"})
    assert gc.status_code == 200, gc.text
    assert client.post("/api/store/gc", json={"volume": "nope"}).status_code == 404
