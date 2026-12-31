"""Finding blob references inside arbitrary JSON."""

from __future__ import annotations

import mimetypes
import re
from typing import Any

from civex.domain.exceptions import ValidationError

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


def is_sha256(value: Any) -> bool:
    """Whether `value` is a content hash as Civex writes one: 64 lowercase
    hexadecimal characters and nothing else."""
    return isinstance(value, str) and _SHA256_RE.match(value) is not None


def checked_sha256(value: str) -> str:
    """`value`, refused unless it is a content hash. Everything that makes a
    path or a storage key from a hash passes it through here."""
    if not is_sha256(value):
        raise ValidationError("That is not a file's SHA-256")
    return value


def collect_sha256_refs(value: Any, out: set[str] | None = None) -> set[str]:
    """Recursively find every `{"sha256": ...}` dict nested anywhere in
    `value` -- covers `file` fields (a single FileRef dict), `file_list`
    fields (a list of them), and workflow `input_data` (FileRef dicts nested
    under arbitrary input names), all without needing schema field-type
    lookups to know where to look. Only well-formed digests are returned:
    they're stored in a String(64) column and compared against on-disk
    object names."""
    if out is None:
        out = set()
    if isinstance(value, dict):
        sha = value.get("sha256")
        if isinstance(sha, str) and is_sha256(sha):
            out.add(sha)
        for v in value.values():
            collect_sha256_refs(v, out)
    elif isinstance(value, list):
        for v in value:
            collect_sha256_refs(v, out)
    return out


def named_file_refs(
    value: Any, out: list[tuple[str, str]] | None = None
) -> list[tuple[str, str]]:
    """Every file reference in `value` as (sha256, file name), found as
    `collect_sha256_refs` finds them; the name is "" when there is none."""
    if out is None:
        out = []
    if isinstance(value, dict):
        sha = value.get("sha256")
        if isinstance(sha, str) and is_sha256(sha):
            name = value.get("filename")
            out.append((sha, name if isinstance(name, str) else ""))
        for v in value.values():
            named_file_refs(v, out)
    elif isinstance(value, list):
        for v in value:
            named_file_refs(v, out)
    return out


def without_file_locations(value: Any) -> Any:
    """`value` with the response-only `location` removed from every file
    reference in it (a `file` value, a `file_list`, or any structure holding
    them). `location` says where a file is *right now*: useful in a response,
    but not something a workflow should see, carry into its outputs, or have
    saved in a job's log."""
    if isinstance(value, dict):
        return {
            k: without_file_locations(v)
            for k, v in value.items()
            if not (k == "location" and "sha256" in value)
        }
    if isinstance(value, list):
        return [without_file_locations(v) for v in value]
    return value


# Python's own table only, never the computer's (`/etc/mime.types`, the
# Windows registry): the same name gives the same type on every machine.
_MEDIA_TYPES = mimetypes.MimeTypes()
UNKNOWN_MEDIA_TYPE = "application/octet-stream"


def media_type_of(filename: str) -> str:
    """A file's media (MIME) type, judged by its name's extension when it is
    stored: `UNKNOWN_MEDIA_TYPE` for a name that says nothing."""
    kind, _ = _MEDIA_TYPES.guess_type(filename or "", strict=True)
    return kind or UNKNOWN_MEDIA_TYPE


def media_type(ref: Any) -> str:
    """A stored file value's media type: the one it was stored with, else
    judged by its name (a value stored before files carried one)."""
    if not isinstance(ref, dict):
        return UNKNOWN_MEDIA_TYPE
    kind = ref.get("media_type")
    return (
        kind
        if isinstance(kind, str) and kind
        else media_type_of(str(ref.get("filename") or ""))
    )


def accepted_extensions(accept: Any) -> set[str]:
    """The extensions a file field's `accept` rule names (".csv,.xlsx" ->
    {"csv", "xlsx"}), lower case, without the dot. Empty: any file."""
    if not isinstance(accept, str) or not accept:
        return set()
    return {
        e.strip().lower().lstrip(".")
        for e in accept.split(",")
        if e.strip().startswith(".")
    }


def extension_of(filename: str) -> str:
    """A file name's extension, lower case, without the dot ("" for none)."""
    _, dot, ext = filename.rpartition(".")
    return ext.lower() if dot and "/" not in ext else ""


# A pattern that ends in a literal extension: `\.wav$`, `\.(?:csv|xlsx)$`,
# `\.(csv|xlsx)$`. Anything else says nothing about the type.
_EXT_TAIL = re.compile(
    r"\\\.(?:\((?:\?:)?([A-Za-z0-9]+(?:\|[A-Za-z0-9]+)*)\)|([A-Za-z0-9]+))\$$"
)


def pattern_extensions(pattern: str) -> set[str]:
    """The extensions a file-name pattern only matches, when it ends in a
    literal one (`...\\.(?:csv|xlsx)$` -> {"csv", "xlsx"}); empty otherwise."""
    m = _EXT_TAIL.search(pattern or "")
    if not m:
        return set()
    return {e.lower() for e in (m.group(1) or m.group(2)).split("|")}
