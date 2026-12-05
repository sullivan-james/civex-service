"""A stop always leaves a reason (`civex.crash`)."""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading

import pytest

from civex import crash


@pytest.fixture()
def civex_dir(tmp_path):
    yield tmp_path / "_civex"
    crash.uninstall()


def _write_log(civex_dir, stamp):
    logs = civex_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "civex.log").write_text(
        json.dumps({"event": "x", "timestamp": "2020-01-01T00:00:00Z"})
        + "\n"
        + json.dumps({"event": "y", "timestamp": stamp})
        + "\n"
    )


def test_a_clean_stop_leaves_no_note(civex_dir):
    crash.install(civex_dir)
    assert (civex_dir / "logs" / "running").exists()
    assert (civex_dir / "logs" / "crash.log").exists()
    crash.stop_clean()
    assert not (civex_dir / "logs" / "running").exists()

    crash.install(civex_dir)
    assert crash.take_unexpected_stop(civex_dir) is None


def test_an_unclean_stop_is_said_at_the_next_start_once(civex_dir, caplog):
    crash.install(civex_dir)
    crash.uninstall()  # the process "died": the marker stays
    marker = civex_dir / "logs" / "running"
    marker.write_text(json.dumps({"pid": 2**22 + 12345}))  # a pid long gone
    _write_log(civex_dir, "2026-12-04T02:41:07Z")

    with caplog.at_level(logging.WARNING, logger="civex.crash"):
        crash.install(civex_dir)

    assert "the last run ended unexpectedly at 2026-12-04T02:41:07Z" in caplog.text
    assert crash.take_unexpected_stop(civex_dir) == "2026-12-04T02:41:07Z"
    assert crash.take_unexpected_stop(civex_dir) is None


def test_a_marker_of_a_server_still_running_is_left_alone(civex_dir):
    (civex_dir / "logs").mkdir(parents=True)
    (civex_dir / "logs" / "running").write_text(json.dumps({"pid": os.getppid()}))
    crash.install(civex_dir)
    assert crash.take_unexpected_stop(civex_dir) is None


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_uncaught_exceptions_are_logged(civex_dir, caplog):
    crash.install(civex_dir)
    with caplog.at_level(logging.CRITICAL, logger="civex.crash"):
        try:
            raise ValueError("boom in main")
        except ValueError:
            sys.excepthook(*sys.exc_info())
        t = threading.Thread(target=lambda: 1 / 0, name="worker-x")
        t.start()
        t.join()
    assert "boom in main" in caplog.text
    assert "uncaught exception in thread worker-x" in caplog.text
    assert "ZeroDivisionError" in caplog.text


def test_a_signal_is_logged_then_handled_as_before(civex_dir, caplog):
    seen = []
    previous = signal.signal(signal.SIGTERM, lambda n, f: seen.append(n))
    try:
        crash.install(civex_dir)
        with caplog.at_level(logging.WARNING, logger="civex.crash"):
            signal.raise_signal(signal.SIGTERM)
        assert f"stopping: signal {int(signal.SIGTERM)}" in caplog.text
        assert seen == [int(signal.SIGTERM)]  # the earlier handler still runs
        crash.stop_clean()
        assert signal.getsignal(signal.SIGTERM) is not crash._on_signal
    finally:
        signal.signal(signal.SIGTERM, previous)


def test_the_app_asks_once(civex_dir, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from civex.server.routers import status

    root = civex_dir.parent
    (civex_dir / "logs").mkdir(parents=True)
    (civex_dir / "logs" / "last-run.json").write_text(
        json.dumps({"ended_unexpectedly_at": "2026-12-04T02:41:07Z"})
    )
    monkeypatch.setattr("civex.config.find_project_root", lambda *a, **k: root)
    app = FastAPI()
    app.include_router(status.router)
    client = TestClient(app)
    first = client.post("/status/last-run").json()
    again = client.post("/status/last-run").json()
    assert first == {"ended_unexpectedly_at": "2026-12-04T02:41:07Z"}
    assert again == {"ended_unexpectedly_at": None}
