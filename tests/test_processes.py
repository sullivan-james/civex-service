"""Starting and stopping processes, on every OS."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

import civex
from civex.processes import (
    find_program,
    new_group_kwargs,
    pid_alive,
    program,
    terminate_tree,
)

_SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


def test_a_running_process_is_alive_and_a_finished_one_is_not() -> None:
    import os

    assert pid_alive(os.getpid())
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    assert not pid_alive(done.pid)
    assert not pid_alive(0)


def test_terminate_tree_stops_a_child_started_in_its_own_group() -> None:
    proc = subprocess.Popen(_SLEEP, **new_group_kwargs())
    try:
        assert pid_alive(proc.pid)
        terminate_tree(proc, grace_seconds=5.0)
        assert proc.poll() is not None
        assert not pid_alive(proc.pid)
    finally:
        if proc.poll() is None:
            proc.kill()


def test_terminate_tree_on_an_already_finished_process_is_harmless() -> None:
    proc = subprocess.Popen([sys.executable, "-c", "pass"], **new_group_kwargs())
    proc.wait()
    terminate_tree(proc)


def test_on_windows_a_child_gets_no_console_window(monkeypatch) -> None:
    """The desktop app runs under pythonw: a console child (uv, a plugin's
    python) would otherwise open a window of its own for each step."""
    from civex.processes import no_window_kwargs

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200, raising=False
    )
    assert no_window_kwargs() == {"creationflags": 0x08000000}
    assert new_group_kwargs()["creationflags"] & 0x08000000
    assert new_group_kwargs()["creationflags"] & 0x00000200


@pytest.fixture
def windows_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A computer that looks for programs as Windows does: `here` is the
    current folder, `apps` is on PATH, and so are "." and an empty entry."""
    monkeypatch.setattr(sys, "platform", "win32")
    for name in ("here", "apps", "Windows/System32"):
        (tmp_path / name).mkdir(parents=True)
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path / "Windows"))
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.CMD")
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", str(tmp_path / "apps")]))
    monkeypatch.chdir(tmp_path / "here")
    return tmp_path


def test_a_program_is_never_the_one_in_the_current_folder(
    windows_folders: Path,
) -> None:
    (windows_folders / "here" / "docker.exe").touch()
    assert find_program("docker") is None
    with pytest.raises(FileNotFoundError, match="docker is not installed"):
        program("docker")
    (windows_folders / "apps" / "docker.exe").touch()
    assert program("docker") == str(windows_folders / "apps" / "docker.exe")


def test_a_program_of_the_system_comes_first(windows_folders: Path) -> None:
    for folder in ("apps", "Windows/System32"):
        (windows_folders / folder / "taskkill.exe").touch()
    system = windows_folders / "Windows" / "System32" / "taskkill.exe"
    assert Path(program("taskkill")) == system
    (windows_folders / "apps" / "tool.cmd").touch()
    assert find_program("tool") == str(windows_folders / "apps" / "tool.cmd")


@pytest.mark.skipif(sys.platform == "win32", reason="there it is a whole path")
def test_elsewhere_a_name_is_only_looked_for_on_path() -> None:
    assert program("docker") == "docker"


#: Run only where the current folder isn't looked in (or not on this computer).
_NOT_ON_WINDOWS = {
    *("open", "xdg-open", "xdg-user-dir", "gio", "ps", "sh", "wslpath"),
    *("cmd.exe", "explorer.exe"),  # from WSL, by its own PATH
}


def test_every_program_started_by_name_goes_through_program() -> None:
    source = Path(civex.__file__).parent
    found = []
    for path in source.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("run", "Popen")
                and getattr(node.func.value, "id", "") == "subprocess"
                and node.args
                and isinstance(node.args[0], ast.List)
            ):
                continue
            first = node.args[0].elts[0]
            if (
                isinstance(first, ast.Constant)
                and not str(first.value).startswith("/")
                and first.value not in _NOT_ON_WINDOWS
            ):
                found.append(f"{path.relative_to(source)}:{node.lineno}: {first.value}")
    assert not found, "start it with processes.program: " + "; ".join(found)
