"""What a release leaves out, beyond which records it takes.

A scope says which records go in (collections, a query, chosen ids). Rules say
what of those records is published: which kinds of file, how large a file, which
file fields, and which fields at all. They are part of the scope: saved with the
release, repeated when the next version is made the same way, and part of what
its content hash covers.

A file left out stays honest: the record keeps no value there, and the release
carries a note (`omitted-files.jsonl`) saying a file existed, its name, size and
checksum, so the release says what it does not hold and a reader who has the
file can still match it.

Pure: no I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from civex.domain.exceptions import ValidationError
from civex.domain.file_types import FileTypeRule, kind_of, normalise_rule

# The reasons a file is left out, as the notes and the plan name them.
KIND = "kind"
TOO_LARGE = "too large"
FIELD = "field"

OMITTED_FILES = "omitted-files.jsonl"
RULES_JSON = "release-rules.json"

_MAX_ITEMS = 200


def _names(raw: Any, what: str) -> list[str]:
    if raw in (None, []):
        return []
    if not isinstance(raw, (list, tuple)) or not all(isinstance(x, str) for x in raw):
        raise ValidationError(f"{what} is a list of names")
    out = list(dict.fromkeys(x.strip() for x in raw if x.strip()))
    if len(out) > _MAX_ITEMS:
        raise ValidationError(f"{what} names at most {_MAX_ITEMS} entries")
    return out


@dataclass
class Omission:
    """One file a record cited that the release does not carry."""

    record: str
    field: str
    filename: str
    size: int
    sha256: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "record": self.record,
            "field": self.field,
            "filename": self.filename,
            "size": self.size,
            "sha256": self.sha256,
            "reason": self.reason,
        }


@dataclass
class ReleaseRules:
    # Only these kinds of file ("image/*", ".wav"); empty = every kind.
    only_kinds: list[str] = field(default_factory=list)
    # Never these kinds.
    not_kinds: list[str] = field(default_factory=list)
    # Files larger than this are left out; None = no limit.
    max_file_bytes: int | None = None
    # Only files in these fields (`field` or `kind.field`); empty = all fields.
    only_file_fields: list[str] = field(default_factory=list)
    # These fields are left out altogether (`field` or `kind.field`): their
    # values and, if they hold files, the files, and the data dictionary.
    leave_out_fields: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.only_kinds = _kinds(self.only_kinds, "Only these kinds of file")
        self.not_kinds = _kinds(self.not_kinds, "Leave out these kinds of file")
        self.only_file_fields = _names(self.only_file_fields, "Only these file fields")
        self.leave_out_fields = _names(self.leave_out_fields, "Fields to leave out")
        if self.max_file_bytes is not None:
            if isinstance(self.max_file_bytes, bool) or not isinstance(
                self.max_file_bytes, int
            ):
                raise ValidationError("The largest file is a number of bytes")
            if self.max_file_bytes < 0:
                raise ValidationError("The largest file can't be below 0 bytes")
        self._only = FileTypeRule(",".join(self.only_kinds))
        self._not = FileTypeRule(",".join(self.not_kinds))

    @property
    def empty(self) -> bool:
        return not (
            self.only_kinds
            or self.not_kinds
            or self.max_file_bytes is not None
            or self.only_file_fields
            or self.leave_out_fields
        )

    # -- what a record gives ---------------------------------------------------

    def drops_field(self, kind: str, name: str) -> bool:
        return _listed(self.leave_out_fields, kind, name)

    def file_reason(self, kind: str, name: str, filename: str, size: int) -> str | None:
        """Why a file in field `name` of a record of `kind` is left out, or
        None when it is carried."""
        if self.only_file_fields and not _listed(self.only_file_fields, kind, name):
            return FIELD
        if not self._not.everything and self._not.takes(filename):
            return KIND
        if not self._only.everything and not self._only.takes(filename):
            return KIND
        if self.max_file_bytes is not None and size > self.max_file_bytes:
            return TOO_LARGE
        return None

    def apply(
        self, data: dict[str, Any], kind: str, record_id: str
    ) -> tuple[dict[str, Any], list[Omission]]:
        """A record's values as the release carries them, and the files it
        leaves out. A single file value becomes empty; a list keeps the files
        that stay."""
        out: dict[str, Any] = {}
        omitted: list[Omission] = []
        for key, value in data.items():
            if self.drops_field(kind, key):
                continue
            if _is_file(value):
                why = self.file_reason(
                    kind, key, value.get("filename", ""), _size(value)
                )
                if why:
                    omitted.append(_note(record_id, key, value, why))
                    out[key] = None
                    continue
            elif isinstance(value, list) and any(_is_file(v) for v in value):
                kept = []
                for item in value:
                    why = (
                        self.file_reason(
                            kind, key, item.get("filename", ""), _size(item)
                        )
                        if _is_file(item)
                        else None
                    )
                    if why:
                        omitted.append(_note(record_id, key, item, why))
                    else:
                        kept.append(item)
                out[key] = kept
                continue
            out[key] = value
        return out, omitted

    def filter_structure(self, structure: dict[str, Any]) -> dict[str, Any]:
        """`structure.json` without the fields left out (its hash is then of
        what is published)."""
        if not self.leave_out_fields:
            return structure
        schemas = []
        for s in structure.get("schemas") or []:
            gone = {
                f["name"]
                for f in s.get("fields") or []
                if self.drops_field(s.get("name", ""), f.get("name", ""))
            }
            schemas.append(
                s
                | {
                    "fields": [
                        f for f in s.get("fields") or [] if f.get("name") not in gone
                    ],
                    "unique_keys": [
                        k
                        for k in s.get("unique_keys") or []
                        if not gone.intersection(k)
                    ],
                }
            )
        return structure | {"schemas": schemas}

    # -- stored form -----------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.only_kinds:
            out["only_kinds"] = list(self.only_kinds)
        if self.not_kinds:
            out["not_kinds"] = list(self.not_kinds)
        if self.max_file_bytes is not None:
            out["max_file_bytes"] = self.max_file_bytes
        if self.only_file_fields:
            out["only_file_fields"] = list(self.only_file_fields)
        if self.leave_out_fields:
            out["leave_out_fields"] = list(self.leave_out_fields)
        return out

    @classmethod
    def from_dict(cls, raw: Any) -> "ReleaseRules | None":
        if not isinstance(raw, dict):
            return None
        rules = cls(
            only_kinds=raw.get("only_kinds") or [],
            not_kinds=raw.get("not_kinds") or [],
            max_file_bytes=raw.get("max_file_bytes"),
            only_file_fields=raw.get("only_file_fields") or [],
            leave_out_fields=raw.get("leave_out_fields") or [],
        )
        return None if rules.empty else rules


def _kinds(raw: Any, what: str) -> list[str]:
    names = _names(raw, what)
    out: list[str] = []
    for token in normalise_rule(",".join(names)).split(","):
        if token:
            out.append(token)
    return out


def _listed(names: list[str], kind: str, name: str) -> bool:
    return name in names or f"{kind}.{name}" in names


def _is_file(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("sha256"), str)


def _size(value: dict[str, Any]) -> int:
    try:
        return int(value.get("size") or 0)
    except (TypeError, ValueError):
        return 0


def _note(record_id: str, key: str, value: dict[str, Any], why: str) -> Omission:
    return Omission(
        record_id,
        key,
        str(value.get("filename") or ""),
        _size(value),
        value["sha256"],
        why,
    )


def kind_label(filename: str) -> str:
    """How a file's kind is shown: its extension, or "no extension"."""
    return kind_of(filename) or "no extension"


def fit_advice(
    kept_by_kind: dict[str, dict[str, int]],
    largest_file: int,
    max_bytes: int | None,
    max_file_bytes: int | None,
) -> dict[str, Any]:
    """Whether what the rules leave fits a repository's limits (bytes in all,
    bytes in one file), and if not what to leave out: the kinds of file that
    hold the most, largest first, until it would fit."""
    total = sum(v["bytes"] for v in kept_by_kind.values())
    over = max(0, total - max_bytes) if max_bytes is not None else 0
    too_big = max_file_bytes is not None and largest_file > max_file_bytes
    drop: list[dict[str, Any]] = []
    freed = 0
    if over:
        for kind, v in sorted(kept_by_kind.items(), key=lambda kv: -kv[1]["bytes"]):
            if freed >= over:
                break
            drop.append(
                {
                    "kind": kind or "no extension",
                    "files": v["files"],
                    "bytes": v["bytes"],
                    "accept": kind,
                }
            )
            freed += v["bytes"]
    return {
        "fits": not over and not too_big,
        "bytes": total,
        "over_bytes": over,
        "largest_file_too_big": too_big,
        "drop": drop,
        # Dropping those still leaves it over: say so rather than promise.
        "enough": freed >= over,
    }
