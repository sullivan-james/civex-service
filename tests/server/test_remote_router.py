"""HTTP contract of /api/remote/*: following an authority from the app."""

from __future__ import annotations

import types

from fastapi.testclient import TestClient


def test_a_project_that_follows_nothing_says_so(client: TestClient) -> None:
    body = client.get("/api/remote").json()
    assert body["configured"] is False
    assert body["pending"] == 0 and body["open_conflicts"] == 0


def test_pausing_and_the_interval_are_kept(client: TestClient) -> None:
    resp = client.patch("/api/remote", json={"paused": True, "interval_seconds": 120})
    assert resp.status_code == 200, resp.text
    again = client.get("/api/remote").json()
    assert again["paused"] is True and again["interval_seconds"] == 120


def test_an_interval_under_five_seconds_is_refused(client: TestClient) -> None:
    assert client.patch("/api/remote", json={"interval_seconds": 1}).status_code == 422


def test_syncing_now_needs_an_authority(client: TestClient) -> None:
    assert client.post("/api/remote/sync").status_code == 400


def test_connecting_to_nothing_is_a_bad_gateway(client: TestClient) -> None:
    resp = client.post(
        "/api/remote/connect",
        json={"url": "http://127.0.0.1:9", "invite": "civex_inv_x"},
    )
    assert resp.status_code == 502


def test_no_conflicts_on_a_fresh_project(client: TestClient) -> None:
    assert client.get("/api/remote/conflicts").json() == []
    bad = client.post("/api/remote/conflicts/nope/resolve", json={"take": "mine"})
    assert bad.status_code == 422


def test_never_is_an_interval_of_zero(client: TestClient) -> None:
    assert client.patch("/api/remote", json={"interval_seconds": 0}).status_code == 200
    assert client.get("/api/remote").json()["interval_seconds"] == 0


def test_the_name_changes_are_recorded_under_can_be_chosen(client: TestClient) -> None:
    first = client.get("/api/settings/identity").json()
    assert first["chosen"] is None
    saved = client.patch("/api/settings/identity", json={"name": "Dana"}).json()
    assert saved["name"] == "Dana" and saved["chosen"] == "Dana"
    assert client.get("/api/settings/identity").json()["chosen"] == "Dana"
    back = client.patch("/api/settings/identity", json={"name": None}).json()
    assert back["chosen"] is None and back["name"] == back["default"]


def test_a_conflict_that_moved_on_answers_409_with_what_is_there_now(
    client: TestClient,
) -> None:
    """Putting a value back refuses, and says what is on the record now, when it
    changed since the conflict was recorded."""
    from civex.domain.exceptions import ConflictMovedError
    from civex.server.errors import _status_for

    assert _status_for(ConflictMovedError("moved", "newer")) == 409


def test_settling_many_with_nothing_open_settles_nothing(client: TestClient) -> None:
    body = client.post("/api/remote/conflicts/resolve-many", json={"take": "theirs"})
    assert body.status_code == 200, body.text
    assert body.json() == {"done": 0, "settled_ids": [], "not_offered": 0, "failed": []}
    assert (
        client.post(
            "/api/remote/conflicts/resolve-many", json={"take": "theirs", "ids": ["no"]}
        ).status_code
        == 422
    )
    # A typed value is one per conflict, so it is not a bulk way.
    assert (
        client.post(
            "/api/remote/conflicts/resolve-many", json={"take": "value"}
        ).status_code
        == 422
    )


def test_reopening_nothing_reopens_nothing(client: TestClient) -> None:
    resp = client.post("/api/remote/conflicts/reopen", json={"ids": []})
    assert resp.json() == {"reopened": 0}


def test_connecting_without_an_invite_asks_the_server_to_be_let_in(
    client: TestClient,
) -> None:
    """Never joined and no invite: the app asks the server for a code to be
    approved, so a server that can't be reached is a bad gateway, not a
    request for an invite."""
    resp = client.post("/api/remote/connect", json={"url": "http://127.0.0.1:9"})
    assert resp.status_code == 502
    assert "Could not reach" in resp.json()["detail"]


def test_history_storage_says_what_is_left_and_reclaims(client: TestClient) -> None:
    body = client.get("/api/audit/storage").json()
    assert body["whole_entries"] == 0 and body["converting"] is False
    assert body["size_bytes"] > 0
    again = client.post("/api/audit/storage/reclaim")
    assert again.status_code == 200, again.text
    assert again.json()["free_bytes"] == 0


def test_the_app_serves_and_invites_as_the_cli_does(
    client: TestClient, sign_in_over_http
) -> None:
    on = client.patch("/api/remote/authority", json={"serving": True}).json()
    assert on["serving"] is True and on["devices"] == [] and on["fingerprint"] is None
    invited = client.post("/api/remote/authority/invites", json={"name": "laptop"})
    assert invited.status_code == 200, invited.text
    body = invited.json()
    assert body["invite"].startswith("civex_inv_") and body["fingerprint"]
    assert [i["name"] for i in body["invites"]] == ["laptop"]
    again = client.post("/api/remote/authority/invites", json={"name": "laptop"})
    assert again.status_code == 422

    sign_in_over_http(client, body["invite"])
    joined = client.get("/api/remote/authority").json()
    assert joined["invites"] == [] and joined["devices"][0]["name"] == "laptop"
    assert joined["devices"][0]["fingerprint"]
    import uuid

    # The id it signs in as, for a host to match by (a name may be reused).
    assert uuid.UUID(joined["devices"][0]["device_id"])
    revoked = client.post("/api/remote/authority/devices/laptop/revoke").json()
    assert revoked["devices"][0]["revoked"] is True
    assert client.post("/api/remote/authority/devices/laptop/revoke").status_code == 404

    client.post("/api/remote/authority/invites", json={"name": "phone"})
    cancelled = client.post("/api/remote/authority/invites/phone/cancel").json()
    assert cancelled["invites"] == []
    assert client.post("/api/remote/authority/invites/phone/cancel").status_code == 404


def test_files_on_this_computer_per_collection(client, make_collection):
    make_collection("study")
    rows = client.get("/api/remote/files").json()
    assert [(r["name"], r["mode"], r["chosen"]) for r in rows] == [
        ("study", "keep", False)
    ]
    rows = client.patch("/api/remote/files/study", json={"mode": "opened"}).json()
    assert (rows[0]["mode"], rows[0]["chosen"]) == ("opened", True)
    rows = client.patch("/api/remote/files/study", json={"mode": None}).json()
    assert (rows[0]["mode"], rows[0]["chosen"]) == ("keep", False)
    assert (
        client.patch("/api/remote/files/nope", json={"mode": "keep"}).status_code == 404
    )
    # A project that follows no server has nowhere to fetch files back from.
    assert client.post("/api/remote/files/study/free-up").status_code == 422


def test_connecting_without_an_invite_asks_to_join_and_waits(client, monkeypatch):
    """No invite and never joined: the app asks the authority for a code, says
    so at once, and the connect waits in the background for the approval."""
    from civex.domain.sync import LoginStarted
    from civex.server.routers import remote
    from civex.services.sync_service import SyncService

    started = LoginStarted(
        "ABCD-2345",
        "secret",
        expires_at=2_000_000_000,
        interval=1,
        verify_url="https://hub.example/o/r/device",
    )
    monkeypatch.setattr(SyncService, "request_login", lambda self, url: started)
    begun: list[tuple[str, object]] = []
    monkeypatch.setattr(
        remote.sync_jobs,
        "start_connect",
        lambda url, login=None: begun.append((url, login)),
    )
    answer = client.post("/api/remote/connect", json={"url": "https://hub.example"})
    assert answer.status_code == 202, answer.text
    assert answer.json() == {
        "mode": "approval",
        "code": "ABCD-2345",
        "expires_at": 2_000_000_000,
        "verify_url": "https://hub.example/o/r/device",
    }
    assert begun == [("https://hub.example", started)]

    # The waiting card reads the same page address from the status.
    monkeypatch.setattr(remote.sync_jobs, "awaiting", started)
    monkeypatch.setattr(
        remote.sync_jobs, "_connecting", types.SimpleNamespace(is_alive=lambda: True)
    )
    waiting = client.get("/api/remote").json()["awaiting_approval"]
    assert waiting["verify_url"] == "https://hub.example/o/r/device"


def test_a_project_with_no_missing_files_lists_none(client: TestClient) -> None:
    body = client.get("/api/remote/files/missing").json()
    assert body == {"shas": [], "ignored": [], "groups": [], "server_checked": True}
    ignored = client.post("/api/remote/files/missing/ignore", json={})
    assert ignored.status_code == 200 and ignored.json() == {"count": 0}
    removed = client.post("/api/remote/files/missing/remove", json={"dry_run": True})
    assert removed.status_code == 200 and removed.json()["changed"] == 0


def test_the_approval_page_must_be_on_the_authoritys_own_origin() -> None:
    """A hostile authority cannot aim a person at another page."""
    from civex.domain.sync import LoginStarted
    from civex.services.sync_service import _own_page

    def page(url: str | None) -> str | None:
        login = LoginStarted(
            "AB-12", "secret", expires_at=1, interval=1, verify_url=url
        )
        return _own_page(login, "https://hub.example/o/r/data").verify_url

    good = "https://hub.example/o/r/device?code=AB-12"
    assert page(good) == good
    assert page(None) is None
    for bad in (
        "javascript:alert(1)",
        "data:text/html,hi",
        "https://evil.example/o/r/device",
        "https://hub.example.evil.example/device",
        "https://user@hub.example/device",
        "http://hub.example/device",
        "http://hub.example:99999/device",
        "/o/r/device",
        "device",
    ):
        assert page(bad) is None, bad


def test_known_says_whether_this_computer_joined_before(client, monkeypatch) -> None:
    from civex.services.sync_service import SyncService

    monkeypatch.setattr(SyncService, "needs_approval", lambda self, url, invite: True)
    assert client.get("/api/remote/known", params={"url": "https://h"}).json() == {
        "joined": False
    }


def test_a_refusal_is_reported_as_no_access(client, monkeypatch) -> None:
    from civex.domain.sync import SyncError
    from civex.server.routers import remote
    from civex.services.sync_service import SyncService

    def refuse(self, url, invite, **kw):
        raise SyncError("The server refused this device", retryable=False, status=403)

    monkeypatch.setattr(SyncService, "connect", refuse)
    remote.sync_jobs._connect("https://h/o/r/data")
    assert remote.sync_jobs.connect_error_kind == "no_access"
    try:
        assert client.get("/api/remote").json()["connect_error_kind"] == "no_access"
    finally:
        remote.sync_jobs.connect_error = None
        remote.sync_jobs.connect_error_kind = None
        remote.sync_jobs.connect_error_detail = None


def _authority_that(monkeypatch, hello_error):
    """A computer that has joined `https://hub.example` (for another project)
    whose authority answers `hello` with `hello_error` (None: knows us)."""
    from civex import user_state
    from civex.domain.sync import LoginStarted
    from civex.server.routers import remote
    from civex.services.sync_service import SyncService

    monkeypatch.setattr(user_state, "authority_for", lambda url: "some-key")
    asked: list[str] = []

    class Probe:
        def hello(self):
            asked.append("hello")
            if hello_error:
                raise hello_error
            return None

        def close(self):
            pass

    monkeypatch.setattr(SyncService, "_made", lambda self, url: Probe())
    started = LoginStarted(
        "ABCD-2345", "secret", expires_at=2_000_000_000, interval=1, verify_url=None
    )
    monkeypatch.setattr(SyncService, "request_login", lambda self, url: started)
    begun: list = []
    monkeypatch.setattr(
        remote.sync_jobs, "start_connect", lambda url, login=None: begun.append(login)
    )
    return asked, started, begun


def test_a_second_project_on_a_joined_computer_gets_a_code(client, monkeypatch):
    """The computer joined that address for another project: this project's
    device is not known there, so the app asks to join instead of refusing."""
    from civex.domain.sync import SyncError

    gone = SyncError("never joined", retryable=False, status=401, code="not_a_device")
    asked, started, begun = _authority_that(monkeypatch, gone)
    answer = client.post("/api/remote/connect", json={"url": "https://hub.example"})
    assert answer.status_code == 202, answer.text
    assert answer.json()["mode"] == "approval" and answer.json()["code"] == "ABCD-2345"
    assert asked == ["hello"] and begun == [started]


def test_a_revoked_device_gets_a_code_too(client, monkeypatch):
    from civex.domain.sync import SyncError

    revoked = SyncError("revoked", retryable=False, status=401, code="not_a_device")
    _, _, begun = _authority_that(monkeypatch, revoked)
    answer = client.post("/api/remote/connect", json={"url": "https://hub.example"})
    assert answer.json()["mode"] == "approval" and len(begun) == 1


def test_a_known_device_or_an_invite_skips_the_approval(client, monkeypatch):
    from civex.services.sync_service import SyncService

    _authority_that(monkeypatch, None)
    monkeypatch.setattr(SyncService, "check_connect", lambda self, url, invite: "empty")
    answer = client.post("/api/remote/connect", json={"url": "https://hub.example"})
    assert answer.json()["mode"] == "empty"
    # An invite never probes: the join itself is the check.
    asked, _, _ = _authority_that(monkeypatch, None)
    monkeypatch.setattr(
        SyncService, "check_connect", lambda self, url, invite: "joined"
    )
    client.post("/api/remote/connect", json={"url": "https://h", "invite": "x"})
    assert asked == []


def test_a_private_project_is_not_called_a_non_civex_server():
    from civex.domain.sync import SyncError
    from civex.services.http_wire import Reply, status_error

    text = str(status_error(Reply(404, {}, b"")))
    assert "not a civex sync server" not in text
    assert "private" in text and "sign in" in text

    from civex.services.sync_transport import HttpSyncTransport, _Shared

    for status in (401, 404):
        t = HttpSyncTransport.__new__(HttpSyncTransport)
        t._shared = _Shared()

        def refuse(*a, status=status, **k):
            raise SyncError("x", retryable=False, status=status)

        t._plain = refuse
        t._credentials = types.SimpleNamespace(device_id="d", private_key="k")
        from civex import keys

        keys_public = keys.public_of
        keys.public_of = lambda k: "p"
        try:
            try:
                t.request_login()
            except SyncError as e:
                assert "private" in str(e) and "sign in" in str(e)
            else:
                raise AssertionError("no refusal")
        finally:
            keys.public_of = keys_public


def test_a_failed_check_is_refused_not_turned_into_a_sign_in(client, monkeypatch):
    """Only `not_a_device` means ask to join: a busy host, a network failure or
    a skewed clock is said as it is, and no request to join is made."""
    from civex.domain.sync import SyncError
    from civex.services.sync_service import SyncService

    for err in (
        SyncError("busy", retryable=True, status=503),
        SyncError("Could not reach it", retryable=True),
        SyncError("clock", retryable=False, status=401, code="clock_skew"),
    ):
        _authority_that(monkeypatch, err)

        def never(self, url):
            raise AssertionError("asked to join")

        monkeypatch.setattr(SyncService, "request_login", never)
        answer = client.post("/api/remote/connect", json={"url": "https://hub.example"})
        assert answer.status_code == (502 if err.retryable else 400), err
        assert answer.json()["detail"] == str(err)
        # The same failure is "could not check", not "not joined".
        known = client.get("/api/remote/known", params={"url": "https://hub.example"})
        assert known.json() == {"joined": None}


def test_cancel_stops_a_connect_and_answers_with_the_status(client, monkeypatch):
    from civex.server.routers import remote

    stopped: list[bool] = []
    monkeypatch.setattr(
        remote.sync_jobs, "cancel_connect", lambda: stopped.append(True)
    )
    answer = client.post("/api/remote/connect/cancel")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert stopped == [True]
    assert body["connecting"] is False and body["awaiting_approval"] is None
    assert body["configured"] is False


def test_the_waiting_status_names_the_address_being_joined(client, monkeypatch):
    from civex.domain.sync import LoginStarted
    from civex.server.routers import remote

    started = LoginStarted(
        "ABCD-2345", "secret", expires_at=2_000_000_000, interval=1, verify_url=None
    )
    monkeypatch.setattr(remote.sync_jobs, "awaiting", started)
    monkeypatch.setattr(remote.sync_jobs, "connecting_to", "https://hub.example/o/r")
    monkeypatch.setattr(
        remote.sync_jobs, "_connecting", types.SimpleNamespace(is_alive=lambda: True)
    )
    waiting = client.get("/api/remote").json()["awaiting_approval"]
    assert waiting["address"] == "https://hub.example/o/r"
