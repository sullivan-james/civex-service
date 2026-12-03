"""The authority's library of shared workflows and plugins (`library_items`):
every version of each, one row per version."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session, defer

from civex.db.models import FileReference, LibraryItem, WorkflowChange, WorkflowRunning
from civex.domain.library import WORKFLOW, LibraryItemDTO


class LocalLibraryRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def _rows(self, **where: Any):
        return (
            self._s.query(LibraryItem)
            .options(defer(LibraryItem.content))
            .filter_by(**where)
            .order_by(LibraryItem.kind, LibraryItem.name, LibraryItem.version.desc())
        )

    def latest(self) -> list[LibraryItemDTO]:
        """The newest version of everything, each with its history."""
        by_item: dict[tuple[str, str], list[LibraryItem]] = defaultdict(list)
        for row in self._rows():
            by_item[(row.kind, row.name)].append(row)
        return [_dto(rows[0], history=rows) for rows in by_item.values()]

    def get(
        self, kind: str, name: str, version: int | None = None
    ) -> LibraryItemDTO | None:
        """One version with its text (the newest if `version` is None), with
        the item's history."""
        rows = self._rows(kind=kind, name=name).all()
        if not rows:
            return None
        wanted = (
            rows[0]
            if version is None
            else next((r for r in rows if r.version == version), None)
        )
        if wanted is None:
            return None
        out = _dto(wanted, history=rows)
        if not wanted.binary:  # a file that is not text has no text
            out.content = (
                self._s.query(LibraryItem.content).filter_by(id=wanted.id).scalar()
                or ""
            )
        return out

    def version_of(
        self, kind: str, name: str, sha256: str, pins: dict | None = None
    ) -> int | None:
        """The version holding this text; for a workflow given `pins`, also
        saved with those files (the same text with other files is another
        version: code lives in the files)."""
        rows = (
            self._s.query(LibraryItem.version, LibraryItem.pins)
            .filter_by(kind=kind, name=name, sha256=sha256)
            .order_by(LibraryItem.version.desc())
            .all()
        )
        for version, row_pins in rows:
            if kind != WORKFLOW or pins is None or dict(row_pins or {}) == dict(pins):
                return version
        return None

    def _newest_pins(self, kind: str, name: str) -> dict:
        if kind != WORKFLOW:
            return {}
        row = (
            self._s.query(LibraryItem.pins)
            .filter_by(kind=kind, name=name)
            .order_by(LibraryItem.version.desc())
            .first()
        )
        return dict(row[0] or {}) if row else {}

    def count(self) -> int:
        return self._s.query(func.count(LibraryItem.id)).scalar() or 0

    def newest_sha(self, kind: str, name: str) -> str | None:
        row = (
            self._s.query(LibraryItem.sha256)
            .filter_by(kind=kind, name=name)
            .order_by(LibraryItem.version.desc())
            .first()
        )
        return row[0] if row else None

    def add(
        self, item: LibraryItemDTO, latest: bool = False
    ) -> tuple[LibraryItemDTO, bool]:
        """Store a published version. Text that is already one of its versions
        is answered with that version (False: nothing new); new text is the
        next version (True). With `latest` (a save in the editor) a text that
        matches only an older version is still a new version, so what was saved
        last is what is served; only the newest being the same is nothing new."""
        if latest:
            same = (
                self.version_of(item.kind, item.name, item.sha256, item.pins)
                if self.newest_sha(item.kind, item.name) == item.sha256
                and self._newest_pins(item.kind, item.name) == dict(item.pins)
                else None
            )
            if same is not None:
                newest_row = (
                    self._s.query(func.max(LibraryItem.version))
                    .filter_by(kind=item.kind, name=item.name)
                    .scalar()
                )
                same = newest_row
        else:
            same = self.version_of(item.kind, item.name, item.sha256, item.pins)
        version = same
        if version is None:
            newest = (
                self._s.query(func.max(LibraryItem.version))
                .filter_by(kind=item.kind, name=item.name)
                .scalar()
            )
            version = (newest or 0) + 1
            row = LibraryItem(
                binary=item.binary,
                kind=item.kind,
                name=item.name,
                version=version,
                content=item.content or "",
                sha256=item.sha256,
                shared_sha256=item.shared_sha256,
                size=item.size,
                title=item.title,
                description=item.description,
                triggers=list(item.triggers),
                pins=dict(item.pins),
                published_by=item.published_by,
                published_at=datetime.now(timezone.utc),
            )
            self._s.add(row)
            self._s.flush()
            if item.binary:  # this version keeps the bytes (GC frees them with it)
                self._s.add(FileReference(sha256=item.sha256, library_item_id=row.id))
                self._s.flush()
        found = self.get(item.kind, item.name, version)
        assert found is not None
        found.content = None
        return found, same is None

    def prune(self, kind: str, name: str, keep: int, protected: set[int]) -> int:
        """Drop the oldest versions of one item beyond the newest `keep`, except
        those in `protected` (a version a workflow is pinned to)."""
        rows = (
            self._s.query(LibraryItem.id, LibraryItem.version)
            .filter_by(kind=kind, name=name)
            .order_by(LibraryItem.version.desc())
            .all()
        )
        old = [i for i, v in rows[keep:] if v not in protected]
        if old:
            self._forget_refs(old)
            self._s.query(LibraryItem).filter(LibraryItem.id.in_(old)).delete(
                synchronize_session=False
            )
            self._s.flush()
        return len(old)

    def _forget_refs(self, ids: list[Any]) -> None:
        """The versions `ids` no longer keep any bytes (by rows, as well as by the
        foreign key's cascade, which SQLite may not enforce)."""
        if ids:
            self._s.query(FileReference).filter(
                FileReference.library_item_id.in_(ids)
            ).delete(synchronize_session=False)

    def pinned_scripts(self, path: str) -> set[int]:
        """The versions of script `path` that some workflow version pins."""
        key = f"script:{path}"
        return {
            int(row.pins[key])
            for row in self._rows(kind=WORKFLOW)
            if key in (row.pins or {})
        }

    def remove(self, kind: str, name: str, version: int | None = None) -> int:
        """Remove one version, or every version. How many went."""
        q = self._s.query(LibraryItem).filter_by(kind=kind, name=name)
        if version is not None:
            q = q.filter_by(version=version)
        self._forget_refs([i for (i,) in q.with_entities(LibraryItem.id)])
        removed = q.delete()
        self._s.flush()
        return removed

    # ------------------------------------------------------------------
    # Which version runs (a host's `workflow_running`) and its History
    # ------------------------------------------------------------------

    def running(self, name: str) -> dict[str, Any] | None:
        """`{version, enabled, changed_by, changed_at}` of the version of
        `name` that runs, or None (no version chosen)."""
        row = self._s.get(WorkflowRunning, name)
        return _running(row) if row else None

    def all_running(self) -> dict[str, dict[str, Any]]:
        return {r.name: _running(r) for r in self._s.query(WorkflowRunning)}

    def set_running(
        self, name: str, version: int, enabled: bool, by: str | None
    ) -> None:
        row = self._s.get(WorkflowRunning, name)
        if row is None:
            row = WorkflowRunning(name=name)
            self._s.add(row)
        row.version = version
        row.enabled = enabled
        row.changed_by = by
        row.changed_at = datetime.now(timezone.utc)
        self._s.flush()

    def forget_running(self, name: str) -> None:
        self._s.query(WorkflowRunning).filter_by(name=name).delete()
        self._s.query(WorkflowChange).filter_by(name=name).delete()
        self._s.flush()

    def add_change(
        self,
        name: str,
        kind: str,
        from_version: int | None,
        to_version: int | None,
        by: str | None,
    ) -> None:
        self._s.add(
            WorkflowChange(
                name=name,
                kind=kind,
                from_version=from_version,
                to_version=to_version,
                by=by,
                at=datetime.now(timezone.utc),
            )
        )
        self._s.flush()

    def changes(self, name: str) -> list[dict[str, Any]]:
        """Every change of what runs, newest first."""
        rows = (
            self._s.query(WorkflowChange)
            .filter_by(name=name)
            .order_by(WorkflowChange.at.desc())
            .all()
        )
        return [
            {
                "kind": r.kind,
                "from_version": r.from_version,
                "to_version": r.to_version,
                "by": r.by,
                "at": r.at.isoformat() if r.at else None,
            }
            for r in rows
        ]


def _running(row: WorkflowRunning) -> dict[str, Any]:
    return {
        "version": row.version,
        "enabled": bool(row.enabled),
        "changed_by": row.changed_by,
        "changed_at": row.changed_at.isoformat() if row.changed_at else None,
    }


def _when(row: LibraryItem) -> str | None:
    return row.published_at.isoformat() if row.published_at else None


def _dto(row: LibraryItem, history: list[LibraryItem]) -> LibraryItemDTO:
    return LibraryItemDTO(
        kind=row.kind,
        name=row.name,
        sha256=row.sha256,
        shared_sha256=row.shared_sha256,
        size=row.size,
        version=row.version,
        title=row.title,
        description=row.description,
        triggers=list(row.triggers or []),
        published_by=row.published_by,
        published_at=_when(row),
        pins=dict(row.pins or {}),
        binary=bool(row.binary),
        history=[
            {
                "version": h.version,
                "sha256": h.sha256,
                "shared_sha256": h.shared_sha256,
                "published_by": h.published_by,
                "published_at": _when(h),
                "pins": dict(h.pins or {}),
            }
            for h in history
        ],
    )
