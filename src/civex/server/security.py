"""
Local-only security guard for the civex HTTP server.

civex serve is designed to run on loopback for a single trusted OS user (like
`git instaweb` or a Jupyter server). It has no authentication by design. This
middleware closes the two attack classes that still apply to a localhost server
opened in a browser:

  1. DNS rebinding — a malicious web page rebinds its hostname to 127.0.0.1 and
     talks to the API. Defence: the Host header the browser connected to must be
     a loopback name.
  2. CSRF — a cross-origin page issues state-changing requests to the local API.
     Defence: mutating requests carrying a non-loopback Origin are rejected. The
     Origin header is set by the browser and cannot be forged by page scripts.

  3. A page of another site making the browser load an address here (an image,
     a link, a frame): reading needs no Origin, but it can make this server
     touch a path or finish a sign-in. Defence: browsers mark such a request
     `Sec-Fetch-Site: cross-site`, and the API refuses it.

A WebSocket is held to the same rules, and must say its Origin: browsers let any
page open one, and always send it.

The checks are skipped when CIVEX_ALLOW_REMOTE=1 — the operator has explicitly
opted into remote exposure via `civex serve --allow-remote` and is responsible
for network-level protection (reverse proxy, firewall, VPN). A WebSocket's Origin
is still checked then, against the Host it was opened on.
"""

from __future__ import annotations

import json
import os
from urllib.parse import urlparse

from civex.domain.hosts import is_loopback

# "testserver" is Starlette's TestClient default Host — harmless to allow (not
# routable) and it keeps the test suite working without per-test overrides.
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Where another site sends the browser back to, on purpose (a sign-in): each
# checks for itself that this app began it.
_RETURNS = {"/api/ai/openrouter/callback"}


def _hostname(value: str) -> str:
    """Extract the bare hostname from a Host header or an Origin URL."""
    value = value.strip()
    if not value:
        return ""
    if "://" in value:
        return (urlparse(value).hostname or "").lower()
    # Bare Host header: strip the port, handling IPv6 literals like [::1]:8000.
    if value.startswith("["):
        return value[1:].split("]", 1)[0].lower()
    if ":" in value:
        return value.rsplit(":", 1)[0].lower()
    return value.lower()


_SYNC_PREFIX = "/api/sync/v1/"
_CROSS_ORIGIN = "Cross-origin request blocked by civex local guard."


def _serving_sync() -> bool:
    """Whether this project is set to act as a sync authority."""
    from civex.config import find_project_root, read_sync_flag

    try:
        root = find_project_root()
        return bool(root and read_sync_flag(root / "_civex", "serve"))
    except Exception:
        return False


def _from_this_machine(scope) -> bool:
    """Whether the connection itself comes from this computer (the Host header
    is the caller's own word). True where the server can't tell: a socket file,
    or a test."""
    client = scope.get("client")
    host = (client[0] if client else "") or ""
    return host in ("", "testclient") or is_loopback(host)


class LocalGuardMiddleware:
    """Pure-ASGI middleware — inspects request headers only, never touches the
    response body, so it is transparent to SSE/streaming responses."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        # An authority's peer API is the one thing remote hosts may reach on a
        # server set to serve; every call there is checked against a device
        # token. Everything else on such a server stays local-only, even with
        # --allow-remote, so exposing the authority never exposes the app.
        serving = _serving_sync()
        if serving and scope.get("path", "").startswith(_SYNC_PREFIX):
            await self.app(scope, receive, send)
            return
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        socket = scope["type"] == "websocket"
        if os.environ.get("CIVEX_ALLOW_REMOTE") == "1" and not serving:
            if socket and _hostname(headers.get("origin", "")) != _hostname(
                headers.get("host", "")
            ):
                await self._deny(send, _CROSS_ORIGIN, socket)
                return
            await self.app(scope, receive, send)
            return

        if serving and not _from_this_machine(scope):
            await self._deny(
                send,
                "This civex server answers other machines only for syncing. "
                "Open the app on the computer it runs on.",
                socket,
            )
            return

        # 1. DNS-rebinding guard.
        host = _hostname(headers.get("host", ""))
        if host and host not in _LOOPBACK_HOSTS:
            await self._deny(
                send,
                f"Refused request with non-local Host header '{headers.get('host')}'. "
                "civex serve is local-only; run with --allow-remote to expose it.",
                socket,
            )
            return

        # 2. CSRF guard on state-changing requests, and on every WebSocket.
        origin = headers.get("origin")
        if socket:
            blocked = _hostname(origin or "") not in _LOOPBACK_HOSTS
        elif scope.get("method", "GET") in _MUTATING_METHODS:
            blocked = bool(origin) and _hostname(origin or "") not in _LOOPBACK_HOSTS
        else:
            blocked = False
        # 3. The API is not for other sites' pages, not even to read.
        path = scope.get("path", "")
        if (
            headers.get("sec-fetch-site") == "cross-site"
            and path.startswith("/api/")
            and path not in _RETURNS
        ):
            blocked = True
        if blocked:
            await self._deny(send, _CROSS_ORIGIN, socket)
            return

        await self.app(scope, receive, send)

    @staticmethod
    async def _deny(send, detail: str, socket: bool) -> None:
        if socket:  # refused before it is accepted: the browser sees a 403
            await send({"type": "websocket.close", "code": 1008})
            return
        body = json.dumps({"detail": detail}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})
