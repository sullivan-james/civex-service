"""`GET /api/files/room`: how much room a host will still give files, so the web
app refuses a file that will not fit before it is sent."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex.config import FileConfigStore, load_config_at
from civex.project import Project, scaffold_project
from civex.server.app import create_app


@pytest.fixture()
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "p"
    scaffold_project(root)

    def client(room) -> TestClient:
        app = create_app()
        app.state.project_resolver = lambda request: Project(
            config=load_config_at(root),
            config_store=FileConfigStore(root),
            actor="someone",
            upload_room=room,
        )
        return TestClient(app, raise_server_exceptions=False)

    return client


def test_no_limit_answers_null(serve) -> None:
    got = serve(None).get("/api/files/room")
    assert got.status_code == 200 and got.json()["room_bytes"] is None


def test_the_host_says_how_many_bytes_are_left(serve) -> None:
    def room(limit):  # noqa: ANN001, ANN202
        return serve(limit).get("/api/files/room").json()["room_bytes"]

    assert room(lambda: 5_000) == 5000
    assert room(lambda: -3) == 0
    assert room(lambda: None) is None


def test_drive_room_connected_and_offline(serve) -> None:
    """The room on the drives here, summed over every drive a new file may
    use: connected ones measured, offline ones by what their allocation
    leaves, or named as unknown."""
    got = serve(None).get("/api/files/room").json()
    assert got["connected_bytes"] > 0
    assert got["offline_bytes"] == 0
    assert got["offline"] == [] and got["offline_unknown"] == []
