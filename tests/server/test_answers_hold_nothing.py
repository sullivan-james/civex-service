"""What a slow reader or an unknown sender can hold on to."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from civex.context import AppContext, build_local_context
from civex.config import load_config
from civex.server.routers import bundle, files, releases
from civex.services.file_service import FileService
from civex.services.library_service import LibraryService


def test_a_download_with_no_path_holds_no_connection(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    sha = client.post("/api/files", files={"file": ("a.bin", b"abc" * 1000)}).json()[
        "sha256"
    ]
    closed: list[bool] = []
    close, open_stream = AppContext.close, FileService.open_stream

    def closing(self):
        closed.append(True)
        close(self)

    def streaming(self, sha256):
        chunks = open_stream(self, sha256)

        def seen():
            seen_at.append(list(closed))
            yield from chunks

        return seen()

    seen_at: list[list[bool]] = []
    monkeypatch.setattr(AppContext, "close", closing)
    monkeypatch.setattr(FileService, "open_stream", streaming)
    monkeypatch.setattr(FileService, "local_path", lambda self, sha256: None)
    answer = client.get(f"/api/files/{sha}")
    assert answer.content == b"abc" * 1000
    assert seen_at == [[True]]  # given back before the first byte was read


def test_a_workflows_file_is_found_before_its_bytes_are_read():
    looked_up: list[str] = []

    class Store:
        def open(self, sha256: str) -> io.BytesIO:
            looked_up.append(sha256)
            return io.BytesIO(b"abc")

    library = LibraryService.__new__(LibraryService)
    library.files = FileService.__new__(FileService)
    library.files._store = Store()  # type: ignore[assignment]
    library.item = lambda kind, name: SimpleNamespace(  # type: ignore[method-assign]
        binary=True, sha256="0" * 64
    )
    _, chunks = library.open_file("steps/a/tool.jar")
    assert looked_up == [
        "0" * 64
    ]  # not at the first chunk: the session is closed by then
    assert b"".join(chunks) == b"abc"


def test_a_release_bundle_gives_the_connection_back_between_chunks(
    releases_client: TestClient,
):
    client = releases_client
    ref = client.post("/api/files", files={"file": ("a.bin", b"x" * 100)}).json()
    client.post(
        "/api/schemas",
        json={"name": "s", "fields": [{"name": "f", "dtype": "file"}]},
    )
    client.post("/api/collections", json={"name": "c"})
    client.post(
        "/api/collections/c/records", json={"schema_name": "s", "data": {"f": ref}}
    )
    made = client.post("/api/releases", json={"name": "v1", "title": "T"})
    assert made.status_code == 201, made.text
    ctx = build_local_context(load_config())
    try:
        answer = releases.download_release("v1", ctx)

        async def read() -> list[bool]:
            return [ctx.in_transaction() async for _ in answer.body_iterator]

        held = asyncio.run(read())
        assert len(held) > 1 and not any(held)
    finally:
        ctx.close()


@pytest.mark.parametrize(
    ("router", "path"), [(files.router, "/files"), (bundle.router, "/bundle/import")]
)
def test_an_upload_is_not_read_for_someone_who_is_refused(router, path, monkeypatch):
    read = []
    form = Request.form
    monkeypatch.setattr(
        Request, "form", lambda self, **kw: (read.append(path), form(self, **kw))[1]
    )

    def refuse():
        raise HTTPException(401)

    app = FastAPI()
    app.include_router(router, dependencies=[Depends(refuse)])
    answer = TestClient(app).post(path, files={"file": ("a", b"x")})
    assert answer.status_code == 401 and read == []


def test_an_upload_with_no_file_is_said_plainly(client: TestClient):
    answer = client.post("/api/files", data={"other": "x"})
    assert answer.status_code == 422 and "'file' part" in answer.text
