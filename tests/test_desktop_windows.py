"""Several desktop windows at once: each a process of its own, one per project.
No real windows here: the listener, the records and the spawn are tested
without pywebview."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from civex.desktop import windows
from civex.project import scaffold_project


@pytest.fixture(autouse=True)
def _own_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("CIVEX_USER_STATE", str(tmp_path / "state" / "sync.toml"))
    monkeypatch.setattr(windows, "_listener", None)
    monkeypatch.setattr(windows, "_mine", set())
    monkeypatch.setattr(windows, "_let_take_focus", lambda pid: None)
    yield
    if windows._listener is not None:
        windows._listener.close()


class _Other:
    """Another window (a listener of its own, as another process would run)."""

    def __init__(self) -> None:
        self.focused = 0
        self.listener = windows.Listener(self._focus)

    def _focus(self) -> None:
        self.focused += 1

    def open(self, project: Path, pid: int = 999_999) -> None:
        file = windows._record_file(project)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(
            json.dumps(
                {
                    "pid": pid,
                    "project": str(project),
                    "port": self.listener.port,
                    "token": self.listener.token,
                }
            )
        )

    def close(self) -> None:
        self.listener.close()


def _until(check, seconds: float = 5.0) -> None:
    import time

    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


# -- The command a new window starts with -------------------------------------


def test_a_new_window_runs_this_python_with_the_project() -> None:
    assert windows.spawn_command(
        "/p/x", executable="/tools/civex/bin/python", frozen=False, platform="linux"
    ) == [
        "/tools/civex/bin/python",
        "-P",
        "-m",
        "civex.desktop.tray",
        "--project",
        "/p/x",
    ]


def test_on_windows_a_new_window_never_opens_a_console(tmp_path: Path) -> None:
    (tmp_path / "python.exe").touch()
    (tmp_path / "pythonw.exe").touch()
    command = windows.spawn_command(
        "C:/p", executable=str(tmp_path / "python.exe"), frozen=False, platform="win32"
    )
    assert command[0] == str(tmp_path / "pythonw.exe")
    assert command[1:] == ["-P", "-m", "civex.desktop.tray", "--project", "C:/p"]


def test_a_frozen_app_is_its_own_program() -> None:
    assert windows.spawn_command(
        "/p/x", executable="/Applications/civex", frozen=True, platform="darwin"
    ) == ["/Applications/civex", "--project", "/p/x"]


def test_a_new_window_is_not_the_launchers(monkeypatch: pytest.MonkeyPatch) -> None:
    from civex.updates import REQUEST_ENV

    env = windows.spawn_env({REQUEST_ENV: "/x/update-request.json", "KEEP": "1"})
    assert REQUEST_ENV not in env
    assert env["KEEP"] == "1"
    assert env[windows.EXTRA_WINDOW_ENV] == "1"


def test_a_new_window_outlives_this_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    started: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(
        windows.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw))
    )
    windows.spawn(tmp_path)
    ((command, kwargs),) = started
    assert command[-2:] == ["--project", str(tmp_path)]
    assert kwargs["stdin"] is windows.subprocess.DEVNULL
    if sys.platform == "win32":
        assert kwargs["creationflags"]
    else:
        assert kwargs["start_new_session"] is True


# -- Which projects are open --------------------------------------------------


def test_a_project_open_in_another_window_is_found_and_brought_forward(
    tmp_path: Path,
) -> None:
    other = _Other()
    try:
        other.open(tmp_path)
        # However the folder is spelt.
        found = windows.open_elsewhere(tmp_path / "." / "sub" / "..")
        assert found is not None and found.port == other.listener.port
        assert windows.focus_if_open(tmp_path)
        _until(lambda: other.focused == 1)
    finally:
        other.close()


def test_a_crashed_windows_record_is_dropped(tmp_path: Path) -> None:
    other = _Other()
    other.open(tmp_path)
    other.close()  # the process is gone; its record stays behind
    assert windows.open_elsewhere(tmp_path) is None
    assert not windows._record_file(tmp_path).exists()
    assert not windows.focus_if_open(tmp_path)


def test_a_record_with_another_token_is_not_believed(tmp_path: Path) -> None:
    other = _Other()
    try:
        other.open(tmp_path)
        file = windows._record_file(tmp_path)
        data = json.loads(file.read_text())
        file.write_text(json.dumps({**data, "token": "guessed"}))
        assert windows.open_elsewhere(tmp_path) is None
        assert other.focused == 0
    finally:
        other.close()


def test_claiming_a_project_open_elsewhere_names_that_window(tmp_path: Path) -> None:
    windows.listen(lambda: None)
    other = _Other()
    try:
        other.open(tmp_path)
        assert windows.claim(tmp_path) is not None
        other.close()
        # Once it has gone, the project is this window's.
        assert windows.claim(tmp_path) is None
        record = json.loads(windows._record_file(tmp_path).read_text())
        assert record["pid"] == os.getpid()
        assert windows.open_elsewhere(tmp_path) is None  # this one is not "elsewhere"
    finally:
        other.close()


def test_releasing_leaves_other_windows_records(tmp_path: Path) -> None:
    windows.listen(lambda: None)
    mine, theirs = tmp_path / "mine", tmp_path / "theirs"
    assert windows.claim(mine) is None
    other = _Other()
    try:
        other.open(theirs)
        windows.release(theirs)
        assert windows._record_file(theirs).exists()
        assert [w.project for w in windows.others()] == [str(theirs)]
        windows.release_all()
        assert not windows._record_file(mine).exists()
    finally:
        other.close()


def test_others_drops_what_nobody_answers_for(tmp_path: Path) -> None:
    live, dead = _Other(), _Other()
    try:
        live.open(tmp_path / "a")
        dead.open(tmp_path / "b")
        dead.close()
        assert [w.project for w in windows.others()] == [str(tmp_path / "a")]
        assert not windows._record_file(tmp_path / "b").exists()
    finally:
        live.close()


# -- Where windows open, and what they share ----------------------------------


@pytest.mark.parametrize(
    ("screen", "saved", "others", "expected"),
    [
        # Each further window a step down and right of where the first opens.
        ((0, 0, 2560, 1440), None, 1, ("place", 672, 322, 1280, 860)),
        ((0, 0, 2560, 1440), None, 2, ("place", 704, 354, 1280, 860)),
        (
            (0, 0, 1920, 1080),
            {"x": 100, "y": 100, "width": 1000, "height": 700},
            1,
            ("place", 132, 132, 1000, 700),
        ),
        # Never off the screen.
        (
            (0, 0, 1920, 1080),
            {"x": 900, "y": 380, "width": 1000, "height": 700},
            3,
            ("place", 920, 380, 1000, 700),
        ),
        # The first fills the screen: the next is a little smaller, not on top.
        ((0, 0, 1280, 800), None, 1, ("place", 32, 32, 1152, 672)),
        ((0, 0, 2560, 1440), {"maximized": True}, 1, ("place", 32, 32, 1280, 860)),
        (None, None, 1, ("place", 32, 32, 1280, 860)),
    ],
)
def test_a_further_window_does_not_hide_the_last(
    screen, saved, others, expected
) -> None:
    from civex.desktop.tray import window_place

    assert window_place(screen, saved, others) == expected


def test_remembered_files_are_written_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from civex.desktop import tray

    target = tmp_path / "cfg" / "window.json"
    tray._write_atomic(target, json.dumps({"x": 1}))
    tray._write_atomic(target, json.dumps({"x": 2}))
    assert json.loads(target.read_text()) == {"x": 2}
    assert [p.name for p in target.parent.iterdir()] == ["window.json"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux folders")
def test_on_linux_each_open_window_has_its_own_web_view_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    base = tmp_path / "webview"
    monkeypatch.setattr(windows, "_held_storage", None)
    first = windows.storage_folder(base)
    held = windows._held_storage
    second = windows.storage_folder(base)  # the first is still held
    assert (first, second) == (base, tmp_path / "webview-2")
    held.close()  # the first window closed (or crashed)
    windows._held_storage.close()
    assert windows.storage_folder(base) == base


def test_elsewhere_the_web_view_folder_is_shared(tmp_path: Path) -> None:
    base = tmp_path / "webview"
    assert windows.storage_folder(base, platform="win32") == base
    assert windows.storage_folder(base, platform="darwin") == base


# -- What the pages ask for ----------------------------------------------------


@pytest.fixture
def tray(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from civex.desktop import tray

    monkeypatch.setattr(tray, "_current", None)
    monkeypatch.setattr(tray, "_RECENT_FILE", tmp_path / "cfg" / "recent.json")
    spawned: list[Path] = []
    monkeypatch.setattr(windows, "spawn", lambda path: spawned.append(Path(path)))
    tray.spawned = spawned  # type: ignore[attr-defined]
    return tray


def _project(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / name
    folder.mkdir()
    scaffold_project(folder)
    return folder


def test_open_in_new_window_starts_a_window_for_the_project(tray, tmp_path) -> None:
    project = _project(tmp_path, "alpha")
    assert tray._Api().open_in_new_window(str(project)) == {"ok": True}
    assert tray.spawned == [project]
    assert tray._load_recent()[0]["path"] == str(project)


def test_open_in_new_window_brings_forward_a_window_already_open(
    tray, tmp_path
) -> None:
    project = _project(tmp_path, "alpha")
    other = _Other()
    try:
        other.open(project)
        assert tray._Api().open_in_new_window(str(project)) == {"focused": True}
        _until(lambda: other.focused == 1)
        assert tray.spawned == []
    finally:
        other.close()


def test_open_in_new_window_of_this_windows_project_does_nothing(
    tray, tmp_path, monkeypatch
) -> None:
    project = _project(tmp_path, "alpha")
    monkeypatch.setattr(tray, "_current", project)
    assert tray._Api().open_in_new_window(str(project)) == {"focused": True}
    assert tray.spawned == []


def test_open_in_new_window_of_a_folder_gone_says_so(tray, tmp_path) -> None:
    result = tray._Api().open_in_new_window(str(tmp_path / "gone"))
    assert "not found" in result["error"]
    assert tray.spawned == []


def test_opening_here_a_project_open_elsewhere_brings_that_forward(
    tray, tmp_path, monkeypatch
) -> None:
    project = _project(tmp_path, "alpha")
    windows.listen(lambda: None)
    other = _Other()
    try:
        other.open(project)
        assert tray._launch_project(project) == {"focused": True}
        _until(lambda: other.focused == 1)
        assert tray._current is None  # nothing started here
    finally:
        other.close()


def test_recent_projects_say_which_this_window_shows(
    tray, tmp_path, monkeypatch
) -> None:
    alpha, beta = _project(tmp_path, "alpha"), _project(tmp_path, "beta")
    tray._save_recent(alpha)
    tray._save_recent(beta)
    monkeypatch.setattr(tray, "_current", alpha)
    here = {i["name"]: i["here"] for i in tray._Api().get_recent()}
    assert here == {"alpha": True, "beta": False}


def test_the_start_screen_offers_a_right_click_menu() -> None:
    from civex.desktop.tray import _WELCOME_HTML

    assert 'oncontextmenu="showCtx(event' in _WELCOME_HTML
    for label in ("Open", "Open in a new window", "Remove from list"):
        assert f">{label}</button>" in _WELCOME_HTML
    assert "open_in_new_window" in _WELCOME_HTML


# -- Updating with several windows open ---------------------------------------


def test_no_update_from_a_window_opened_from_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from civex.updates import why_not

    monkeypatch.setenv(windows.EXTRA_WINDOW_ENV, "1")
    assert "opened from another civex window" in why_not("app", from_app=True)


def test_no_update_while_other_windows_are_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from civex.updates import why_not

    monkeypatch.delenv(windows.EXTRA_WINDOW_ENV, raising=False)
    other = _Other()
    try:
        other.open(tmp_path)
        assert "other windows open" in why_not("desktop", from_app=True)
    finally:
        other.close()
    assert why_not("desktop", from_app=True) == ""
