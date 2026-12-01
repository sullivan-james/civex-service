"""Opening the page where a person approves this computer, the way `gh auth
login` does: in the default browser when there is one to show it, never when
the output goes to a file, a CI job or an SSH session with no display. The
link and code are always printed too, so another device (a phone) can be used
instead."""

from __future__ import annotations

import os
import sys


def _stdout_is_a_terminal() -> bool:
    """Whether a person is reading this output (a test replaces it)."""
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def may_open_browser(no_browser: bool = False) -> bool:
    """Whether to try the default browser: not when asked not to, not when the
    output isn't a terminal or runs under CI, and not over SSH, or on a Linux
    console, with no display or `BROWSER` to show it on (Python would start a
    text browser in the terminal, or open it on a screen nobody is at)."""
    if no_browser or os.environ.get("CI") or not _stdout_is_a_terminal():
        return False
    if os.environ.get("BROWSER"):
        return True
    display = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    if (os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY")) and not display:
        return False
    if sys.platform.startswith("linux") and not display:
        return False
    return True


def open_browser(url: str) -> bool:
    """Open `url` in the default browser; whether that seemed to work. A
    failure is never an error: the printed link is the way in then."""
    try:
        import webbrowser

        return bool(webbrowser.open(url, new=2))
    except Exception:  # noqa: BLE001 - any failure here only means "print it"
        return False
