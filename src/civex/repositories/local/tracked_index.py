"""The index of tracked files: `tracked_files`, one row per file Civex
fingerprinted where it is on a tracked drive (see `db.models.TrackedFile`).

The store asks it the one question a tracked copy adds -- where on the drive
is this content -- a batch at a time; the tracking service writes it. A row's
content is a copy in `stored_objects` only while some `ok` row of the drive
holds it (`copies_left`), so a file that changed or went missing is never
read as the content it had.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import delete, func, select, true, update

from civex.db.models import TrackedFile

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

OK, CHANGED, MISSING = "ok", "changed", "missing"
STATES = (OK, CHANGED, MISSING)
CHUNK = 500


@dataclass(frozen=True)
class Tracked:
    path: str
    sha256: str
    size: int
    mtime_ns: int
    state: str


def _row(r: TrackedFile) -> Tracked:
    return Tracked(r.path, r.sha256, r.size, r.mtime_ns, r.state)


def upsert(session: Session, volume: str, rows: Iterable[Tracked]) -> None:
    """Record these files as fingerprinted (state as given, usually ok)."""
    from sqlalchemy import Table
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    by_path = {r.path: r for r in rows}
    if not by_path:
        return
    insert = (
        pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    )
    table = cast(Table, TrackedFile.__table__)
    now = datetime.now(timezone.utc)
    ordered = [by_path[p] for p in sorted(by_path)]
    for i in range(0, len(ordered), CHUNK):
        stmt = insert(table).values(
            [
                {
                    "volume": volume,
                    "path": r.path,
                    "sha256": r.sha256,
                    "size": r.size,
                    "mtime_ns": r.mtime_ns,
                    "state": r.state,
                    "checked_at": now,
                }
                for r in ordered[i : i + CHUNK]
            ]
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["volume", "path"],
            set_={
                "sha256": stmt.excluded.sha256,
                "size": stmt.excluded.size,
                "mtime_ns": stmt.excluded.mtime_ns,
                "state": stmt.excluded.state,
                "checked_at": stmt.excluded.checked_at,
            },
        )
        session.execute(stmt)


def paths_of(
    session: Session, volume: str, shas: Iterable[str]
) -> dict[str, list[Tracked]]:
    """The ok files on the drive holding each of these contents."""
    wanted = list(dict.fromkeys(shas))
    out: dict[str, list[Tracked]] = {}
    for i in range(0, len(wanted), CHUNK):
        for r in session.scalars(
            select(TrackedFile)
            .where(
                TrackedFile.volume == volume,
                TrackedFile.sha256.in_(wanted[i : i + CHUNK]),
                TrackedFile.state == OK,
            )
            .order_by(TrackedFile.path)
        ):
            out.setdefault(r.sha256, []).append(_row(r))
    return out


def get(session: Session, volume: str, paths: Iterable[str]) -> dict[str, Tracked]:
    wanted = list(dict.fromkeys(paths))
    out: dict[str, Tracked] = {}
    for i in range(0, len(wanted), CHUNK):
        for r in session.scalars(
            select(TrackedFile).where(
                TrackedFile.volume == volume,
                TrackedFile.path.in_(wanted[i : i + CHUNK]),
            )
        ):
            out[r.path] = _row(r)
    return out


def set_state(session: Session, volume: str, paths: Iterable[str], state: str) -> None:
    wanted = sorted(set(paths))
    now = datetime.now(timezone.utc)
    for i in range(0, len(wanted), CHUNK):
        session.execute(
            update(TrackedFile)
            .where(
                TrackedFile.volume == volume,
                TrackedFile.path.in_(wanted[i : i + CHUNK]),
            )
            .values(state=state, checked_at=now)
        )


def _under(prefix: str) -> Any:
    """Rows at or below the folder `prefix` ('' = the whole drive)."""
    if not prefix:
        return true()
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return TrackedFile.path.like(escaped + "/%", escape="\\")


def page(
    session: Session,
    volume: str,
    *,
    states: Iterable[str] | None = None,
    prefix: str = "",
    after: str = "",
    limit: int = 1000,
) -> list[Tracked]:
    """Rows of the drive in path order, after `after`, a page at a time."""
    query = (
        select(TrackedFile)
        .where(TrackedFile.volume == volume, TrackedFile.path > after, _under(prefix))
        .order_by(TrackedFile.path)
        .limit(limit)
    )
    if states is not None:
        query = query.where(TrackedFile.state.in_(list(states)))
    return [_row(r) for r in session.scalars(query)]


def iter_rows(
    session: Session, volume: str, *, prefix: str = "", batch: int = 1000
) -> Iterator[list[Tracked]]:
    after = ""
    while rows := page(session, volume, prefix=prefix, after=after, limit=batch):
        yield rows
        after = rows[-1].path


def counts(
    session: Session, volume: str, prefix: str = ""
) -> dict[str, tuple[int, int]]:
    """state -> (files, bytes) on the drive, or below `prefix`."""
    out: dict[str, tuple[int, int]] = {}
    for state, n, size in session.execute(
        select(
            TrackedFile.state,
            func.count(),
            func.coalesce(func.sum(TrackedFile.size), 0),
        )
        .where(TrackedFile.volume == volume, _under(prefix))
        .group_by(TrackedFile.state)
    ):
        out[state] = (int(n), int(size))
    return out


def copies_left(session: Session, volume: str, shas: Iterable[str]) -> set[str]:
    """Of these contents, those some ok file of the drive still holds."""
    return set(paths_of(session, volume, shas))


def forget(session: Session, volume: str, paths: Iterable[str]) -> None:
    wanted = sorted(set(paths))
    for i in range(0, len(wanted), CHUNK):
        session.execute(
            delete(TrackedFile).where(
                TrackedFile.volume == volume,
                TrackedFile.path.in_(wanted[i : i + CHUNK]),
            )
        )


def forget_volume(session: Session, volume: str) -> None:
    session.execute(delete(TrackedFile).where(TrackedFile.volume == volume))
