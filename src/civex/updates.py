"""Updating civex itself: what is available, how this copy was installed, and
how to update it -- the one rule behind `civex update`, `/api/update` and the
app's Updates page.

An install is never replaced while civex is running from it: on Windows a
running program can't be overwritten, and anywhere a half-replaced package
can't be trusted. So an update from the app happens *after* civex exits:

- The desktop app is started by the civex launcher, which waits for it. The
  app writes a request to the file named by ``REQUEST_ENV`` and closes; the
  launcher upgrades with its own uv and starts it again.
- ``civex serve`` hands over to ``_update_helper.py`` (stdlib only, copied out
  of the package it is about to replace), which waits for the server to stop,
  runs the same upgrade ``civex update`` would, and starts it again.

Either way the outcome is written to ``result_path()`` and reported by the next
``check``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import Any

from civex import __version__
from civex.processes import find_program, program, python_command

_PYPI_URL = "https://pypi.org/pypi/civex/json"

#: Set by the desktop launcher for the app it starts: where to ask for an update.
REQUEST_ENV = "CIVEX_UPDATE_REQUEST"
#: The Python the desktop app's civex is installed onto (the launcher's
#: PYTHON; the launcher never imports civex, so both carry it). Pinned so uv
#: never installs onto a Python newer than the dependencies' wheels.
APP_PYTHON = "3.13"
#: Set by `civex serve`: its own arguments, so it can be started again.
SERVE_ARGS_ENV = "CIVEX_SERVE_ARGS"


# -- What is available -------------------------------------------------------


def latest_version(pre: bool = False, timeout: float = 10.0) -> str:
    """Latest civex version published on PyPI: the latest stable one, or with
    `pre` the newest of all, release candidates and betas included."""
    from civex.tls import ssl_context

    with urllib.request.urlopen(  # noqa: S310
        _PYPI_URL, timeout=timeout, context=ssl_context()
    ) as resp:
        data = json.load(resp)
    if not pre:
        return data["info"]["version"]
    return newest_release(data["releases"]) or data["info"]["version"]


def newest_release(releases: dict[str, list[dict]]) -> str | None:
    """The highest version in PyPI's `releases` that has files and isn't
    wholly yanked; pre-releases count."""
    from packaging.version import InvalidVersion, Version

    found: list[Version] = []
    for number, files in releases.items():
        if not files or all(f.get("yanked") for f in files):
            continue
        try:
            found.append(Version(number))
        except InvalidVersion:
            continue
    return str(max(found)) if found else None


def is_prerelease(version: str) -> bool:
    from packaging.version import InvalidVersion, Version

    try:
        return Version(version).is_prerelease
    except InvalidVersion:
        return False


# -- How this copy was installed ---------------------------------------------


def app_home() -> Path:
    """The desktop app's own folder, by the launcher's rule
    (`desktop-launcher/civex_launcher.py` `app_home`, which can't import civex;
    `tests/test_desktop_launcher.py` holds the two together)."""
    if override := os.environ.get("CIVEX_APP_HOME"):
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "civex" / "app"


def _is_app_copy() -> bool:
    """This civex is the one the desktop app installed (in its own folder),
    however it was started: by the app, or as the `civex` command it can put
    on PATH."""
    try:
        return Path(sys.prefix).resolve() == (app_home() / "tools" / "civex").resolve()
    except OSError:
        return False


def _app_uv_candidates() -> list[Path]:
    """Where the desktop app's own uv may be: where its launcher last said it
    is, else the app's standard install folder (PyInstaller puts it in
    `_internal\\uv` on Windows and `Contents/Frameworks/uv` in the macOS app)."""
    out: list[Path] = []
    try:
        recorded = json.loads((app_home() / "launcher.json").read_text("utf-8"))
        if isinstance(recorded, dict) and recorded.get("uv"):
            out.append(Path(str(recorded["uv"])))
    except (OSError, ValueError):
        pass
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        out.append(local / "Programs" / "civex" / "_internal" / "uv" / "uv.exe")
    elif sys.platform == "darwin":
        for apps in (Path("/Applications"), Path.home() / "Applications"):
            out.append(apps / "civex.app" / "Contents" / "Frameworks" / "uv" / "uv")
    return out


def app_uv() -> Path | None:
    """The uv that updates the desktop app's copy: the one the app gave civex
    (`CIVEX_UV_BIN`, set when the app starts it), the app's own, or any uv on
    PATH (it is told the app's folders, so any uv updates the right copy)."""
    if given := os.environ.get("CIVEX_UV_BIN"):
        return Path(given)
    for candidate in _app_uv_candidates():
        if candidate.is_file():
            return candidate
    found = find_program("uv")
    return Path(found) if found else None


def app_uv_env() -> dict[str, str]:
    """The environment uv updates the desktop app's copy with: the launcher's
    own folders (`civex_launcher.environment`), so it finds that copy and uses
    the Python and cache the app already has."""
    home = app_home()
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "CONDA_PREFIX")
    }
    env.update(
        {
            "UV_TOOL_DIR": str(home / "tools"),
            "UV_TOOL_BIN_DIR": str(home / "bin"),
            "UV_PYTHON_INSTALL_DIR": str(home / "python"),
            "UV_CACHE_DIR": str(home / "cache"),
            "UV_PYTHON_PREFERENCE": "only-managed",
            "UV_PYTHON": APP_PYTHON,
        }
    )
    return env


def app_is_open() -> bool:
    """Whether the desktop app is running from its copy. On Windows its window
    runs the copy's `pythonw.exe`, which can't be opened for writing while it
    runs; elsewhere files in use can be replaced, so this is False."""
    if sys.platform != "win32":
        return False
    pythonw = app_home() / "tools" / "civex" / "Scripts" / "pythonw.exe"
    try:
        os.close(os.open(pythonw, os.O_RDWR))
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def app_command_busy() -> bool:
    """Whether something runs the desktop app's `civex` command (a terminal
    `civex serve`, say): on Windows it then can't be replaced, which an update
    must do."""
    if sys.platform != "win32":
        return False
    try:
        os.close(os.open(app_home() / "bin" / "civex.exe", os.O_RDWR))
    except PermissionError:
        return True
    except OSError:
        return False
    return False


def detect_installer() -> str:
    """How this civex was installed: ``desktop`` (the desktop app, started by
    its launcher) | ``app`` (the desktop app's copy, started from a terminal:
    nothing waits to update it) | ``frozen`` (an old all-in-one desktop build)
    | ``editable`` | ``pipx`` | ``uv`` | ``pip``."""
    if os.environ.get(REQUEST_ENV):
        return "desktop"
    if getattr(sys, "frozen", False):
        return "frozen"
    if _is_app_copy():
        return "app"
    try:
        direct_url = distribution("civex").read_text("direct_url.json")
        if direct_url and json.loads(direct_url).get("dir_info", {}).get("editable"):
            return "editable"
    except (PackageNotFoundError, ValueError):
        pass
    parts = Path(sys.prefix).parts
    if "pipx" in parts and "venvs" in parts:
        return "pipx"
    if "uv" in parts and "tools" in parts:
        return "uv"
    return "pip"


def installed_version() -> str | None:
    """civex's version as installed *now*, read in a fresh interpreter.

    ``civex.__version__`` was fixed when this process started, so it can't
    show the effect of the upgrade we just ran.
    """
    result = subprocess.run(
        python_command("-c", _VERSION_SNIPPET), capture_output=True, text=True
    )
    return result.stdout.strip() or None if result.returncode == 0 else None


_VERSION_SNIPPET = "from importlib.metadata import version; print(version('civex'))"


def _tool_requirement(default: str) -> str:
    """What this uv tool was installed as, extras and all (`civex[desktop]`),
    from the receipt uv keeps in the tool's environment."""
    import tomllib

    try:
        data = tomllib.loads((Path(sys.prefix) / "uv-receipt.toml").read_text("utf-8"))
        for req in data["tool"]["requirements"]:
            if req.get("name") == "civex":
                extras = req.get("extras") or []
                return f"civex[{','.join(extras)}]" if extras else "civex"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return default


def upgrade_command(
    installer: str, pre: bool = False, target: str | None = None
) -> list[str]:
    """The command that upgrades civex for *installer*, to `target` (the
    version the check found) when known.

    Naming the version is what lets a pre-release of civex in without letting
    in pre-releases of everything it depends on: uv's `--prerelease allow` and
    pip's `--pre` apply to every package (an update once brought in a beta
    pydantic and an alpha sentry-sdk), while a requirement that names a
    pre-release (`civex>=2.0.0rc6`) allows one for civex alone.

    uv is told to read civex's index again (`--refresh-package`): the check
    asks PyPI's JSON API, which knows a release at once, while uv keeps its
    copy of the index for up to ten minutes, so an update started just after
    a release once found nothing newer than the version before it.

    Falls back to pip inside this environment when the installer's own CLI
    isn't on PATH (pip is always present in a pipx venv; uv tool venvs may
    not have it, so that case is reported by `why_not` instead).
    """
    if installer in ("app", "uv") and (installer == "app" or find_program("uv")):
        uv = str(app_uv() or "uv") if installer == "app" else program("uv")
        if target:
            default = "civex[desktop]" if installer == "app" else "civex"
            return [
                uv,
                "tool",
                "install",
                "--force",
                "--refresh-package",
                "civex",
                f"{_tool_requirement(default)}>={target}",
            ]
        return [uv, "tool", "upgrade", "civex"]
    if installer == "pipx" and find_program("pipx"):
        return [
            program("pipx"),
            "upgrade",
            *(["--pip-args=--pre"] if pre else []),
            "civex",
        ]
    if target:
        return python_command("-m", "pip", "install", "--upgrade", f"civex>={target}")
    return python_command(
        "-m",
        "pip",
        "install",
        "--upgrade",
        *(["--pre"] if pre else []),
        "civex",
    )


def upgrade_env(installer: str) -> dict[str, str] | None:
    """The environment the upgrade command runs with; None: this one."""
    return app_uv_env() if installer == "app" else None


def why_not(installer: str, *, from_app: bool) -> str:
    """Why this copy can't update itself, in plain words; blank when it can.
    `from_app` is the app's Update button, which also has to start civex
    again afterwards."""
    if from_app and installer in ("desktop", "app"):
        from civex.desktop.windows import EXTRA_WINDOW_ENV, others

        if os.environ.get(EXTRA_WINDOW_ENV):
            return (
                "This window was opened from another civex window, so it can't "
                "update civex. Close civex's windows, open civex again, then update."
            )
        if installer == "desktop" and others():
            return "civex has other windows open: close them, then update."
    if installer == "editable":
        return "This is a development (editable) install: update it with git and `uv sync`."
    if installer == "frozen":
        return (
            "This copy of the desktop app can't update itself. Download the "
            "current desktop app, which keeps itself up to date."
        )
    if installer == "app":
        if app_uv() is None:
            return (
                "This is the desktop app's copy of civex, and its uv can't be "
                "found. Update it from the app (Settings > Updates)."
            )
        if app_is_open():
            return (
                "The desktop app is open and using this copy of civex: close it "
                "first, or update from the app (Settings > Updates)."
            )
    if installer == "uv" and not find_program("uv"):
        return "civex was installed with uv, but `uv` isn't on PATH here."
    if from_app and installer != "desktop":
        if os.environ.get("CIVEX_ALLOW_REMOTE"):
            return (
                "This server is open to other computers (--allow-remote), so "
                "it isn't updated from the browser. Run `civex update` on it."
            )
        if SERVE_ARGS_ENV not in os.environ:
            return (
                "civex wasn't started with `civex serve`, so it can't start "
                "itself again. Run `civex update`, then start it again."
            )
    return ""


# -- Checking ----------------------------------------------------------------


@dataclass(frozen=True)
class UpdateCheck:
    current: str
    #: None when PyPI couldn't be asked (then `error` says why).
    latest: str | None
    newer: bool
    pre: bool
    installer: str
    #: Why the app can't update this copy; blank when it can.
    blocked: str
    error: str
    #: The outcome of the last update from the app, while it is news.
    last: dict[str, Any] | None
    #: Other servers running from this copy, which updating stops and starts
    #: again (`civex.running`), as people read them.
    running: list[str] = field(default_factory=list)


def check(pre: bool = False, fetch: Callable[[bool], str] | None = None) -> UpdateCheck:
    """Whether a newer civex is available, and whether the app can install it."""
    from packaging.version import InvalidVersion, Version

    installer = detect_installer()
    latest: str | None = None
    newer, error = False, ""
    try:
        latest = (fetch or (lambda p: latest_version(pre=p)))(pre)
        newer = Version(latest) > Version(__version__)
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
        error = f"Couldn't ask PyPI for the latest version: {e}"
    except InvalidVersion:
        newer = latest is not None  # a local build: let the installer decide
    return UpdateCheck(
        current=__version__,
        latest=latest,
        newer=newer,
        pre=pre,
        installer=installer,
        blocked=why_not(installer, from_app=True),
        error=error,
        last=relevant(last_result(), __version__),
        running=[r.describe() for r in _running().others()],
    )


def _running():  # noqa: ANN202 - the module, imported late (it imports this one)
    from civex import running

    return running


def relevant(last: dict[str, Any] | None, current: str) -> dict[str, Any] | None:
    """The last update's outcome while it is news: while civex is still the
    version it updated from (it didn't work, or it is waiting), or is the
    version it went to (it did, whatever the installer's exit said: an update
    that got civex there but tripped over a file in use is not a failure).
    Once civex has moved on, it isn't shown."""
    if not last:
        return None
    if current == last.get("from") and not last.get("ok"):
        return last
    if current == last.get("to"):
        return {**last, "ok": True, "message": ""}
    return None


def dismiss_last() -> None:
    """Forget the last update's outcome (a person dismissed it)."""
    result_path().unlink(missing_ok=True)


# -- Updating after civex exits ----------------------------------------------


def result_path() -> Path:
    """Where the outcome of an update from the app is written (beside the
    per-user state, never in a project)."""
    from civex.user_state import state_path

    return state_path().parent / "update-result.json"


def last_result() -> dict[str, Any] | None:
    try:
        data = json.loads(result_path().read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


_quit_app: Callable[[], None] | None = None


def on_quit_for_update(quit_app: Callable[[], None]) -> None:
    """The desktop app registers how to close itself, so the launcher can
    update it."""
    global _quit_app
    _quit_app = quit_app


def restart_args(argv: list[str]) -> list[str]:
    """`civex serve` arguments to start it again with: the same, but without
    opening another browser tab (the open one reloads by itself)."""
    return [a for a in argv if a != "--open"]


def _target(pre: bool, version: str | None) -> str | None:
    if version:
        return version
    try:
        return latest_version(pre=pre)
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError):
        return None


def stop_others(others: list[Any]) -> list[Any]:
    """Stop the servers running from this copy, for an update. All or none:
    one that won't stop means the update can't happen, so those already
    stopped are started again and RuntimeError says which."""
    running = _running()
    stopped: list[Any] = []
    for record in others:
        if not running.stop(record):
            for done in stopped:
                running.start(done)
            raise RuntimeError(
                f"{record.describe()} didn't stop, so nothing was updated."
            )
        stopped.append(record)
    return stopped


_BUSY = (
    "Something else is running civex from this copy, started before civex "
    "could restart it for you (a `civex serve` in a terminal?): stop it (Ctrl+C "
    "in its window), then update."
)


def begin(
    pre: bool, version: str | None = None, stop: bool = False
) -> Callable[[], None]:
    """Hand the update over to what runs after civex exits, and return how to
    exit (the caller does that once its answer is sent). Other servers running
    from this copy are stopped first (`stop`, which a person agreed to: without
    it they refuse the update) and started again afterwards, whatever the
    outcome. `version` is what to install (what the check found). Raises
    RuntimeError when this copy can't be updated from the app."""
    installer = detect_installer()
    reason = why_not(installer, from_app=True)
    if reason:
        raise RuntimeError(reason)
    running = _running()
    others = running.others()
    if others and not stop:
        raise RuntimeError(
            "Updating stops what else is running from this copy and starts it "
            "again: " + "; ".join(r.describe() for r in others)
        )
    target = _target(pre, version)
    stopped = stop_others(others)
    # Started from the app, nothing else may hold the files once those are gone.
    if installer == "desktop" and app_command_busy():
        for record in stopped:
            running.start(record)
        raise RuntimeError(_BUSY)
    attempt = {"from": __version__, "pre": pre, "result": str(result_path())}
    if installer == "desktop":
        if _quit_app is None:
            for record in stopped:
                running.start(record)
            raise RuntimeError("The desktop app can't be closed from here.")
        # The app starts them again as it opens, whatever the outcome: the
        # launcher that updates it predates this.
        running.remember(stopped)
        # The project open now, so the launcher reopens it afterwards. `to`
        # is the version to install; `pre` stays off, which a launcher that
        # doesn't know `to` reads as "upgrade without letting in pre-releases
        # of everything": a pre-release of civex still comes, by the
        # pre-release its install names.
        attempt.update(project=os.getcwd(), pre=False, to=target)
        Path(os.environ[REQUEST_ENV]).write_text(json.dumps(attempt), "utf-8")
        return _quit_app
    _start_helper(
        {
            **attempt,
            "wait_pid": os.getpid(),
            "upgrade": upgrade_command(installer, pre=pre, target=target),
            "env": upgrade_env(installer),
            "free": _must_be_free(installer),
            "version": python_command("-c", _VERSION_SNIPPET),
            "restart": python_command(
                "-m",
                "civex.main",
                *restart_args(json.loads(os.environ[SERVE_ARGS_ENV])),
            ),
            "also_start": _also_start(stopped),
            "cwd": os.getcwd(),
            "log": str(result_path().with_name("update.log")),
        }
    )
    return _stop_server


def _must_be_free(installer: str) -> list[str]:
    """Files the helper waits to be free before upgrading (Windows: the
    desktop app's command, which anything running its copy holds)."""
    if installer == "app" and sys.platform == "win32":
        return [str(app_home() / "bin" / "civex.exe")]
    return []


def _also_start(stopped: list[Any]) -> list[dict[str, Any]]:
    running = _running()
    return [{"command": running.start_command(r), "cwd": r.cwd} for r in stopped]


def update_after_exit(
    pre: bool, target: str | None = None, stopped: list[Any] | None = None
) -> None:
    """`civex update` on the desktop app's copy on Windows: the upgrade can't
    replace the files this very command runs from, so the helper does it once
    this process has exited, in the same terminal, says how it went, and
    starts again the servers stopped for it."""
    _start_helper(
        {
            "from": __version__,
            "pre": pre,
            "result": str(result_path()),
            "wait_pid": os.getpid(),
            "upgrade": upgrade_command("app", pre=pre, target=target),
            "env": upgrade_env("app"),
            "free": _must_be_free("app"),
            "version": python_command("-c", _VERSION_SNIPPET),
            "restart": None,
            "also_start": _also_start(stopped or []),
            "log": str(result_path().with_name("update.log")),
        },
        attached=True,
    )


def _start_helper(plan: dict[str, Any], attached: bool = False) -> None:
    """Copy the helper out of the package it will replace and start it on its
    own, so it outlives this process. `attached`: in this terminal, its
    output shown there (`civex update`), rather than detached into the log."""
    workdir = Path(tempfile.mkdtemp(prefix="civex-update-"))
    helper = workdir / "civex_update_helper.py"
    shutil.copyfile(Path(__file__).with_name("_update_helper.py"), helper)
    (workdir / "plan.json").write_text(json.dumps(plan), "utf-8")
    Path(plan["log"]).parent.mkdir(parents=True, exist_ok=True)
    # The base interpreter, not this environment's: a running python.exe
    # inside the environment would stop the upgrade on Windows.
    command = python_command(
        str(helper),
        str(workdir / "plan.json"),
        executable=getattr(sys, "_base_executable", None),
        isolated=True,
    )
    kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "close_fds": True}
    if attached:
        subprocess.Popen(command, **kwargs)
        return
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW
        )
    else:
        kwargs["start_new_session"] = True
    with open(plan["log"], "a", encoding="utf-8") as log:
        subprocess.Popen(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            **kwargs,
        )


def _stop_server() -> None:
    """Stop `civex serve` the way Ctrl+C does, and for good if a connection
    keeps it from stopping."""
    import signal
    import threading

    def _force() -> None:
        time.sleep(15)
        os._exit(0)

    threading.Thread(target=_force, daemon=True).start()
    signal.raise_signal(signal.SIGINT)
