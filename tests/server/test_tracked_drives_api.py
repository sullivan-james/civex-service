"""`/api/tracked-drives`: a folder tracked through the importer's API shows
as one drive, is looked over and stops being tracked through these routes,
and none of them exists where the host doesn't read local disks."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.domain.features import LOCAL_FEATURES, SERVER_PATH_IMPORT
from civex.server.app import api_routers

from services.tracked_helpers import (  # type: ignore[import-not-found]
    FILES,
    make_drive,
    read_only_guard,
    use_drives,
)
from .test_file_imports_api import _wait

SPEC = {
    "name": "Survey",
    "collection": "photos",
    "kind": "photo",
    "kind_label": "Photo",
    "file_field": "image",
    "create_file_field": True,
    "extensions": [".tif"],
    "keep": "track",
}


@pytest.fixture()
def usb(tmp_path_factory, monkeypatch) -> Path:
    root = make_drive(tmp_path_factory.mktemp("drives") / "usb")
    use_drives(monkeypatch, root)
    return root


def test_a_tracked_folder_through_the_api(client: TestClient, usb: Path):
    assert client.post("/api/collections", json={"name": "photos"}).status_code in (
        200,
        201,
    )
    folder = str(usb / "survey")
    with read_only_guard(usb):
        run = client.post(
            "/api/file-imports/runs", json={"spec": SPEC, "folder": folder}
        )
        assert run.status_code == 202, run.text
        assert _wait(client, run.json())["status"] == "done"

        drives = client.get("/api/tracked-drives").json()
        assert len(drives) == 1
        drive = drives[0]
        assert drive["state"] == "readonly"
        assert [f["path"] for f in drive["folders"]] == ["survey"]
        assert drive["files"] == 3 and drive["bytes"] == 6000
        key = drive["key"]

        files = client.get(f"/api/tracked-drives/{key}/files").json()
        assert [f["state"] for f in files] == ["ok"] * 3

    (usb / "survey/site_A/2024-03-14/cam2_0412.tif").unlink()  # the person
    with read_only_guard(usb):
        check = client.post(f"/api/tracked-drives/{key}/check")
        assert check.status_code == 202
        assert _wait(client, check.json())["result"]["missing"] == 1
        missing = client.get(
            f"/api/tracked-drives/{key}/files", params={"state": "missing"}
        ).json()
        assert [f["path"] for f in missing] == [
            "survey/site_A/2024-03-14/cam2_0412.tif"
        ]

        plan = client.post(
            f"/api/tracked-drives/{key}/untrack/preview", json={"folder": "survey"}
        ).json()
        assert plan["files"] == 3 and plan["done"] is False
        done = client.post(
            f"/api/tracked-drives/{key}/untrack", json={"folder": "survey"}
        )
        assert done.status_code == 202
        assert _wait(client, done.json())["status"] == "done"
    assert client.get("/api/tracked-drives").json() == []
    # The files are where they were (but the one removed above).
    assert (usb / "survey/site_A/2024-03-15/cam1_0001.tif").read_bytes() == FILES[
        "survey/site_A/2024-03-15/cam1_0001.tif"
    ]


def test_an_unknown_drive_is_not_found(client: TestClient):
    assert client.get("/api/tracked-drives/nope").status_code == 404


def test_only_where_local_disks_are_read():
    hosted = LOCAL_FEATURES - {SERVER_PATH_IMPORT}
    assert "/tracked-drives" not in {r.prefix for r, _ in api_routers(hosted)}
    assert "/tracked-drives" in {r.prefix for r, _ in api_routers(LOCAL_FEATURES)}
