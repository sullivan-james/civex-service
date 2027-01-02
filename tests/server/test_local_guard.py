"""What the local server answers: its own app, on this computer."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from civex.server import security

CROSS = {"Sec-Fetch-Site": "cross-site"}


def test_another_sites_page_reads_nothing_of_the_api(client: TestClient) -> None:
    assert client.get("/api/schemas", headers=CROSS).status_code == 403
    for own in ("same-origin", "same-site", "none"):
        r = client.get("/api/schemas", headers={"Sec-Fetch-Site": own})
        assert r.status_code == 200, own
    assert client.get("/health", headers=CROSS).status_code == 200


def _asgi(scope: dict) -> list[dict]:
    """What the guard answers; [] when it lets the request through."""
    import asyncio

    sent: list[dict] = []

    async def through(scope, receive, send):  # noqa: ANN001
        return None

    async def send(message):  # noqa: ANN001
        sent.append(message)

    asyncio.run(security.LocalGuardMiddleware(through)(scope, None, send))
    return sent


def _socket(origin: str | None, host: str = "localhost:8000") -> list[dict]:
    headers = [(b"host", host.encode())]
    if origin:
        headers.append((b"origin", origin.encode()))
    return _asgi({"type": "websocket", "path": "/api/terminal/ws", "headers": headers})


def test_a_socket_is_opened_only_by_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _socket("http://localhost:8000") == _socket("http://127.0.0.1:5173") == []
    refused = [{"type": "websocket.close", "code": 1008}]
    for origin in (None, "https://other.example", "null"):
        assert _socket(origin) == refused, origin
    assert _socket("http://localhost:8000", host="other.example") == refused
    monkeypatch.setenv("CIVEX_ALLOW_REMOTE", "1")
    assert _socket("https://lab.example", host="lab.example") == []
    assert _socket("https://other.example", host="lab.example") == refused


def test_the_terminal_refuses_another_sites_page(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            "/api/terminal/ws", headers={"Origin": "https://other.example"}
        ):
            pass


def test_the_terminal_opens_over_a_real_server_for_its_own_app_only(
    client: TestClient,
) -> None:
    """The whole way: the server speaks WebSocket, the feature check lets the route be
    reached, and another site's page still isn't answered."""
    import threading

    import uvicorn
    from websockets.exceptions import InvalidStatus
    from websockets.sync.client import connect

    server = uvicorn.Server(uvicorn.Config(client.app, port=0, log_level="warning"))
    running = threading.Thread(target=server.run, daemon=True)
    running.start()
    try:
        until = time.monotonic() + 20
        while not server.started and time.monotonic() < until:
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        url = f"ws://127.0.0.1:{port}/api/terminal/ws"
        for origin in (None, "https://other.example"):
            with pytest.raises(InvalidStatus) as refused:
                connect(url, origin=origin)
            assert refused.value.response.status_code == 403
        with connect(url, origin=f"http://127.0.0.1:{port}") as socket:
            assert socket.recv(timeout=30)
    finally:
        server.should_exit = True
        running.join(20)


def test_a_socket_whose_feature_is_not_offered_is_closed() -> None:
    from types import SimpleNamespace

    from fastapi import APIRouter, FastAPI, WebSocket

    from civex.domain.features import TERMINAL
    from civex.server.deps import requires

    router = APIRouter(dependencies=[requires(TERMINAL)])

    @router.websocket("/x")
    async def x(websocket: WebSocket) -> None:
        await websocket.accept()

    app = FastAPI()
    app.include_router(router)
    app.state.project_resolver = lambda _: SimpleNamespace(features=frozenset())
    with pytest.raises(WebSocketDisconnect) as closed:
        with TestClient(app).websocket_connect("/x"):
            pass
    assert closed.value.code == 1008


def test_a_serving_project_answers_other_machines_only_for_syncing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ask(address: str | None, path: str = "/api/schemas") -> list[dict]:
        return _asgi(
            {
                "type": "http",
                "method": "GET",
                "path": path,
                "headers": [(b"host", b"localhost")],
                "client": (address, 5000) if address else None,
            }
        )

    assert ask("192.0.2.7") == []  # not serving: it can't be reached from there
    monkeypatch.setattr(security, "_serving_sync", lambda: True)
    monkeypatch.setenv("CIVEX_ALLOW_REMOTE", "1")
    assert ask("192.0.2.7")[0]["status"] == 403
    assert ask("192.0.2.7", "/api/sync/v1/hello") == []
    for here in ("127.0.0.1", "::1", None):
        assert ask(here) == []


def test_openrouter_finishes_only_a_sign_in_begun_here(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import base64
    import hashlib

    import httpx2

    asked: list[dict] = []

    class Answer:
        is_success = True

        def json(self) -> dict:
            return {"key": "sk-or-new"}

    async def post(self, url, json):  # noqa: ANN001
        asked.append(json)
        return Answer()

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    back = "/api/ai/openrouter/callback?code=abc"
    assert client.get(back, headers=CROSS).status_code == 400
    assert asked == []

    url = client.get("/api/ai/openrouter/auth-url").json()["url"]
    query = parse_qs(urlparse(url).query)
    assert query["callback_url"] == ["http://testserver/api/ai/openrouter/callback"]
    assert query["code_challenge_method"] == ["S256"]
    assert client.get(back, headers=CROSS).status_code == 200
    digest = hashlib.sha256(asked[0]["code_verifier"].encode()).digest()
    assert query["code_challenge"] == [
        base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    ]
    assert client.get(back, headers=CROSS).status_code == 400  # once
    assert len(asked) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="there is no pty")
def test_a_shell_that_ignores_being_told_to_stop_is_ended() -> None:
    from civex.server.routers.terminal import _end

    script = "trap '' HUP TERM; sleep 60 & echo up; wait; sleep 60"
    p = subprocess.Popen(
        ["/bin/sh", "-c", script], stdout=subprocess.PIPE, start_new_session=True
    )
    assert p.stdout is not None and p.stdout.readline() == b"up\n"
    began = time.monotonic()
    _end(p.pid, patience=0.3)
    assert time.monotonic() - began < 5
    time.sleep(0.2)
    with pytest.raises(OSError):  # nothing is left in its group
        os.killpg(p.pid, 0)
    p.stdout.close()
    p.returncode = -9  # reaped by `_end`
