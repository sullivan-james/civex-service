"""The desktop app's windows: one process per window, one window per project.

Each window is a process of its own (civex's settings and the current folder
belong to the process, so two projects can't share one). A window says which
project it shows with a small record in the per-user state folder, keyed by
the project's folder, holding the port and token of a tiny listener the window
runs (`Listener`). Opening a project that already has a window asks that window
to come forward instead of starting a second server on the same project.

A record is believed only when its listener answers with the record's token:
a window that crashed (or a pid reused since) leaves a record nobody answers
for, which is dropped when found. Nothing here imports pywebview.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from civex.processes import python_command

#: Set for a window opened from another one. It is not the launcher's own
#: window (`civex.updates.REQUEST_ENV` is taken out of its environment), so it
#: can't hand an update to the launcher; `civex.updates` says so plainly.
EXTRA_WINDOW_ENV = "CIVEX_EXTRA_WINDOW"
_ANSWER_SECONDS = 1.0


def windows_dir() -> Path:
    from civex.user_state import state_path

    return state_path().parent / "windows"


def project_key(path: Path | str) -> str:
    """One name per project folder, however it is spelt (case on Windows,
    `..`, a trailing slash, a link)."""
    try:
        resolved = str(Path(path).resolve())
    except OSError:
        resolved = os.path.abspath(path)
    return hashlib.sha256(os.path.normcase(resolved).encode("utf-8")).hexdigest()[:24]


def _record_file(path: Path | str) -> Path:
    return windows_dir() / f"{project_key(path)}.json"


@dataclass
class OpenWindow:
    """A window showing a project, as it said so."""

    pid: int
    project: str
    port: int
    token: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OpenWindow:
        return cls(
            pid=int(data["pid"]),
            project=str(data["project"]),
            port=int(data["port"]),
            token=str(data["token"]),
        )


# ── The listener each window runs ─────────────────────────────────────────────


class Listener:
    """Answers other windows on 127.0.0.1: `ping <token>` (are you there?) and
    `focus <token>` (come forward). Anything else, or another token, gets
    `no`."""

    def __init__(self, on_focus: Callable[[], None]) -> None:
        self.token = secrets.token_urlsafe(18)
        self._on_focus = on_focus
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self.port: int = self._sock.getsockname()[1]
        self._thread = threading.Thread(
            target=self._serve, name="civex-window-listener", daemon=True
        )
        self._thread.start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return  # closed
            with conn:
                try:
                    conn.settimeout(_ANSWER_SECONDS)
                    line = conn.recv(256).decode("utf-8", "replace").strip()
                    verb, _, token = line.partition(" ")
                    ok = verb in ("ping", "focus") and hmac.compare_digest(
                        token.encode(), self.token.encode()
                    )
                    conn.sendall(b"ok\n" if ok else b"no\n")
                except OSError:
                    continue
            if ok and verb == "focus":
                try:
                    self._on_focus()
                except Exception:
                    pass  # a window that can't come forward is still open

    def close(self) -> None:
        try:
            # Wakes the thread waiting in accept (closing alone doesn't on
            # Linux, and the socket would go on answering).
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass


_listener: Listener | None = None
_mine: set[str] = set()  # record files this process wrote


def listen(on_focus: Callable[[], None]) -> Listener:
    """Start this window's listener (once per process)."""
    global _listener
    if _listener is None:
        _listener = Listener(on_focus)
    return _listener


def _ask(record: OpenWindow, verb: str) -> bool:
    try:
        with socket.create_connection(
            ("127.0.0.1", record.port), timeout=_ANSWER_SECONDS
        ) as conn:
            conn.settimeout(_ANSWER_SECONDS)
            conn.sendall(f"{verb} {record.token}\n".encode())
            return conn.recv(16).startswith(b"ok")
    except OSError:
        return False


def _read(file: Path) -> OpenWindow | None:
    try:
        return OpenWindow.from_dict(json.loads(file.read_text("utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _drop(file: Path) -> None:
    try:
        file.unlink()
    except OSError:
        pass


def _is_mine(record: OpenWindow) -> bool:
    return (
        record.pid == os.getpid()
        and _listener is not None
        and record.token == _listener.token
    )


def _live(file: Path) -> OpenWindow | None:
    """The window a record names, if it answers; a record nobody answers for
    is dropped. This process's own record counts as live without asking."""
    record = _read(file)
    if record is None:
        return None
    if _is_mine(record) or _ask(record, "ping"):
        return record
    # Read again before dropping: the record may have just been replaced by
    # a window that is starting now.
    if _read(file) == record:
        _drop(file)
    return None


# ── What windows ask of each other ────────────────────────────────────────────


def open_elsewhere(path: Path | str) -> OpenWindow | None:
    """The other window showing this project, if one does (never this one)."""
    record = _live(_record_file(path))
    return None if record is None or _is_mine(record) else record


def bring_forward(record: OpenWindow) -> bool:
    """Ask another window to come forward. Whether it said it would."""
    _let_take_focus(record.pid)
    return _ask(record, "focus")


def focus_if_open(path: Path | str) -> bool:
    """Bring forward the window already showing this project; False when no
    other window shows it."""
    record = open_elsewhere(path)
    return record is not None and bring_forward(record)


def _let_take_focus(pid: int) -> None:
    """Windows and macOS keep a background process from putting itself in
    front; the process asking (in front, as someone just clicked in it) may
    let it."""
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.AllowSetForegroundWindow(pid)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            import AppKit  # type: ignore[import-not-found]

            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(
                pid
            )
            if app is not None:
                app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
    except Exception:
        pass


def claim(path: Path | str) -> OpenWindow | None:
    """Say this window shows the project. Returns the other window already
    showing it (and claims nothing) if there is one, else None. Before
    `listen` (no window yet) it claims nothing."""
    if _listener is None:
        return None
    file = _record_file(path)
    record = {
        "pid": os.getpid(),
        "project": str(path),
        "port": _listener.port,
        "token": _listener.token,
    }
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(f"{file.stem}.{os.getpid()}.tmp")
    for _ in range(2):
        temp.write_text(json.dumps(record), "utf-8")
        try:
            # Whole or not at all, and never over a record already there.
            os.link(temp, file)
        except FileExistsError:
            temp.unlink(missing_ok=True)
            other = _live(file)
            if other is not None and not _is_mine(other):
                return other
            if other is not None:  # already this window's
                return None
            continue  # the stale record is gone: try again
        except OSError:
            os.replace(temp, file)  # a file system without links
        else:
            temp.unlink(missing_ok=True)
        _mine.add(str(file))
        return None
    return None  # lost twice to a stale record: show it here anyway


def release(path: Path | str) -> None:
    """This window no longer shows the project."""
    file = _record_file(path)
    record = _read(file)
    if record is not None and _is_mine(record):
        _drop(file)
    _mine.discard(str(file))


def release_all() -> None:
    """At exit: every record this window wrote."""
    for name in list(_mine):
        file = Path(name)
        record = _read(file)
        if record is not None and _is_mine(record):
            _drop(file)
    _mine.clear()


def others() -> list[OpenWindow]:
    """The other windows open now (records nobody answers for are dropped)."""
    folder = windows_dir()
    if not folder.is_dir():
        return []
    found = []
    for file in sorted(folder.glob("*.json")):
        record = _live(file)
        if record is not None and not _is_mine(record):
            found.append(record)
    return found


# ── Opening a window ──────────────────────────────────────────────────────────


def spawn_command(
    project: Path | str,
    *,
    executable: str | None = None,
    frozen: bool | None = None,
    platform: str | None = None,
) -> list[str]:
    """How to start a window of its own for `project`: this process's own
    program, the way the launcher starts the app (`-m civex.desktop.tray`),
    with `--project`. On Windows the windowed `pythonw.exe` beside a console
    `python.exe` (`civex desktop` from a terminal), so no console opens. An
    old all-in-one (frozen) app is its own program and takes `--project`
    directly."""
    exe = Path(executable or sys.executable)
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    platform = platform or sys.platform
    if frozen:
        return [str(exe), "--project", str(project)]
    if platform == "win32" and exe.name.lower() == "python.exe":
        windowed = exe.with_name("pythonw.exe")
        if windowed.exists():
            exe = windowed
    return python_command(
        "-m", "civex.desktop.tray", "--project", str(project), executable=exe
    )


def spawn_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """The new window's environment: this one's, except that it is not the
    launcher's window (only that one may hand the launcher an update)."""
    from civex.updates import REQUEST_ENV

    env = dict(os.environ if base is None else base)
    env.pop(REQUEST_ENV, None)
    env[EXTRA_WINDOW_ENV] = "1"
    return env


def spawn(project: Path | str) -> None:
    """Open the project in a window of its own: a new process that outlives
    this one."""
    kwargs: dict[str, Any] = {
        "env": spawn_env(),
        "cwd": str(project),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
            | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        )
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(spawn_command(project), **kwargs)


# ── Where a window's web view keeps its data ──────────────────────────────────

_held_storage: Any = None  # the lock on this window's folder, held until exit


def storage_folder(base: Path, platform: str | None = None) -> Path:
    """The folder this window's web view keeps its data in (`base`, or beside
    it). WebView2 (Windows) is made for several processes sharing one folder
    with the same options: they then share one browser process. On macOS
    pywebview doesn't use the folder: every window keeps its data in the
    app's default WebKit store, which Apple doesn't document as safe or
    unsafe for two processes at once (not verified here).
    WebKitGTK says nothing about two processes sharing its folders (a cookie
    text file, SQLite databases), so on Linux each window open at once takes a
    folder of its own: `base`, else `base-2`, `base-3`... the first free one,
    held with a lock that ends with the process (a crash frees it)."""
    global _held_storage
    platform = platform or sys.platform
    if not platform.startswith("linux"):
        return base
    import fcntl

    for n in range(1, 64):
        folder = base if n == 1 else base.with_name(f"{base.name}-{n}")
        folder.mkdir(parents=True, exist_ok=True)
        handle = open(folder / ".in-use", "a")  # noqa: SIM115
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            continue
        _held_storage = handle
        return folder
    return base
