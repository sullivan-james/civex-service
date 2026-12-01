from __future__ import annotations

from pathlib import Path

import pytest

from typer.testing import CliRunner

from civex.main import app

runner = CliRunner()


def test_status_says_so_when_not_following_an_authority(project_dir: Path) -> None:
    result = runner.invoke(app, ["sync", "status"])
    assert result.exit_code == 0, result.output
    assert "Not following" in result.output


def test_sync_now_without_an_authority_explains(project_dir: Path) -> None:
    result = runner.invoke(app, ["sync", "now"])
    assert result.exit_code == 1
    assert "civex sync connect" in result.output


def test_devices_are_invited_listed_cancelled_and_revoked(project_dir: Path) -> None:
    assert runner.invoke(app, ["sync", "authority", "enable"]).exit_code == 0
    invited = runner.invoke(app, ["sync", "device", "invite", "laptop"])
    assert invited.exit_code == 0, invited.output
    assert "civex_inv_" in invited.output and "This authority's key" in invited.output
    assert "invited, until" in runner.invoke(app, ["sync", "device", "list"]).output
    assert runner.invoke(app, ["sync", "device", "cancel", "laptop"]).exit_code == 0
    assert runner.invoke(app, ["sync", "device", "cancel", "laptop"]).exit_code == 1
    assert runner.invoke(app, ["sync", "device", "revoke", "laptop"]).exit_code == 1


def test_conflicts_lists_nothing_on_a_fresh_project(project_dir: Path) -> None:
    result = runner.invoke(app, ["sync", "conflicts"])
    assert result.exit_code == 0
    assert "No conflicts" in result.output


def test_the_recorded_name_can_be_chosen_and_reset(project_dir: Path) -> None:
    assert "Dana" in runner.invoke(app, ["sync", "user", "Dana"]).output
    assert "Dana" in runner.invoke(app, ["sync", "user"]).output
    assert "Dana" not in runner.invoke(app, ["sync", "user", "--reset"]).output


def test_the_name_lives_in_this_projects_config(project_dir: Path) -> None:
    runner.invoke(app, ["sync", "user", "Dana"])
    assert 'name = "Dana"' in (project_dir / "_civex" / "config.toml").read_text()


def test_the_interval_can_be_never(project_dir: Path) -> None:
    assert "only when asked" in runner.invoke(app, ["sync", "interval", "never"]).output
    assert runner.invoke(app, ["sync", "interval", "2"]).exit_code == 1


# -- what the app can do, the CLI can too ---------------------------------------


def _clash(ctx, make_schema, make_collection, make_record):
    """A record whose 'site' clashed: the authority's value stayed."""
    make_schema("spot", fields=[("site", "string")])
    make_collection("survey")
    record = make_record("survey", "spot", {"site": "theirs"})
    field = next(f for f in ctx.schema_svc.get("spot").fields if f.name == "site")
    clash = ctx.sync_repo.add_conflict(
        kind="conflict",
        entity_type="record",
        entity_id=record.id,
        field=f"data.{field.id}",
        yours="mine",
        theirs="theirs",
        op_id=None,
        device_name=None,
        message=None,
    )
    ctx.commit()
    return record, clash


def test_a_clash_can_be_settled_with_another_value(
    ctx, make_schema, make_collection, make_record
) -> None:
    record, clash = _clash(ctx, make_schema, make_collection, make_record)
    result = runner.invoke(
        app, ["sync", "resolve", str(clash.id), "--take", "value", "--value", '"both"']
    )
    assert result.exit_code == 0, result.output
    ctx._session.expire_all()
    assert ctx.record_svc.get(str(record.id)).data["site"] == "both"


def test_keeping_theirs_can_be_taken_back(
    ctx, make_schema, make_collection, make_record
) -> None:
    _, clash = _clash(ctx, make_schema, make_collection, make_record)
    runner.invoke(app, ["sync", "resolve", str(clash.id), "--take", "theirs"])
    result = runner.invoke(app, ["sync", "reopen", str(clash.id)])
    assert result.exit_code == 0, result.output
    assert "Opened 1 again" in result.output
    ctx._session.expire_all()
    assert ctx.sync_repo.get_conflict(clash.id).status == "open"


def test_conflicts_can_be_narrowed_to_one_record(
    ctx, make_schema, make_collection, make_record
) -> None:
    record, _ = _clash(ctx, make_schema, make_collection, make_record)
    mine = runner.invoke(app, ["sync", "conflicts", "--record", str(record.id)])
    other = runner.invoke(
        app, ["sync", "conflicts", "--record", "00000000-0000-0000-0000-000000000000"]
    )
    assert "mine" in mine.output and "theirs" in mine.output  # its row
    assert "No conflicts" in other.output


def test_connecting_without_an_invite_asks_the_server_to_be_let_in(
    project_dir: Path,
) -> None:
    """Never joined and no invite: the command asks the server for a code to
    be approved, so a server that can't be reached is what fails."""
    result = runner.invoke(app, ["sync", "connect", "http://127.0.0.1:9"])
    assert result.exit_code == 1
    assert "Could not reach" in result.output


def test_serving_is_switched_the_same_way_as_in_the_app(project_dir: Path) -> None:
    from civex.config import load_config

    assert runner.invoke(app, ["sync", "authority", "enable"]).exit_code == 0
    assert load_config().sync.serve is True
    assert runner.invoke(app, ["sync", "authority", "disable"]).exit_code == 0
    assert load_config().sync.serve is False


# -- device sign-in from the CLI --------------------------------------------------


def _fake_connect(verify_url: str | None, seen: dict):
    from civex.domain.sync import LoginStarted

    def connect(self, url, invite, progress=None, on_code=None):  # noqa: ANN001
        seen["invite"] = invite
        assert on_code is not None
        on_code(
            LoginStarted(
                user_code="ABCD-2345",
                device_code="secret",
                expires_at=4_000_000_000,
                interval=1,
                verify_url=verify_url,
            )
        )
        return "empty"

    return connect


def test_the_code_is_shown_with_the_page_to_enter_it_at(
    project_dir: Path, monkeypatch
) -> None:
    from civex.services.sync_service import SyncService

    monkeypatch.setattr(
        SyncService, "connect", _fake_connect("https://hub.example/device", {})
    )
    result = runner.invoke(app, ["sync", "connect", "https://hub.example"])
    assert result.exit_code == 0, result.output
    out = " ".join(result.output.split())
    # Not a terminal here: printed, not opened.
    assert "To approve this computer, go to" in out
    assert "https://hub.example/device" in out and "ABCD-2345" in out
    assert "civex sync device approve" not in out


def test_the_old_hint_stays_for_an_authority_with_no_page(
    project_dir: Path, monkeypatch
) -> None:
    from civex.services.sync_service import SyncService

    monkeypatch.setattr(SyncService, "connect", _fake_connect(None, {}))
    result = runner.invoke(app, ["sync", "connect", "http://127.0.0.1:9"])
    assert result.exit_code == 0, result.output
    assert "civex sync device approve ABCD-2345" in " ".join(result.output.split())


def test_clone_signs_in_when_there_is_no_invite(tmp_path: Path, monkeypatch) -> None:
    from civex.services.sync_service import SyncService

    monkeypatch.chdir(tmp_path)
    seen: dict = {}
    monkeypatch.setattr(
        SyncService, "connect", _fake_connect("https://hub.example/device", seen)
    )
    monkeypatch.delenv("CIVEX_SYNC_INVITE", raising=False)
    result = runner.invoke(app, ["clone", "https://hub.example/birds", "copy"])
    assert result.exit_code == 0, result.output
    assert seen["invite"] is None
    assert "ABCD-2345" in result.output and "Cloned into" in result.output
    assert (tmp_path / "copy").is_dir()


@pytest.fixture
def a_browser(monkeypatch):
    """A person at a terminal with a display: the browser may be opened, and
    what was opened is recorded instead."""
    import webbrowser

    from civex.cli import browser

    for name in ("CI", "SSH_CONNECTION", "SSH_TTY", "BROWSER", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(browser, "_stdout_is_a_terminal", lambda: True)
    opened: list[str] = []
    monkeypatch.setattr(
        webbrowser, "open", lambda url, new=0: opened.append(url) or True
    )
    return opened


def _connect_with_page(monkeypatch, *args: str):
    from civex.services.sync_service import SyncService

    monkeypatch.setattr(
        SyncService, "connect", _fake_connect("https://hub.example/device", {})
    )
    return runner.invoke(app, ["sync", "connect", "https://hub.example", *args])


def test_the_browser_opens_at_the_page_and_the_link_is_printed_too(
    project_dir: Path, monkeypatch, a_browser
) -> None:
    result = _connect_with_page(monkeypatch)
    assert result.exit_code == 0, result.output
    assert a_browser == ["https://hub.example/device"]
    out = " ".join(result.output.split())
    assert "Opening your browser to approve this computer" in out
    assert "https://hub.example/device" in out and "ABCD-2345" in out


def test_no_browser_only_prints(project_dir: Path, monkeypatch, a_browser) -> None:
    result = _connect_with_page(monkeypatch, "--no-browser")
    assert result.exit_code == 0, result.output
    assert a_browser == []
    assert "https://hub.example/device" in result.output


@pytest.mark.parametrize(
    "env",
    [{"CI": "true"}, {"SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22", "DISPLAY": None}],
)
def test_no_browser_under_ci_or_over_ssh_without_a_display(
    project_dir: Path, monkeypatch, a_browser, env: dict
) -> None:
    for name, value in env.items():
        if value is None:
            monkeypatch.delenv(name)
        else:
            monkeypatch.setenv(name, value)
    result = _connect_with_page(monkeypatch)
    assert result.exit_code == 0, result.output
    assert a_browser == []
    assert "https://hub.example/device" in result.output


def test_a_browser_that_fails_to_open_never_fails_the_command(
    project_dir: Path, monkeypatch, a_browser
) -> None:
    import webbrowser

    def broken(url, new=0):  # noqa: ANN001
        raise webbrowser.Error("no runnable browser")

    monkeypatch.setattr(webbrowser, "open", broken)
    result = _connect_with_page(monkeypatch)
    assert result.exit_code == 0, result.output
    assert "https://hub.example/device" in result.output


def test_no_page_no_browser(project_dir: Path, monkeypatch, a_browser) -> None:
    from civex.services.sync_service import SyncService

    monkeypatch.setattr(SyncService, "connect", _fake_connect(None, {}))
    result = runner.invoke(app, ["sync", "connect", "http://127.0.0.1:9"])
    assert result.exit_code == 0, result.output
    assert a_browser == []


def test_clone_takes_no_browser(tmp_path: Path, monkeypatch, a_browser) -> None:
    from civex.services.sync_service import SyncService

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CIVEX_SYNC_INVITE", raising=False)
    monkeypatch.setattr(
        SyncService, "connect", _fake_connect("https://hub.example/device", {})
    )
    result = runner.invoke(
        app, ["clone", "https://hub.example/birds", "copy", "--no-browser"]
    )
    assert result.exit_code == 0, result.output
    assert a_browser == [] and "ABCD-2345" in result.output


def _syncing(monkeypatch, *refusals):
    """`sync now` against a fake: each sync raises the next refusal, then
    succeeds; sign-ins show a code with the server's page."""
    from civex.domain.sync import LoginStarted
    from civex.services import sync_service
    from civex.services.sync_service import SyncReport, SyncService

    seen = {"syncs": 0, "sign_ins": 0}
    left = list(refusals)

    def sync(self, progress=None):  # noqa: ANN001
        seen["syncs"] += 1
        if left:
            raise left.pop(0)
        return SyncReport(pushed=1)

    def sign_in_again(self, on_code):  # noqa: ANN001
        seen["sign_ins"] += 1
        on_code(
            LoginStarted(
                user_code="WXYZ-6789",
                device_code="secret",
                expires_at=4_000_000_000,
                interval=1,
                verify_url="https://hub.example/birds/device?code=WXYZ-6789",
            )
        )

    monkeypatch.setattr(SyncService, "configured", property(lambda self: True))
    monkeypatch.setattr(SyncService, "sync", sync)
    monkeypatch.setattr(SyncService, "sign_in_again", sign_in_again)
    monkeypatch.setattr("civex.cli.sync._files_owed", lambda c: None)
    assert sync_service  # imported for the monkeypatch target
    return seen


def test_a_push_refused_for_sign_in_signs_in_and_syncs_again_once(
    project_dir: Path, monkeypatch, a_browser
) -> None:
    from civex.domain.sync import SIGN_IN_REQUIRED, SyncError

    unlinked = SyncError(
        "This device is not linked", retryable=False, status=403, code=SIGN_IN_REQUIRED
    )
    seen = _syncing(monkeypatch, unlinked)
    result = runner.invoke(app, ["sync", "now"])
    assert result.exit_code == 0, result.output
    assert seen == {"syncs": 2, "sign_ins": 1}
    assert a_browser == ["https://hub.example/birds/device?code=WXYZ-6789"]
    assert "WXYZ-6789" in result.output and "sent 1" in result.output

    # Refused again after approving: shown, not asked a second time.
    seen = _syncing(monkeypatch, unlinked, unlinked)
    again = runner.invoke(app, ["sync", "now", "--no-browser"])
    assert again.exit_code == 1
    assert seen == {"syncs": 2, "sign_ins": 1}


def test_a_refusal_for_permission_is_shown_as_it_is(
    project_dir: Path, monkeypatch, a_browser
) -> None:
    from civex.domain.sync import SyncError

    may_not = SyncError(
        "You may not write to this project", retryable=False, status=403
    )
    seen = _syncing(monkeypatch, may_not)
    result = runner.invoke(app, ["sync", "now"])
    assert result.exit_code == 1
    assert seen == {"syncs": 1, "sign_ins": 0}
    assert a_browser == []
    assert "You may not write to this project" in result.output


def test_auth_status_says_so_when_not_following(project_dir: Path) -> None:
    result = runner.invoke(app, ["auth", "status"])
    assert result.exit_code == 0, result.output
    assert "Not following" in result.output


def test_auth_status_shows_remote_device_joined_and_last_error(
    project_dir: Path, monkeypatch
) -> None:
    from civex.services.sync_service import DeviceIdentity, SyncService

    who = DeviceIdentity(
        remote="https://hub.example",
        device_id="d-1",
        joined=True,
        device_name="laptop",
        last_error="boom",
        last_error_at="2026-01-01",
    )
    monkeypatch.setattr(SyncService, "identity", lambda self, ask=True: who)
    result = runner.invoke(app, ["auth", "status"])
    assert result.exit_code == 0, result.output
    out = " ".join(result.output.split())
    assert "Authority https://hub.example" in out
    assert "Device laptop" in out
    assert "Device id d-1" in out
    assert "Joined yes" in out
    assert "Last sync error boom" in out


def test_clone_stops_cleanly_when_sign_in_is_denied_and_can_be_run_again(
    tmp_path: Path, monkeypatch
) -> None:
    from civex.domain.sync import SyncError
    from civex.services.sync_service import SyncService

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CIVEX_SYNC_INVITE", raising=False)

    def denied(self, url, invite, progress=None, on_code=None):  # noqa: ANN001
        raise SyncError("The request was denied, or it expired", retryable=False)

    monkeypatch.setattr(SyncService, "connect", denied)
    result = runner.invoke(app, ["clone", "https://hub.example/birds", "copy"])
    assert result.exit_code == 1
    assert "denied, or it expired" in " ".join(result.output.split())
    assert "Cloned into" not in result.output

    # The folder an attempt left behind is used again, not refused.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(SyncService, "connect", _fake_connect(None, {}))
    again = runner.invoke(app, ["clone", "https://hub.example/birds", "copy"])
    assert again.exit_code == 0, again.output
    assert "Cloned into" in again.output


def test_clone_will_not_connect_a_project_that_already_holds_data(
    tmp_path: Path, monkeypatch
) -> None:
    from civex.services.sync_service import SyncService

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(SyncService, "connect", _fake_connect(None, {}))
    assert (
        runner.invoke(app, ["clone", "https://hub.example/birds", "copy"]).exit_code
        == 0
    )
    monkeypatch.chdir(tmp_path / "copy")
    assert runner.invoke(app, ["schema", "create", "thing"]).exit_code == 0
    monkeypatch.chdir(tmp_path)
    again = runner.invoke(app, ["clone", "https://hub.example/birds", "copy"])
    assert again.exit_code == 1
    assert "already a civex project" in " ".join(again.output.split())
