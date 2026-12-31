"""A desktop shortcut that starts civex for a project and opens it.

The shortcut is a small file on the person's Desktop that runs
`civex serve --open` inside the project folder: a `.desktop` entry on Linux,
a `.command` script on macOS, a `.bat` file on Windows. It opens a terminal
window that shows the server's output; closing the window stops civex. If civex
is already running on the port, running the shortcut just opens the browser.

Nothing here touches the project's data or config.
"""

from __future__ import annotations

import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from civex.domain.exceptions import ConfigError
from civex.processes import python_command


def _platform() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if _is_wsl():
        return "wsl"
    return "linux"


def _is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _windows_desktop() -> Path | None:
    """From inside WSL, the Windows user's Desktop (as a Linux path)."""
    try:
        profile = subprocess.run(
            ["cmd.exe", "/c", "echo %USERPROFILE%"],
            capture_output=True,
            text=True,
            timeout=5,
            cwd="/mnt/c",
        ).stdout.strip()
        if profile:
            path = subprocess.run(
                ["wslpath", "-u", profile],
                capture_output=True,
                text=True,
                timeout=3,
            ).stdout.strip()
            if path and (Path(path) / "Desktop").is_dir():
                return Path(path) / "Desktop"
    except (OSError, subprocess.SubprocessError):
        pass
    for candidate in sorted(Path("/mnt/c/Users").glob("*/Desktop")):
        if candidate.parent.name not in {"Public", "Default", "All Users"}:
            return candidate
    return None


def desktop_dir() -> Path:
    """The person's Desktop folder, or ConfigError when there is none."""
    candidates: list[Path] = []
    if _platform() == "wsl":
        # The Linux home has no desktop; the one the person sees is Windows'.
        found = _windows_desktop()
        if found is not None:
            return found
        raise ConfigError("Could not find your Windows Desktop from WSL.")
    if _platform() == "windows":
        candidates.append(Path(os.environ.get("USERPROFILE", Path.home())) / "Desktop")
    else:
        if _platform() == "linux":
            try:
                out = subprocess.run(
                    ["xdg-user-dir", "DESKTOP"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                ).stdout.strip()
                if out:
                    candidates.append(Path(out))
            except (OSError, subprocess.SubprocessError):
                pass
        candidates.append(Path.home() / "Desktop")
    for c in candidates:
        if c.is_dir():
            return c
    if _platform() == "linux" and candidates:
        # Some desktops create the folder lazily; make it so the icon has a home.
        try:
            candidates[0].mkdir(parents=True, exist_ok=True)
            return candidates[0]
        except OSError:
            pass
    raise ConfigError("There is no Desktop folder to put a shortcut in.")


def _filename(project_root: Path) -> str:
    safe = re.sub(r'[\\/:*?"<>|]+', "-", project_root.name).strip() or "project"
    ext = {"linux": ".desktop", "macos": ".command", "windows": ".bat", "wsl": ".bat"}[
        _platform()
    ]
    return f"Civex - {safe}{ext}"


def shortcut_path(project_root: Path) -> Path:
    return desktop_dir() / _filename(project_root)


def _command() -> list[str]:
    """How to run civex serve from this installation."""
    if getattr(sys, "frozen", False):  # a packaged app: its own executable
        return [sys.executable, "serve", "--open"]
    return python_command("-m", "civex.main", "serve", "--open")


def _quoted(parts: list[str], style: str) -> str:
    """`parts` as one command of the shortcut's own kind of file, each of them
    exactly the text it is, whatever characters it has."""
    if style in ("windows", "wsl"):  # in a .bat, %NAME% is replaced inside quotes
        return " ".join('"' + p.replace("%", "%%") + '"' for p in parts)
    if style == "macos":
        return " ".join(shlex.quote(p) for p in parts)
    # A .desktop file's Exec: quoted for its own rules, the backslashes doubled
    # again for the file's, and % is %%.
    return " ".join(
        '"' + re.sub(r'(["`$\\])', r"\\\1", p).replace("\\", "\\\\") + '"'
        for p in parts
    ).replace("%", "%%")


def _entry(text: str) -> str:
    """`text` as a value of a .desktop file, where a backslash starts an escape."""
    return text.replace("\\", "\\\\")


def create_shortcut(project_root: Path) -> Path:
    """Write the shortcut for `project_root` and return where it is."""
    project_root = project_root.resolve()
    path = shortcut_path(project_root)
    kind = _platform()
    cmd = _quoted(_command(), kind)
    folder = _quoted([str(project_root)], kind)
    never = r"[\x00-\x1f\x7f]" if kind in ("linux", "macos") else r'[\x00-\x1f\x7f"]'
    if re.search(never, str(project_root)):
        raise ConfigError(
            "The project folder's name has a character a shortcut can't hold (a "
            "line break, say): rename the folder, then make the shortcut."
        )
    title = f"Civex - {project_root.name}"
    if kind == "linux":
        text = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={_entry(title)}\n"
            "Comment=Start Civex for this project and open it in the browser\n"
            f"Path={_entry(str(project_root))}\n"
            f"Exec={cmd}\n"
            "Terminal=true\n"
        )
    elif kind == "macos":
        text = f"#!/bin/bash\ncd {folder} || exit 1\nexec {cmd}\n"
    elif kind == "wsl":
        # A Windows double-click that runs civex inside WSL, in the project.
        text = f"@echo off\r\nwsl.exe --cd {folder} -e {cmd}\r\npause\r\n"
    else:
        text = f"@echo off\r\ncd /d {folder}\r\n{cmd}\r\npause\r\n"
    path.write_text(text, encoding="utf-8", newline="")
    if kind in ("linux", "macos"):
        path.chmod(0o755)
    if kind == "linux":
        # GNOME will not run a launcher on the Desktop until it is trusted.
        try:
            subprocess.run(
                ["gio", "set", str(path), "metadata::trusted", "true"],
                capture_output=True,
                timeout=3,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    return path


def is_serving(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def open_url(url: str) -> None:
    """Open `url` in the person's browser (from WSL, the Windows one)."""
    if _is_wsl():
        try:
            subprocess.run(["cmd.exe", "/c", "start", "", url], cwd="/mnt/c", timeout=5)
            return
        except (OSError, subprocess.SubprocessError):
            pass
    webbrowser.open(url)


def open_when_ready(url: str, timeout: float = 30.0) -> None:
    """Open `url` in the browser as soon as the server answers (in the
    background, so the server can start meanwhile)."""

    def wait_then_open() -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"{url}/health", timeout=1).close()
                break
            except OSError:
                time.sleep(0.3)
        open_url(url)

    threading.Thread(target=wait_then_open, daemon=True).start()
