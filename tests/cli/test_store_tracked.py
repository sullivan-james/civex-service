"""`civex import-files run --track` and `civex store tracked`: track a folder
where it is, see it, look it over, pick it by hand, stop tracking it."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from civex.console import console
from civex.main import app

from services.tracked_helpers import (  # type: ignore[import-not-found]
    make_drive,
    read_only_guard,
    use_drives,
)

runner = CliRunner()


@pytest.fixture(autouse=True)
def _wide(monkeypatch: pytest.MonkeyPatch) -> None:
    """A long temp path never wraps. (Set on the shared console: it may have
    read COLUMNS already, when it was made.)"""
    monkeypatch.setattr(console, "_width", 1000)


def _cli(*args: str, input: str | None = None):  # noqa: A002 - CliRunner's name
    return runner.invoke(app, list(args), input=input)


def test_track_see_check_pick_and_stop(
    project_dir: Path, tmp_path_factory, monkeypatch: pytest.MonkeyPatch
):
    usb = make_drive(tmp_path_factory.mktemp("drives") / "usb")
    use_drives(monkeypatch, usb)
    assert _cli("collection", "create", "photos").exit_code == 0
    folder = str(usb / "survey")
    with read_only_guard(usb):
        made = _cli(
            "import-files", "new", "Survey", folder, "-c", "photos", "-k", "photo"
        )
        assert made.exit_code == 0, made.output
        checked = _cli("import-files", "check", "survey", folder)
        assert "to copy" in checked.output
        ran = _cli("import-files", "run", "survey", "--track", "--yes")
        assert ran.exit_code == 0, ran.output
        assert "Done: 3 added" in ran.output

        listed = _cli("store", "tracked", "list")
        assert listed.exit_code == 0, listed.output
        assert "survey: 3 files" in listed.output and "connected" in listed.output
        key = "tracked-usb"
        assert "tracked" in _cli("store", "list").output

        looked = _cli("store", "tracked", "check", key)
        assert "3 as they were" in looked.output, looked.output

    (usb / ".civex-volume").unlink()  # the marker is lost
    with read_only_guard(usb):
        assert "drive not found" in _cli("store", "tracked", "list").output
        options = _cli("store", "tracked", "pick", key)
        assert str(usb.as_posix()) in options.output, options.output
        picked = _cli("store", "tracked", "pick", key, str(usb))
        assert picked.exit_code == 0, picked.output
        assert "connected" in picked.output

        refused = _cli("store", "tracked", "untrack", key, "survey", input="n\n")
        assert refused.exit_code == 1
        assert "they stay on the drive" in refused.output
        done = _cli("store", "tracked", "untrack", key, "survey", "--yes")
        assert done.exit_code == 0, done.output
    assert "No tracked drives" in _cli("store", "tracked", "list").output
