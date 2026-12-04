"""Desktop launcher: project picker welcome screen + per-project native window."""

from __future__ import annotations

import atexit
import contextlib
import html
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from civex.desktop import windows
from civex.project import scaffold_project

if TYPE_CHECKING:
    import uvicorn
    import webview

# Stored alongside other per-user config, outside any project directory.
_RECENT_FILE = Path.home() / ".config" / "civex" / "recent.json"
#: Set by the desktop launcher: the folder it keeps its logs in (in AppData on
#: Windows), so the app's log is beside the launcher's.
LOG_DIR_ENV = "CIVEX_LOG_DIR"


def _log_file() -> Path:
    folder = os.environ.get(LOG_DIR_ENV)
    base = Path(folder) if folder else Path.home() / ".config" / "civex"
    return base / "civex-desktop.log"


_LOG_FILE = _log_file()

# Set in main() before webview.start() so Api methods can reference it.
_window: "webview.Window | None" = None


def _setup_logging() -> None:
    """Log to the log file. Without a terminal (started by the launcher, or
    from a Start-menu or Dock icon) everything printed goes there too: on
    Windows the app has no console at all (it is a GUI script), so the
    server's own output would otherwise be lost."""
    _LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    log = open(_LOG_FILE, "a", buffering=1, encoding="utf-8")  # noqa: SIM115
    terminal = sys.stdout is not None and sys.stdout.isatty()
    if not terminal:
        sys.stdout = sys.stderr = log
    else:
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(AttributeError, ValueError):
                stream.reconfigure(errors="backslashreplace")  # type: ignore[union-attr]
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(log),
            *([logging.StreamHandler()] if terminal else []),
        ],
    )


_log = logging.getLogger("civex.desktop")


# ── Recent-projects list ──────────────────────────────────────────────────────


def _load_recent() -> list[dict]:
    try:
        items = json.loads(_RECENT_FILE.read_text())
        # Drop entries whose project directory no longer exists.
        return [i for i in items if (Path(i["path"]) / "_civex").exists()]
    except Exception:
        return []


def _save_recent(path: Path) -> None:
    items = _load_recent()
    entry = {"path": str(path), "name": path.name}
    items = [i for i in items if i["path"] != str(path)]  # deduplicate
    items.insert(0, entry)
    _write_atomic(_RECENT_FILE, json.dumps(items[:10], indent=2))


def _remove_from_recent(path_str: str) -> None:
    items = _load_recent()
    _write_atomic(
        _RECENT_FILE, json.dumps([i for i in items if i["path"] != path_str], indent=2)
    )


def _write_atomic(file: Path, text: str) -> None:
    """Whole or not at all: several windows (processes) write these files, and
    one must never read another's half-written file."""
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(f"{file.name}.{os.getpid()}.tmp")
    temp.write_text(text, "utf-8")
    os.replace(temp, file)


# ── Project initialisation ────────────────────────────────────────────────────


def _init_project(path: Path) -> None:
    """Create a _civex/ directory inside path, initialising the SQLite DB."""
    try:
        scaffold_project(path)
    except FileExistsError:
        pass  # already initialised — open it as-is


def _resolve_data_dir() -> Path:
    """Directory to reveal for 'open data folder' — the SQLite file's folder if
    local, otherwise the project's _civex/ directory (config, objects, logs)."""
    from civex.config import load_config

    config = load_config()
    prefix = "sqlite:///"
    if config.db.url.startswith(prefix):
        db_path = Path(config.db.url[len(prefix) :])
        if not db_path.is_absolute():
            db_path = config.project_root / db_path
        return db_path.parent
    return config.civex_dir


def _reveal_in_file_manager(path: Path) -> None:
    path = path.resolve()
    if not path.exists():
        raise FileNotFoundError(f"Directory not found: {path}")
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=True)
    else:
        subprocess.run(["xdg-open", str(path)], check=True)


# ── Server ────────────────────────────────────────────────────────────────────


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _ProjectServer:
    """The one server the window shows a project from. Opening another project
    (or going back to the start screen) stops it first: two servers in one
    process share the background workers and the current folder, so the one
    left behind would carry on against the wrong project."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._server: "uvicorn.Server | None" = None
        self._thread: threading.Thread | None = None

    def start(self, port: int, errors: list[str]) -> threading.Thread:
        """Serve the project in the current folder on `port`. A factory, so
        each project's app is made with its own settings (its log file)."""
        import uvicorn

        config = uvicorn.Config(
            "civex.server.app:create_app",
            factory=True,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            # The window has moved on; don't wait on a page's open requests.
            timeout_graceful_shutdown=3,
        )
        server = uvicorn.Server(config)
        thread = threading.Thread(
            target=_serve, args=(server, port, errors), daemon=True, name="civex-server"
        )
        with self._lock:
            self._server, self._thread = server, thread
        thread.start()
        return thread

    def running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def stop(self, timeout: float = 15.0) -> None:
        """Stop the server, if one runs, and wait for it (its lifespan stops
        the background workers)."""
        with self._lock:
            server, thread = self._server, self._thread
            self._server = self._thread = None
        if server is None or thread is None:
            return
        server.should_exit = True
        thread.join(timeout)
        if thread.is_alive():
            _log.warning("The previous project's server is still stopping")


_server = _ProjectServer()
#: One project change at a time (a quick second click waits for the first).
_switching = threading.Lock()


def _serve(server: "uvicorn.Server", port: int, errors: list[str]) -> None:
    import asyncio

    # On Windows the default ProactorEventLoop must be set explicitly in a
    # non-main thread; without this the server can silently fail.
    if sys.platform == "win32":
        asyncio.set_event_loop(asyncio.ProactorEventLoop())
    _log.info("Starting uvicorn on port %d", port)
    try:
        server.run()
    except BaseException as exc:  # SystemExit too: it would end only this thread
        _log.exception("Server failed on port %d", port)
        errors.append(str(exc) or type(exc).__name__)
        return
    if not server.started:
        errors.append("The server stopped while starting.")


def _preload_server() -> None:
    """Load what the server is made of while the welcome screen waits for a
    click, so a project opens in a fraction of a second instead of two (the
    imports are nearly all of it). Not `civex.server.app` itself: making the
    app reads the project's settings from the current folder, and no project
    is chosen yet. Best-effort: anything that fails here fails again, and is
    reported, when the server starts."""

    def load() -> None:
        import importlib
        import pkgutil

        try:
            import uvicorn  # noqa: F401

            import civex.server.routers as routers

            for module in pkgutil.iter_modules(routers.__path__):
                importlib.import_module(f"{routers.__name__}.{module.name}")
        except Exception:
            _log.debug("Preloading the server failed", exc_info=True)

    threading.Thread(target=load, name="civex-preload", daemon=True).start()


def _wait_for_server(
    url: str, timeout: float = 30.0, running: threading.Thread | None = None
) -> bool:
    """Whether the server at `url` answers within `timeout`; False at once
    when its thread (`running`) has ended."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if running is not None and not running.is_alive():
            return False
        try:
            urllib.request.urlopen(f"{url}/health", timeout=1)
            return True
        except Exception:
            time.sleep(0.1)
    return False


# ── Window size ───────────────────────────────────────────────────────────────

_WINDOW_FILE = _RECENT_FILE.parent / "window.json"
#: What a project window would like, on a screen with room for it.
_WANT = (1280, 860)
#: At or below this (points: what macOS calls "looks like"), a project window
#: opens filling the screen: a 13-inch laptop has no room to spare around one.
_SMALL_SCREEN = (1440, 900)


#: How far each further window sits from the one before (down and right).
_CASCADE = 32


def window_place(
    screen: tuple[int, int, int, int] | None, saved: dict | None, others: int = 0
) -> tuple[str, int, int, int, int]:
    """Where a project window opens, as ("maximize", ...) or ("place", x, y,
    width, height). `screen` is (x, y, width, height) of the screen it is on;
    `saved` what it was when last closed; `others` how many other windows are
    open (each further one sits a little lower and to the right, so it doesn't
    hide the last exactly). The size it was left at wins, kept within the
    screen; else it fills a small screen, or sits centred at a comfortable
    size on a larger one."""
    first = _first_window_place(screen, saved)
    if not others:
        return first
    if screen is None:
        return ("place", _CASCADE * others, _CASCADE * others, *_WANT)
    sx, sy, sw, sh = screen
    how, x, y, w, h = first
    if how == "maximize":
        # The first window fills the screen: a further one is a little
        # smaller, so the cascade shows.
        w = min(sw, max(640, min(_WANT[0], sw - _CASCADE * 4)))
        h = min(sh, max(480, min(_WANT[1], sh - _CASCADE * 4)))
        x, y = sx, sy
    step = _CASCADE * others
    x = max(sx, min(x + step, sx + sw - w))
    y = max(sy, min(y + step, sy + sh - h))
    return ("place", x, y, w, h)


def _first_window_place(
    screen: tuple[int, int, int, int] | None, saved: dict | None
) -> tuple[str, int, int, int, int]:
    if screen is None:
        return ("place", 0, 0, *_WANT)
    sx, sy, sw, sh = screen
    if saved:
        if saved.get("maximized"):
            return ("maximize", sx, sy, sw, sh)
        try:
            w = max(640, min(int(saved["width"]), sw))
            h = max(480, min(int(saved["height"]), sh))
            x = min(max(int(saved["x"]), sx), sx + sw - w)
            y = min(max(int(saved["y"]), sy), sy + sh - h)
            return ("place", x, y, w, h)
        except (KeyError, TypeError, ValueError):
            pass
    if sw <= _SMALL_SCREEN[0] or sh <= _SMALL_SCREEN[1]:
        return ("maximize", sx, sy, sw, sh)
    w, h = min(_WANT[0], sw), min(_WANT[1], sh)
    return ("place", sx + (sw - w) // 2, sy + (sh - h) // 2, w, h)


def _screen() -> tuple[int, int, int, int] | None:
    import webview

    try:
        first = webview.screens[0]
    except Exception:  # no display information: let the window be
        return None
    return (
        int(getattr(first, "x", 0)),
        int(getattr(first, "y", 0)),
        int(first.width),
        int(first.height),
    )


def _read_window() -> dict | None:
    try:
        data = json.loads(_WINDOW_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


_remembering: set[int] = set()


def _remember_window(window: "webview.Window") -> None:
    """Keep the project window's size and place as it changes, to open it the
    same way next time (once per window, however many projects it opens)."""
    if id(window) in _remembering:
        return
    _remembering.add(id(window))
    state = dict(_read_window() or {})

    def save(**changes: object) -> None:
        state.update(changes)
        try:
            _write_atomic(_WINDOW_FILE, json.dumps(state))
        except OSError:
            pass

    window.events.resized += lambda width, height: save(
        width=width, height=height, maximized=False
    )
    window.events.moved += lambda x, y: save(x=x, y=y)
    window.events.maximized += lambda: save(maximized=True)
    window.events.restored += lambda: save(maximized=False)


_placed: set[int] = set()


def _place_project_window(window: "webview.Window") -> None:
    """Size and place the window for a project, the first time it shows one
    (a window moving on to another project stays where it was put)."""
    if id(window) in _placed:
        return
    _placed.add(id(window))
    how, x, y, w, h = window_place(_screen(), _read_window(), len(windows.others()))
    if how == "maximize":
        window.maximize()
    else:
        window.resize(w, h)
        window.move(x, y)
    _remember_window(window)


def _message_page(text: str) -> str:
    """A plain page saying what the window is doing (between projects)."""
    return (
        "<body style='font-family:sans-serif;background:#f6f8fa;color:#656d76;"
        "height:100vh;margin:0;display:flex;align-items:center;"
        "justify-content:center;font-size:13px'>"
        f"{html.escape(text)}</body>"
    )


def _error_page(detail: str, health_url: str | None = None) -> str:
    """`health_url`: the app's Health page, when a server is up to show it."""
    health = (
        f"<p style='margin-top:1rem;font-size:13px'><a href='{html.escape(health_url)}'>"
        "Open Health to check and repair this project</a></p>"
        if health_url
        else ""
    )
    return (
        "<body style='font-family:sans-serif;padding:2rem;color:#d1242f'>"
        "<h2>civex couldn't open this project</h2>"
        f"<pre style='white-space:pre-wrap;font-size:13px'>{html.escape(detail)}</pre>"
        "<p style='margin-top:1rem;color:#57606a;font-size:13px'>"
        f"Details are in {html.escape(str(_LOG_FILE))}. Running "
        "<code>civex doctor</code> in the project folder says what to fix "
        "(<code>civex doctor --repair</code> repairs the database).</p>"
        f"{health}"
        "<p style='margin-top:1.5rem'><button style='font:inherit;padding:6px 14px'"
        " onclick='window.pywebview.api.show_start()'>Back to the start screen"
        "</button></p></body>"
    )


def _upgrade_page(step: int, total: int, description: str, elapsed: float) -> str:
    """The page shown while a project's database is upgraded (can take many
    minutes on a large one). The clock runs in the page, so it keeps ticking
    between steps."""
    if step == 0:
        headline = html.escape(description)
    else:
        headline = (
            "Upgrading this project for the new version of civex "
            f"&mdash; step {step} of {total}: {html.escape(description)}"
        )
    return (
        "<body style='font-family:sans-serif;background:#f6f8fa;color:#24292f;"
        "height:100vh;margin:0;display:flex;align-items:center;"
        "justify-content:center'><div style='max-width:34rem;padding:2rem'>"
        f"<h2 style='margin-top:0'>{headline}</h2>"
        "<p>Large projects can take several minutes. Please keep civex open.</p>"
        "<p style='font-size:20px'>Elapsed: <span id=t></span></p>"
        "<p style='color:#57606a;font-size:13px'>This is safe: nothing is lost "
        "if it takes a while, and your data is not changed until each step "
        "completes.</p>"
        f"<script>var s=Date.now()-{int(elapsed * 1000)};function f(){{"
        "var n=Math.floor((Date.now()-s)/1000);"
        "document.getElementById('t').textContent="
        "Math.floor(n/60)+':'+String(n%60).padStart(2,'0')}"
        "f();setInterval(f,1000)</script></div></body>"
    )


def _upgrade_before_serving(window, path: Path) -> str | None:
    """Upgrade the project's database, if it needs it, with a progress page in
    `window`. Returns the error text when the upgrade failed, else None. Done
    here, before the server starts, so `_wait_for_server`'s 30 s allowance is
    not spent on it; the server's own startup upgrade is then a no-op."""
    try:
        from civex.config import DBLimits, PartitionLayout, load_config
        from civex.context import _get_engine
        from civex.db.migrate import ensure_schema_current, pending_migrations

        db = load_config().db
        engine = _get_engine(db.url, DBLimits.for_config(db).client_check_interval)
        if not pending_migrations(engine):
            return None
    except Exception:
        # No project, or a database that is down: the server reports that.
        _log.debug("Checking for pending migrations failed", exc_info=True)
        return None

    started = time.monotonic()

    def progress(step: int, total: int, description: str) -> None:
        window.load_html(
            _upgrade_page(step, total, description, time.monotonic() - started)
        )

    try:
        ensure_schema_current(engine, PartitionLayout.for_config(db), progress=progress)
    except Exception as exc:
        _log.exception("Upgrading the project database failed")
        return str(exc) or type(exc).__name__
    return None


#: The project this window shows (or is opening), None on the start screen.
_current: Path | None = None


def _launch_project(path: Path) -> dict:
    """Start the server for path and navigate the window to it (stopping the
    one for the project open now, if any). A project another window already
    shows is not opened twice: that window comes forward instead."""
    global _current
    other = windows.claim(path)
    if other is not None and windows.bring_forward(other):
        return {"focused": True}
    _save_recent(path)
    previous, _current = _current, path
    if previous is not None and windows.project_key(previous) != windows.project_key(
        path
    ):
        windows.release(previous)

    def _switch() -> None:
        assert _window is not None
        with _switching:
            if _server.running():
                _window.load_html(_message_page(f"Opening {path.name}…"))
                _server.stop()
            os.chdir(path)
            port = _free_port()
            url = f"http://127.0.0.1:{port}"
            failure = _upgrade_before_serving(_window, path)
            errors: list[str] = []
            if failure is not None:
                # The server still starts without a current database (the
                # Health page is reachable then), so offer the page.
                _window.load_html(_error_page(failure))
                thread = _server.start(port, errors)
                if _wait_for_server(url, timeout=10.0, running=thread):
                    if _window is not None:
                        _window.load_html(_error_page(failure, f"{url}/health"))
                return
            thread = _server.start(port, errors)
            if _wait_for_server(url, running=thread):
                _place_project_window(_window)
                _window.load_url(url)
            else:
                detail = (
                    errors[0] if errors else "The server did not respond within 30 s."
                )
                _window.load_html(_error_page(detail))

    threading.Thread(target=_switch, daemon=True).start()
    return {"ok": True}


def _show_start() -> None:
    """Back to the start screen: the window shows it at once and the
    project's server stops behind it."""
    global _current
    assert _window is not None
    _window.load_html(_WELCOME_HTML)
    if _current is not None:
        windows.release(_current)
        _current = None

    def _stop() -> None:
        with _switching:
            _server.stop()

    threading.Thread(target=_stop, daemon=True).start()


def _open_in_new_window(path: Path) -> dict:
    if _current is not None and windows.project_key(_current) == windows.project_key(
        path
    ):
        return {"focused": True}  # this very window shows it
    if windows.focus_if_open(path):
        return {"focused": True}
    _save_recent(path)
    try:
        windows.spawn(path)
    except OSError as exc:
        _log.exception("Opening a new window failed")
        return {"error": f"civex couldn't open a new window: {exc}"}
    return {"ok": True}


_minimized = False


def _note_minimized(value: bool) -> None:
    global _minimized
    _minimized = value


def _bring_forward() -> None:
    """Another window asked this one to come forward (its project was asked
    for there)."""
    window = _window
    if window is None:
        return
    # GTK's restore also raises the window and leaves it maximized if it was;
    # elsewhere restore un-maximizes, so only a minimized window gets it.
    if _minimized or sys.platform.startswith("linux"):
        window.restore()
    window.show()
    window.on_top = True
    window.on_top = False


# ── JS bridge ─────────────────────────────────────────────────────────────────


class _Api:
    def get_recent(self) -> list[dict]:
        """The recent projects; `here` marks the one this window shows."""
        here = windows.project_key(_current) if _current is not None else None
        return [
            {**item, "here": windows.project_key(item["path"]) == here}
            for item in _load_recent()
        ]

    def open_project(self) -> dict | None:
        import webview

        assert _window is not None
        result = _window.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
        if not result:
            return None
        path = Path(result[0])
        if not (path / "_civex").exists():
            return {
                "error": f"'{path.name}' is not a civex project — use Create project to initialise it."
            }
        return _launch_project(path)

    def create_project(self) -> dict | None:
        import webview

        assert _window is not None
        result = _window.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
        if not result:
            return None
        _init_project(Path(result[0]))
        return _launch_project(Path(result[0]))

    def open_recent(self, path_str: str) -> dict:
        path = Path(path_str)
        if not path.exists() or not (path / "_civex").exists():
            _remove_from_recent(path_str)
            return {"error": f"Project not found: {path_str}"}
        return _launch_project(path)

    def open_in_new_window(self, path_str: str) -> dict:
        """Open a project in a window of its own (a process of its own), or
        bring forward the window already showing it."""
        path = Path(path_str)
        if not (path / "_civex").exists():
            _remove_from_recent(path_str)
            return {"error": f"Project not found: {path_str}"}
        return _open_in_new_window(path)

    def open_project_in_new_window(self) -> dict | None:
        """Choose a project folder and open it in a window of its own."""
        import webview

        assert _window is not None
        result = _window.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
        if not result:
            return None
        path = Path(result[0])
        if not (path / "_civex").exists():
            return {
                "error": f"'{path.name}' is not a civex project — use Create project to initialise it."
            }
        return _open_in_new_window(path)

    def show_start(self) -> dict:
        """The start screen (open, create, recent projects), from a project."""
        _show_start()
        return {"ok": True}

    def remove_recent(self, path_str: str) -> dict:
        _remove_from_recent(path_str)
        return {"ok": True}

    def browse_folder(self) -> dict:
        """Open a native folder picker and return the selected path (forward slashes)."""
        import webview

        assert _window is not None
        result = _window.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
        if not result:
            return {"path": None}
        return {"path": str(result[0]).replace("\\", "/")}

    def open_data_dir(self) -> dict:
        """Reveal the current project's database directory in Explorer/Finder/the file manager."""
        try:
            _reveal_in_file_manager(_resolve_data_dir())
            return {"ok": True}
        except Exception as e:
            _log.exception("Failed to open data directory")
            return {"error": str(e)}


# ── Welcome screen HTML ───────────────────────────────────────────────────────

_WELCOME_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>civex</title>
<style>
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    background: #f6f8fa;
    color: #1f2328;
    height: 100vh;
    display: flex;
    align-items: center;
    justify-content: center;
    -webkit-user-select: none;
    user-select: none;
  }

  .wrap {
    width: 100%;
    max-width: 600px;
    padding: 0 32px;
  }

  /* ── Header ── */
  .header { text-align: center; margin-bottom: 36px; }

  .logo { width: 52px; height: 52px; margin: 0 auto 14px; }
  .logo svg { display: block; }

  h1 { font-size: 26px; font-weight: 700; letter-spacing: -0.5px; }

  .tagline { margin-top: 5px; font-size: 13px; color: #656d76; }

  /* ── Action buttons ── */
  .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 32px; }

  .action-btn {
    padding: 16px 18px;
    border-radius: 8px;
    border: 1px solid #d0d7de;
    background: white;
    cursor: pointer;
    text-align: left;
    font-family: inherit;
    transition: border-color .15s, background .15s, box-shadow .15s;
  }

  .action-btn:hover {
    border-color: #0969da;
    background: #f0f6ff;
    box-shadow: 0 0 0 3px rgba(9,105,218,.12);
  }

  .action-btn:active { background: #dbe9ff; }

  .action-btn:disabled { opacity: .5; cursor: not-allowed; }

  .btn-icon { font-size: 20px; margin-bottom: 8px; display: block; }
  .btn-label { font-size: 13px; font-weight: 600; color: #1f2328; display: block; }
  .btn-desc  { font-size: 11px; color: #656d76; margin-top: 2px; display: block; }

  /* ── Error banner ── */
  .error-banner {
    background: #ffebe9; border: 1px solid #ffcecb; border-radius: 6px;
    padding: 10px 14px; font-size: 12px; color: #d1242f;
    margin-bottom: 12px; display: none;
  }
  .error-banner.show { display: block; }

  /* ── Recent projects ── */
  .recent-label {
    font-size: 11px; font-weight: 600; text-transform: uppercase;
    letter-spacing: .6px; color: #656d76; margin-bottom: 8px;
  }

  .recent-list {
    border: 1px solid #d0d7de; border-radius: 8px;
    background: white; overflow: hidden;
  }

  .recent-item {
    display: flex; align-items: center;
    padding: 11px 14px;
    border-bottom: 1px solid #f0f2f4;
    cursor: pointer;
    transition: background .1s;
  }
  .recent-item:last-child { border-bottom: none; }
  .recent-item:hover { background: #f6f8fa; }
  .recent-item:hover .rm { opacity: 1; }

  .ri-icon { font-size: 15px; margin-right: 11px; flex-shrink: 0; color: #656d76; }

  .ri-info { flex: 1; min-width: 0; }
  .ri-name {
    font-size: 13px; font-weight: 600; color: #1f2328;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .ri-path {
    font-size: 11px; color: #818b98; margin-top: 1px;
    font-family: "SFMono-Regular", Consolas, monospace;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }

  .rm {
    opacity: 0; background: none; border: none; cursor: pointer;
    padding: 3px 7px; color: #818b98; font-size: 15px; border-radius: 4px;
    flex-shrink: 0; font-family: inherit; line-height: 1;
    transition: opacity .1s, color .1s, background .1s;
  }
  .rm:hover { color: #d1242f; background: #ffebe9; }

  .empty {
    padding: 22px 14px; text-align: center;
    font-size: 12px; color: #818b98; font-style: italic;
  }

  /* ── Loading overlay ── */
  .loading {
    position: fixed; inset: 0;
    background: rgba(246,248,250,.93);
    display: none; flex-direction: column;
    align-items: center; justify-content: center; gap: 14px;
  }
  .loading.show { display: flex; }

  .spinner {
    width: 28px; height: 28px;
    border: 3px solid #d0d7de; border-top-color: #0969da;
    border-radius: 50%;
    animation: spin .7s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  .loading-msg { font-size: 13px; color: #656d76; }

  /* ── Right-click menu on a recent project ── */
  .ctx {
    position: fixed; z-index: 10; display: none; min-width: 190px;
    background: white; border: 1px solid #d0d7de; border-radius: 6px;
    box-shadow: 0 8px 24px rgba(140,149,159,.2); padding: 4px 0;
  }
  .ctx.show { display: block; }
  .ctx button {
    display: block; width: 100%; text-align: left; border: none;
    background: none; padding: 6px 14px; font: inherit; font-size: 13px;
    color: #1f2328; cursor: pointer;
  }
  .ctx button:hover, .ctx button:focus { background: #f0f6ff; outline: none; }
  .ctx button.danger { color: #d1242f; }
  .ctx hr { border: none; border-top: 1px solid #f0f2f4; margin: 4px 0; }
</style>
</head>
<body>

<div class="wrap">
  <div class="header">
    <div class="logo"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0.0 0.0 512.0 512.0" width="52" height="52" aria-hidden="true"><rect width="512" height="512" rx="113" fill="#14202B"/><g transform="translate(111.9 96.0) scale(3.2000)"><path d="M74.04 25.96A34 34 0 1 0 74.04 74.04" fill="none" stroke="#F5F5F0" stroke-width="16" stroke-linecap="round"/><circle cx="50" cy="50" r="10" fill="#1F8A70"/></g></svg></div>
    <h1>civex</h1>
    <p class="tagline">Research data management</p>
  </div>

  <div id="err" class="error-banner"></div>

  <div class="actions">
    <button class="action-btn" id="btn-open" onclick="doOpen()">
      <span class="btn-icon">📂</span>
      <span class="btn-label">Open project</span>
      <span class="btn-desc">Select an existing civex project folder</span>
    </button>
    <button class="action-btn" id="btn-create" onclick="doCreate()">
      <span class="btn-icon">✦</span>
      <span class="btn-label">Create project</span>
      <span class="btn-desc">Initialise a new civex project in a folder</span>
    </button>
  </div>

  <p class="recent-label">Recent</p>
  <div class="recent-list" id="recent"></div>
</div>

<div class="ctx" id="ctx" role="menu">
  <button role="menuitem" onclick="ctxDo('open')">Open</button>
  <button role="menuitem" onclick="ctxDo('window')">Open in a new window</button>
  <hr>
  <button role="menuitem" class="danger" onclick="ctxDo('remove')">Remove from list</button>
</div>

<div class="loading" id="loading">
  <div class="spinner"></div>
  <p class="loading-msg" id="loading-msg">Opening project…</p>
</div>

<script>
  function esc(s) {
    return String(s)
      .replace(/&/g,'&amp;').replace(/</g,'&lt;')
      .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }

  function showErr(msg, duration) {
    const el = document.getElementById('err');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove('show'), duration || 6000);
  }

  function showLoading(msg) {
    document.getElementById('loading-msg').textContent = msg || 'Opening project…';
    document.getElementById('loading').classList.add('show');
  }

  function setBusy(on) {
    ['btn-open','btn-create'].forEach(id => {
      document.getElementById(id).disabled = on;
    });
  }

  function renderRecent(items) {
    const el = document.getElementById('recent');
    if (!items || !items.length) {
      el.innerHTML = '<div class="empty">No recent projects</div>';
      return;
    }
    el.innerHTML = items.map(item => `
      <div class="recent-item" data-path="${esc(item.path)}" onclick="doOpenRecent(this.dataset.path)"
        oncontextmenu="showCtx(event,this.dataset.path)">
        <span class="ri-icon">⬡</span>
        <div class="ri-info">
          <div class="ri-name">${esc(item.name)}</div>
          <div class="ri-path">${esc(item.path)}</div>
        </div>
        <button class="rm" title="Remove from list"
          data-path="${esc(item.path)}"
          onclick="doRemove(event,this.dataset.path)">×</button>
      </div>`).join('');
  }

  async function loadRecent() {
    renderRecent(await window.pywebview.api.get_recent());
  }

  async function doOpen() {
    setBusy(true);
    const r = await window.pywebview.api.open_project();
    if (!r) { setBusy(false); return; }
    if (r.error) { showErr(r.error); setBusy(false); return; }
    if (r.focused) { setBusy(false); return; }
    showLoading('Opening project…');
  }

  async function doCreate() {
    setBusy(true);
    const r = await window.pywebview.api.create_project();
    if (!r) { setBusy(false); return; }
    if (r.error) { showErr(r.error); setBusy(false); return; }
    showLoading('Creating project…');
  }

  async function doOpenRecent(pathStr) {
    const r = await window.pywebview.api.open_recent(pathStr);
    if (!r) return;
    if (r.error) { showErr(r.error); loadRecent(); return; }
    if (r.focused) return;  // already open in another window: it came forward
    showLoading('Opening project…');
  }

  async function doOpenInNewWindow(pathStr) {
    const r = await window.pywebview.api.open_in_new_window(pathStr);
    if (r && r.error) { showErr(r.error); }
    loadRecent();
  }

  let ctxPath = null;
  function showCtx(e, pathStr) {
    e.preventDefault();
    ctxPath = pathStr;
    const m = document.getElementById('ctx');
    m.classList.add('show');
    const x = Math.min(e.clientX, window.innerWidth - m.offsetWidth - 4);
    const y = Math.min(e.clientY, window.innerHeight - m.offsetHeight - 4);
    m.style.left = x + 'px';
    m.style.top = y + 'px';
    m.querySelector('button').focus();
  }
  function hideCtx() { document.getElementById('ctx').classList.remove('show'); }
  function ctxDo(what) {
    const p = ctxPath;
    hideCtx();
    if (p === null) return;
    if (what === 'open') doOpenRecent(p);
    else if (what === 'window') doOpenInNewWindow(p);
    else if (what === 'remove') window.pywebview.api.remove_recent(p).then(loadRecent);
  }
  document.addEventListener('click', e => {
    if (!document.getElementById('ctx').contains(e.target)) hideCtx();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hideCtx(); });
  window.addEventListener('blur', hideCtx);

  async function doRemove(e, pathStr) {
    e.stopPropagation();
    await window.pywebview.api.remove_recent(pathStr);
    loadRecent();
  }

  window.addEventListener('pywebviewready', loadRecent);
</script>
</body>
</html>"""


# ── Entry point ───────────────────────────────────────────────────────────────


def _project_arg(argv: list[str]) -> Path | None:
    """`--project PATH`: the project to open at once, as the launcher passes
    it after an update; None when absent or no longer a project."""
    if "--project" not in argv:
        return None
    i = argv.index("--project")
    if i + 1 >= len(argv):
        return None
    path = Path(argv[i + 1])
    return path if (path / "_civex").exists() else None


def _storage_dir() -> str:
    """Where the app's window keeps what its pages store: in the launcher's
    folder when the launcher started it (beside `logs`), else beside the
    recent-projects list. Several windows open at once share it where the web
    view allows that (`windows.storage_folder`)."""
    logs = os.environ.get(LOG_DIR_ENV)
    base = (Path(logs).parent if logs else _RECENT_FILE.parent) / "webview"
    folder = windows.storage_folder(base)
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder)


def main() -> None:
    global _window
    import webview

    from civex.updates import on_quit_for_update

    _setup_logging()
    _log.info("civex desktop starting (log: %s)", _LOG_FILE)
    project = _project_arg(sys.argv[1:])
    if project is not None and (other := windows.open_elsewhere(project)):
        # Already open in a window: that one comes forward, no second server.
        windows.bring_forward(other)
        _log.info("%s is open in another window: brought it forward", project)
        return
    windows.listen(_bring_forward)
    atexit.register(windows.release_all)

    # Off by default in pywebview: every download (a file, a zip, a dump) was
    # silently cancelled. On, each one opens the OS's own Save dialog.
    webview.settings["ALLOW_DOWNLOADS"] = True

    api = _Api()
    _window = webview.create_window(
        "civex",
        html=_WELCOME_HTML,
        js_api=api,
        width=680,
        height=580,
        min_size=(560, 480),
        resizable=True,
    )
    _window.events.minimized += lambda: _note_minimized(True)
    _window.events.restored += lambda: _note_minimized(False)
    _window.events.maximized += lambda: _note_minimized(False)
    # Updating from the app (civex.updates): close, and the launcher that
    # started this app updates it and starts it again.
    on_quit_for_update(lambda: _window.destroy() if _window else None)
    # Servers stopped so this app could update start again now, whether or not
    # the update worked (the launcher that updated it can't: it predates them).
    from civex import running

    for record in running.start_remembered():
        _log.info("Started again after an update: %s", record.describe())
    # Not private: what the pages keep (pins, recent items, choices such as
    # dismissing a notice or including pre-releases) lasts from one opening
    # of the app to the next, in a folder of the app's own.
    storage = _storage_dir()
    if project is not None:
        webview.start(
            lambda: _launch_project(project),
            private_mode=False,
            storage_path=storage,
        )
    else:
        _preload_server()
        webview.start(private_mode=False, storage_path=storage)


if __name__ == "__main__":
    main()
