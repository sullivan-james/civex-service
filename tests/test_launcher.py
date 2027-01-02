"""The Desktop shortcut that starts civex."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civex import launcher
from civex.domain.exceptions import ConfigError


@pytest.fixture
def desktop(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "Desktop"
    d.mkdir()
    monkeypatch.setattr(launcher, "desktop_dir", lambda: d)
    return d


def test_shortcut_runs_serve_open_in_the_project(tmp_path, desktop, monkeypatch):
    monkeypatch.setattr(launcher, "_platform", lambda: "linux")
    project = tmp_path / "my study"
    project.mkdir()
    path = launcher.create_shortcut(project)

    assert path.parent == desktop and path.name == "Civex - my study.desktop"
    text = path.read_text()
    assert f"Path={launcher._entry(str(project.resolve()))}" in text
    assert "serve" in text and "--open" in text
    assert launcher._quoted([sys.executable], "linux") in text
    assert "Terminal=true" in text
    if sys.platform != "win32":
        assert path.stat().st_mode & 0o111  # executable


def test_each_platform_gets_its_own_kind_of_file(tmp_path, desktop, monkeypatch):
    project = tmp_path / "p"
    project.mkdir()
    for platform, suffix in [("macos", ".command"), ("windows", ".bat")]:
        monkeypatch.setattr(launcher, "_platform", lambda p=platform: p)
        path = launcher.create_shortcut(project)
        assert path.suffix == suffix
        assert str(project.resolve()) in path.read_text()


def test_under_wsl_the_shortcut_is_a_windows_batch_file_that_calls_wsl(
    tmp_path, desktop, monkeypatch
):
    monkeypatch.setattr(launcher, "_platform", lambda: "wsl")
    project = tmp_path / "study"
    project.mkdir()
    path = launcher.create_shortcut(project)

    assert path.suffix == ".bat" and path.parent == desktop
    text = path.read_text()
    assert f'wsl.exe --cd "{project.resolve()}"' in text
    assert "serve" in text and "--open" in text


@pytest.mark.skipif(sys.platform == "win32", reason="no such name on Windows")
def test_a_folder_name_is_only_ever_a_name(tmp_path, desktop, monkeypatch):
    """Whatever characters it has, the script goes to that folder and no more."""
    monkeypatch.setattr(launcher, "_platform", lambda: "macos")
    monkeypatch.setattr(launcher, "_command", lambda: ["/bin/pwd"])
    monkeypatch.chdir(tmp_path)
    project = tmp_path / """it's $(touch made) `touch made` "x" \\ $HOME"""
    project.mkdir()
    path = launcher.create_shortcut(project)
    done = subprocess.run(["/bin/bash", str(path)], capture_output=True, text=True)
    assert done.stdout.strip() == str(project.resolve())
    assert not (tmp_path / "made").exists() and not (project / "made").exists()


def test_a_percent_sign_in_a_folder_name_is_kept_in_a_batch_file(
    tmp_path, desktop, monkeypatch
):
    project = tmp_path / "50%PATH%"
    project.mkdir()
    for platform in ("windows", "wsl"):
        monkeypatch.setattr(launcher, "_platform", lambda p=platform: p)
        assert "50%%PATH%%" in launcher.create_shortcut(project).read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="no such name on Windows")
@pytest.mark.parametrize(
    ("platform", "name"), [("linux", "a\nExec=b"), ("macos", "a\nb"), ("wsl", 'a"b')]
)
def test_a_name_a_shortcut_cannot_hold_is_refused(
    tmp_path, desktop, monkeypatch, platform, name
):
    monkeypatch.setattr(launcher, "_platform", lambda: platform)
    project = tmp_path / name
    project.mkdir()
    with pytest.raises(ConfigError, match="rename the folder"):
        launcher.create_shortcut(project)
    assert list(desktop.iterdir()) == []


def test_no_desktop_is_a_clear_error(tmp_path, monkeypatch):
    def none():
        raise ConfigError("There is no Desktop folder to put a shortcut in.")

    monkeypatch.setattr(launcher, "desktop_dir", none)
    with pytest.raises(ConfigError):
        launcher.create_shortcut(tmp_path)


def test_settings_endpoint_creates_the_shortcut(client: TestClient, desktop):
    before = client.get("/api/settings/shortcut").json()
    assert before["exists"] is False

    after = client.post("/api/settings/shortcut").json()
    assert after["exists"] is True
    assert Path(after["path"]).parent == desktop
    assert client.get("/api/settings/shortcut").json()["exists"] is True
