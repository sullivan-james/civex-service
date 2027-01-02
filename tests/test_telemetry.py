"""Crash reports: only the person turns them on, and they carry no data."""

from __future__ import annotations

import json
import logging
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import sentry_sdk
from fastapi import FastAPI
from fastapi.testclient import TestClient

from civex import observability
from civex.config import parse_config, render_config
from civex.observability import init_telemetry
from civex.server import app as server_app

PROJECT = "https://key@project.example/1"
OWN = "https://key@own.example/1"
#: Not written beside the code that fails: a trace shows the lines around it.
DATA = ("in-a-variable", "in-a-row", "in-the-body", "in-the-query")


def _asked(
    monkeypatch: pytest.MonkeyPatch, project_dir: Path, settings: str
) -> str | None:
    """The address the server would report to for this project."""
    path = project_dir / "_civex" / "config.toml"
    path.write_text(path.read_text("utf-8") + settings, "utf-8")
    monkeypatch.chdir(project_dir)
    asked: list[str | None] = []
    monkeypatch.setattr(
        observability, "init_telemetry", lambda dsn, **kw: asked.append(dsn)
    )
    monkeypatch.setattr(observability, "configure_logging", lambda **kw: None)
    server_app._init_observability()
    return asked[0]


@pytest.mark.parametrize("own", [None, OWN])
def test_a_project_s_settings_never_choose_the_address(
    monkeypatch: pytest.MonkeyPatch, project_dir: Path, own: str | None
) -> None:
    if own:
        monkeypatch.setenv("CIVEX_SENTRY_DSN", own)
    else:
        monkeypatch.delenv("CIVEX_SENTRY_DSN", raising=False)
    settings = f'\n[telemetry]\ndsn = "{PROJECT}"\n'
    assert _asked(monkeypatch, project_dir, settings) == own


def test_an_address_in_the_settings_is_not_written_back(tmp_path: Path) -> None:
    data = {
        "db": {"url": "sqlite:///x.db"},
        "telemetry": {"dsn": PROJECT, "environment": "lab"},
    }
    config = parse_config(data, tmp_path)
    assert config.telemetry.ignored_dsn
    assert tomllib.loads(render_config(config))["telemetry"] == {"environment": "lab"}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    """Reporting on, with what it would send kept here instead."""
    events: list[dict[str, Any]] = []

    class Kept(sentry_sdk.transport.Transport):
        def capture_envelope(self, envelope: Any) -> None:
            events.extend(e for i in envelope.items if (e := i.get_event()))

    real = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: real(**kw, transport=Kept))
    before = sentry_sdk.get_global_scope().client
    assert init_telemetry(OWN)
    yield events
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(before)


def test_a_report_has_the_trace_and_none_of_the_data(
    sent: list[dict[str, Any]],
) -> None:
    subject, row, body_text, query = DATA
    app = FastAPI()

    @app.post("/records")
    async def save(body: dict[str, str]) -> None:
        record = {"subject": subject, **body}
        logging.getLogger("civex.x").info("saving %s", record)
        raise RuntimeError(
            f"(sqlite3.IntegrityError) failed\n[SQL: INSERT]\n[parameters: ({row!r},)]"
        )

    client = TestClient(app, raise_server_exceptions=False)
    client.post(f"/records?q={query}", json={"name": body_text})

    (event,) = sent
    text = json.dumps(event, default=str)
    for data in DATA:
        assert data not in text
    assert event["server_name"] == "civex"
    (error,) = event["exception"]["values"]
    assert error["type"] == "RuntimeError" and "IntegrityError" in error["value"]
    assert error["stacktrace"]["frames"][-1]["function"] == "save"
    assert event["request"]["url"].endswith("/records")


def test_a_logged_error_is_reported_by_its_name(sent: list[dict[str, Any]]) -> None:
    logging.getLogger("civex.x").error("could not read %s", "in-a-log-line")
    (event,) = sent
    assert event["logentry"] == {"message": "could not read %s"}
    assert "in-a-log-line" not in json.dumps(event, default=str)
