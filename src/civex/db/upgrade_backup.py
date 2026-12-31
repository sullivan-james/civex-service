"""A copy of a SQLite project, made before it is upgraded and put back if the
upgrade does not finish.

SQLite does not run a whole upgrade as one transaction: a table is rebuilt in
steps, and a process that is killed, a laptop that sleeps or a power cut part
way leaves a database that is neither the old shape nor the new one, which
then fails every time it is opened. So before the first pending migration the
file is copied into `backups/` beside it (SQLite's online backup, a consistent
copy), and a marker beside the database names the copy for as long as the
upgrade runs. A marker that is still there the next time the project is opened
means the upgrade stopped part way: the copy is put back and the upgrade runs
again from the start. An upgrade that fails with an error puts the copy back
at once, so the project still opens in the version that made it.

The copy is older than the project, so it is put back only when nothing can
have been done since it was made. A marker may outlive its upgrade (the file
could not be removed; the upgrade was killed before its first step and the
project went on being used in the older civex): the caller asks `note` what
the upgrade was heading for and `written_since` whether the project's history
has grown, and keeps the project as it is when either says it has moved on.

Only one process upgrades a file at a time (`migrate._sqlite_file_lock`),
and nothing else is written while it does. A database in memory has no file
and is left alone; PostgreSQL runs each migration in a transaction and is
backed up by whoever runs the server.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sqlite3
import time
from typing import Any
from pathlib import Path

from sqlalchemy.engine import Connection

from civex.domain.exceptions import CivexError

__all__ = [
    "BackupFailed",
    "KEEP",
    "RestoreFailed",
    "finished",
    "is_file_database",
    "is_unfinished",
    "note",
    "put_back",
    "take",
    "written_since",
]

# Copies kept from earlier upgrades, newest first; older ones are removed.
KEEP = 2
_PREFIX = "before-upgrade-"
# How long to wait for another connection to let go of the file, in seconds.
_WAIT = 30.0


class BackupFailed(CivexError):
    """The copy could not be made, so the upgrade was not started. A
    `CivexError`: the command line and the server say its words, not a
    traceback."""


class RestoreFailed(CivexError):
    """An upgrade did not finish and the copy made before it could not be put
    back. The copy and the marker are left where they are."""


def _database(connection: Connection) -> Path | None:
    if connection.dialect.name != "sqlite":
        return None
    name = connection.engine.url.database
    if not name or name == ":memory:" or name.startswith("file:"):
        return None
    return Path(name)


def _marker(database: Path) -> Path:
    return database.with_name(database.name + ".upgrading")


def _copy(source: Path, target: Path) -> None:
    src = sqlite3.connect(str(source), timeout=_WAIT)
    dst = sqlite3.connect(str(target), timeout=_WAIT)
    deadline = time.monotonic() + _WAIT

    def waited(status: int, remaining: int, total: int) -> None:
        # sqlite3 tries again for ever while another connection holds the
        # file: the wait is ended here, where `timeout` does not reach.
        nonlocal deadline
        if status == sqlite3.SQLITE_OK:
            deadline = time.monotonic() + _WAIT  # pages are moving
        elif time.monotonic() > deadline:
            raise sqlite3.OperationalError("the database is in use by something else")

    try:
        src.backup(dst, pages=4096, progress=waited, sleep=0.1)
    finally:
        dst.close()
        src.close()


def is_file_database(connection: Connection) -> bool:
    """Whether there is a file to copy: a SQLite database on disk."""
    database = _database(connection)
    return database is not None and database.is_file()


def is_unfinished(connection: Connection) -> bool:
    """Whether an upgrade of this database started and never finished."""
    database = _database(connection)
    return database is not None and _marker(database).exists()


def note(connection: Connection) -> dict[str, Any]:
    """What the marker says: `backup` (the copy's name), `from` and `to` (the
    revisions the upgrade went between). Empty when there is no marker or it
    cannot be read."""
    database = _database(connection)
    if database is None:
        return {}
    try:
        said = json.loads(_marker(database).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def _history(path: Path) -> tuple[int, int] | None:
    """How much history a database file holds; None when it cannot say (no
    such table yet, or a file between two shapes)."""
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=_WAIT)
    except sqlite3.Error:
        return None
    try:
        count, last = db.execute(
            "SELECT count(*), coalesce(max(local_seq), 0) FROM audit_log"
        ).fetchone()
        return int(count), int(last)
    except (sqlite3.Error, TypeError, ValueError):
        return None
    finally:
        db.close()


def written_since(connection: Connection) -> bool:
    """Whether the project's history has grown since the copy was made: work
    the copy does not hold, which putting it back would lose. False when
    either file cannot say (a project between two shapes is what the copy is
    for)."""
    database = _database(connection)
    name = note(connection).get("backup")
    if database is None or not isinstance(name, str):
        return False
    connection.rollback()
    now = _history(database)
    then = _history(database.parent / "backups" / name)
    if now is None or then is None:
        return False
    return now[0] > then[0] or now[1] > then[1]


def take(
    connection: Connection, revision: str | None, to: str | None = None
) -> Path | None:
    """Copy the database before it is upgraded from `revision` to `to`, and
    leave the marker that says an upgrade is under way. Returns where the copy is; None
    for a database with no file. Raises `BackupFailed`, with nothing changed,
    when the copy cannot be made."""
    database = _database(connection)
    if database is None or not database.is_file():
        return None
    folder = database.parent / "backups"
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = folder / f"{_PREFIX}{stamp}-{revision or 'unversioned'}.db"
    connection.rollback()  # hold no lock of our own while the file is read
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _copy(database, target)
        marker = _marker(database)
        with open(marker, "w", encoding="utf-8") as handle:
            json.dump({"backup": target.name, "from": revision, "to": to}, handle)
            handle.flush()
            os.fsync(handle.fileno())
    except (OSError, sqlite3.Error) as error:
        target.unlink(missing_ok=True)
        raise BackupFailed(
            "This project needs upgrading for this version of civex, and a copy "
            f"of it could not be made first ({error}), so it was left as it "
            f"was. Check there is free space and that {folder} can be written "
            "to, then open the project again."
        ) from error
    _prune(folder, keep=target)
    return target


def put_back(connection: Connection) -> Path | None:
    """Put back the copy an unfinished upgrade left, and clear its marker.
    Returns the copy that was restored; None when there was nothing to do."""
    database = _database(connection)
    if database is None:
        return None
    marker = _marker(database)
    try:
        note = json.loads(marker.read_text(encoding="utf-8"))
        backup = database.parent / "backups" / str(note["backup"])
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        # A marker that cannot be read names no copy: the database is all there is.
        marker.unlink(missing_ok=True)
        return None
    if not backup.is_file():
        marker.unlink(missing_ok=True)
        return None
    connection.rollback()
    try:
        _copy(backup, database)
    except (OSError, sqlite3.Error) as error:
        raise RestoreFailed(
            "This project's last upgrade did not finish, and the copy made "
            f"before it could not be put back ({error}). Close anything else "
            f"that has the project open and open it again. The copy is {backup}."
        ) from error
    marker.unlink(missing_ok=True)
    return backup


def finished(connection: Connection) -> None:
    """The upgrade committed: the marker goes, the copy stays."""
    database = _database(connection)
    if database is not None:
        try:
            _marker(database).unlink(missing_ok=True)
        except OSError:
            # Left behind, it is cleared the next time the project is opened:
            # a database at the newest revision is never put back.
            pass


def _prune(folder: Path, keep: Path) -> None:
    copies = sorted(folder.glob(f"{_PREFIX}*.db"), reverse=True)
    for old in [c for c in copies if c != keep][KEEP - 1 :]:
        try:
            old.unlink()
        except OSError:
            pass
