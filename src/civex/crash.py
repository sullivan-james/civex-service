"""A stop always leaves a reason.

A `civex serve` that dies with no traceback and no "shutting down" line (a
hard kill, a crash in native code, a lost console) used to leave nothing to
go on. While the server runs it now:

- writes Python's fault handler output (a crash in native code, a hang
  dump on request) to `_civex/logs/crash.log`;
- logs an exception nothing caught, in the main thread or any other;
- logs "stopping: signal N" when it is asked to stop (SIGTERM, SIGINT),
  then lets the normal shutdown run;
- keeps a marker file (`_civex/logs/running`) from start to a clean stop.
  Finding it at the next start means the last run did not stop cleanly: the
  log says so ("the last run ended unexpectedly at <time>") and the app
  shows it once (`take_unexpected_stop`).

Nothing here stops, restarts or changes how the server works.
"""

from __future__ import annotations

import contextlib
import faulthandler
import json
import logging
import os
import signal
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import FrameType
from typing import IO, Any

log = logging.getLogger("civex.crash")

MARKER = "running"
NOTE = "last-run.json"

_fault_file: IO[str] | None = None
_dir: Path | None = None
_old_excepthook: Any = None
_old_thread_hook: Any = None
_old_signals: dict[int, Any] = {}
_mine: dict[int, Any] = {}
_stopping_logged = False


def _logs(civex_dir: Path) -> Path:
    return civex_dir / "logs"


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists, not ours to signal (or Windows: be careful)
    return True


def _last_log_time(logs: Path, marker: Path) -> str:
    """When this project's log was last written to: its last line's time,
    else the file's own, else when the dead run started."""
    log_file = logs / "civex.log"
    with contextlib.suppress(OSError, ValueError):
        size = log_file.stat().st_size
        with log_file.open("rb") as f:
            f.seek(max(0, size - 65536))
            for raw in reversed(f.read().splitlines()):
                try:
                    stamp = json.loads(raw).get("timestamp")
                except ValueError:
                    continue
                if isinstance(stamp, str) and stamp:
                    return stamp
        return datetime.fromtimestamp(log_file.stat().st_mtime, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    with contextlib.suppress(OSError):
        return datetime.fromtimestamp(marker.stat().st_mtime, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    return "an unknown time"


def check_last_run(civex_dir: Path) -> str | None:
    """Look for the marker a run that did not stop cleanly left. Records the
    note the app shows (once) and logs it; returns its time, else None. A
    marker of a process that is still running is another server's: left."""
    logs = _logs(civex_dir)
    marker = logs / MARKER
    try:
        raw = marker.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        pid = int(json.loads(raw).get("pid", 0))
    except (ValueError, AttributeError):
        pid = 0
    if pid and pid != os.getpid() and _alive(pid):
        return None
    when = _last_log_time(logs, marker)
    with contextlib.suppress(OSError):
        (logs / NOTE).write_text(
            json.dumps({"ended_unexpectedly_at": when}), encoding="utf-8"
        )
    log.warning("the last run ended unexpectedly at %s", when)
    return when


def take_unexpected_stop(civex_dir: Path | None) -> str | None:
    """The time the last run ended unexpectedly, once: asking clears it."""
    if civex_dir is None:
        return None
    note = _logs(civex_dir) / NOTE
    try:
        when = json.loads(note.read_text(encoding="utf-8")).get("ended_unexpectedly_at")
    except (OSError, ValueError, AttributeError):
        return None
    with contextlib.suppress(OSError):
        note.unlink()
    return when if isinstance(when, str) else None


def _excepthook(exc_type: Any, exc: BaseException | None, tb: Any) -> None:
    if exc_type is not None and issubclass(exc_type, KeyboardInterrupt):
        if _old_excepthook:
            _old_excepthook(exc_type, exc, tb)
        return
    log.critical("uncaught exception", exc_info=exc)
    if _old_excepthook:
        _old_excepthook(exc_type, exc, tb)


def _thread_hook(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread else "unknown"
    log.critical(
        "uncaught exception in thread %s",
        name,
        exc_info=args.exc_value,
    )
    if _old_thread_hook:
        _old_thread_hook(args)


def _on_signal(signum: int, frame: FrameType | None) -> None:
    global _stopping_logged
    if not _stopping_logged:
        _stopping_logged = True
        log.warning("stopping: signal %d", signum)
    previous = _old_signals.get(signum)
    if callable(previous):
        previous(signum, frame)
    elif previous == signal.SIG_DFL:
        # Nobody else handles it: do what the default would, after the log.
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
    elif previous is None or previous == signal.SIG_IGN:
        return


def _install_signals() -> None:
    if threading.current_thread() is not threading.main_thread():
        return
    for name in ("SIGTERM", "SIGINT"):
        signum = getattr(signal, name, None)
        if signum is None:
            continue
        try:
            previous = signal.getsignal(signum)
            if previous == signal.SIG_IGN:
                continue  # was asked to be ignored (e.g. nohup): keep it so
            _old_signals[signum] = previous
            signal.signal(signum, _on_signal)
            _mine[signum] = _on_signal
        except (ValueError, OSError):
            continue


def install(civex_dir: Path) -> None:
    """Start leaving a reason: call once, as the server starts."""
    global _fault_file, _dir, _old_excepthook, _old_thread_hook, _stopping_logged
    uninstall()
    _stopping_logged = False
    _dir = civex_dir
    logs = _logs(civex_dir)
    try:
        logs.mkdir(parents=True, exist_ok=True)
    except OSError:
        return  # a read-only project: nothing to write to, nothing to promise
    check_last_run(civex_dir)
    with contextlib.suppress(OSError):
        (logs / MARKER).write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "started": datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                }
            ),
            encoding="utf-8",
        )
    try:
        _fault_file = (logs / "crash.log").open("a", encoding="utf-8")
        _fault_file.write(
            f"--- started {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} "
            f"pid {os.getpid()}\n"
        )
        _fault_file.flush()
        faulthandler.enable(file=_fault_file, all_threads=True)
    except (OSError, RuntimeError, ValueError):
        _fault_file = None
    _old_excepthook = sys.excepthook
    sys.excepthook = _excepthook
    _old_thread_hook = threading.excepthook
    threading.excepthook = _thread_hook
    _install_signals()


def stop_clean() -> None:
    """The server is stopping as it should: remove the marker."""
    if _dir is not None:
        with contextlib.suppress(OSError):
            (_logs(_dir) / MARKER).unlink()
    uninstall()


def uninstall() -> None:
    """Put back what `install` replaced (keeps the marker)."""
    global _fault_file, _old_excepthook, _old_thread_hook
    if _old_excepthook is not None and sys.excepthook is _excepthook:
        sys.excepthook = _old_excepthook
    _old_excepthook = None
    if _old_thread_hook is not None and threading.excepthook is _thread_hook:
        threading.excepthook = _old_thread_hook
    _old_thread_hook = None
    if threading.current_thread() is threading.main_thread():
        for signum, previous in _old_signals.items():
            with contextlib.suppress(ValueError, OSError):
                if signal.getsignal(signum) is _mine.get(signum):
                    signal.signal(signum, previous)
    _old_signals.clear()
    _mine.clear()
    if _fault_file is not None:
        with contextlib.suppress(Exception):
            faulthandler.disable()
            _fault_file.close()
        _fault_file = None
