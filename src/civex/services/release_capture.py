"""A release's capture read back: the records, kinds and collections exactly as
they were when the release was asked for (`ReleaseService.capture`), handed to
the bundle walk in place of the project as it is now (`BundleService.export`'s
`source`). Nothing here reads the live records, kinds or collections.

Values are named by the one rule (`dtos.values_by_name`), fed with each
kind's field names as they were at the capture."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterator

from civex.domain.dtos import RecordDTO, ReleaseCaptureDTO, values_by_name

# Records read back per page.
PAGE = 500


@dataclass(frozen=True)
class CapturedCollection:
    """A collection as it was (what a bundle writes of one)."""

    id: uuid.UUID
    name: str
    description: str | None
    scope: str
    timezone: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "description": self.description,
            "scope": self.scope,
            "timezone": self.timezone,
        }

    @classmethod
    def of(cls, d: Any) -> "CapturedCollection":
        return cls(d.id, d.name, d.description, d.scope, d.timezone)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CapturedCollection":
        return cls(
            uuid.UUID(raw["id"]),
            raw["name"],
            raw.get("description"),
            raw.get("scope") or "local",
            raw.get("timezone"),
        )


def shape_of(resolved: Any, name: str) -> dict[str, Any]:
    """What naming a kind's records needs, as kept in a capture: its name and,
    when it resolves, its fields' names by id (own and inherited)."""
    if resolved is None:
        return {"name": name, "id_to_name": None, "names": None}
    return {
        "name": resolved.schema.name,
        "id_to_name": dict(resolved.id_to_name),
        "names": sorted(resolved.name_to_id),
    }


def to_dto(row: Any) -> ReleaseCaptureDTO:
    return ReleaseCaptureDTO(
        id=row.id,
        created_at=row.created_at,
        scope=dict(row.scope or {}),
        records=int(row.records or 0),
        created_by=row.created_by,
        local_seq=row.local_seq,
        feed_seq=row.feed_seq,
    )


class CapturedRecords:
    """A capture as a `bundle_service.RecordSource`."""

    def __init__(self, repo: Any, capture: Any) -> None:
        self._repo = repo
        self._id: uuid.UUID = capture.id
        self._schemas: list[dict[str, Any]] = list(capture.schemas or [])
        self._collections = [
            CapturedCollection.from_dict(c) for c in capture.collections or []
        ]
        # schema id -> (kind name, field names by id or None, field names)
        self._shapes: dict[str, tuple[str, dict[str, str] | None, set[str]]] = {
            sid: (
                shape.get("name") or "unknown",
                shape.get("id_to_name"),
                set(shape.get("names") or []),
            )
            for sid, shape in (capture.shapes or {}).items()
        }
        self._total = int(capture.records or 0)

    def schemas(self) -> list[dict[str, Any]]:
        return [dict(s) for s in self._schemas]

    def collections(self) -> list[Any]:
        return list(self._collections)

    def total(self) -> int:
        return self._total

    def pages(self) -> Iterator[list[RecordDTO]]:
        after: tuple[int, datetime, uuid.UUID] | None = None
        while True:
            rows = self._repo.page(self._id, after, PAGE)
            if not rows:
                return
            yield [self._record(r) for r in rows]
            last = rows[-1]
            after = (last.level, last.created_at, last.record_id)
            if len(rows) < PAGE:
                return

    def _record(self, row: Any) -> RecordDTO:
        name, id_to_name, names = self._shapes.get(
            str(row.schema_id), ("unknown", None, set())
        )
        data = dict(row.data or {})
        if id_to_name is not None:
            data = values_by_name(data, id_to_name, names)
        return RecordDTO(
            id=row.record_id,
            dataset_id=row.dataset_id,
            schema_id=row.schema_id,
            schema_name=name,
            parent_record_id=row.parent_record_id,
            data=data,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
