"""Reaching stored files by name and hierarchy, the way a filesystem would.

Files are stored by content hash, so a person can't browse them as folders.
This module is the one rule for the *path* a file would have if they could:
the names of the records above it (an encounter, a recording), then the file's
own name. It is pure -- no store, no records -- so the Files view, the export,
the zip download and the CLI can't disagree about where a file is.

Where a file's bytes actually are (which volume, whether it can be read now) is
the store's answer, attached to each `FileItem` by `FileAccessService`.
"""

from __future__ import annotations

import dataclasses
import posixpath
import re
import uuid
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, NamedTuple

from civex.domain.exceptions import CivexError
from civex.domain.file_types import not_taken
from civex.domain.query import RecordQuery
from civex.domain.tables import TableSpec

# Characters no common filesystem accepts in a name (plus control characters).
_UNSAFE_RE = re.compile(r'[\\/\x00-\x1f:*?"<>|]')
# Windows device names: refused as a whole name, with or without an extension.
_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
MAX_SEGMENT = 100  # characters; well inside the 255-byte limit of common filesystems

# How an export puts files in its folder (see `FileAccessService.export`):
#   link  a hard link to the stored file, in a folder on the drive that holds the
#         files. No copy, no extra space; it is the stored file under another name.
#   copy  a real copy, into a folder on one drive of your choosing.
EXPORT_MODES = ("link", "copy")

# How a selection's files are arranged in a folder:
#   tree     the hierarchy: a folder per record above each file (the default)
#   grouped  the hierarchy down to the record that holds the files, whose files
#            are gathered into one folder named for its kind
#            (Encounter/Recording/Selections/...), not a folder per record
#   flat     every file in one folder
# Where several records' files share a folder (grouped, flat), two different
# files with the same name are told apart by the name of the record that owns
# each.
LAYOUT_TREE = "tree"
LAYOUT_GROUPED = "grouped"
LAYOUT_FLAT = "flat"
LAYOUTS = (LAYOUT_TREE, LAYOUT_GROUPED, LAYOUT_FLAT)
# How a saved export is handed over when run: a folder of links on the files'
# drive, real copies on a drive, or one zip file.
METHODS = ("link", "copy", "zip")

# Where exports made without an explicit folder go: `exports/<name>` in the
# project, or `_exports/<name>` in a volume outside it (named so the volume's
# object scan, which reads only two-character hex folders, never sees it).
PROJECT = "project"
PROJECT_EXPORTS = "exports"
VOLUME_EXPORTS = "_exports"


class FilesUnavailableError(CivexError):
    """Part of a selection can't be reached right now (a drive that isn't
    connected). Carries the plan so the caller can show what and why, and let
    a person choose to go ahead with the rest."""

    kind = "files_unavailable"

    def __init__(self, plan: "FilePlan") -> None:
        super().__init__(plan.summary())
        self.plan = plan


class LinksNotPossibleError(CivexError):
    """The folder can't be made on the drive it would go on: the drive is marked
    read-only or can't be written to now. (Files that can't be linked are copied,
    so this is never about links themselves; the name is kept for the API code.)"""

    kind = "links_not_possible"


@dataclass
class FileSelection:
    """Which files: the records `query` selects (or exactly `record_ids`, such as
    the rows a person has ticked), and which of their file fields (`fields`;
    None = every file field). `base` is a record id: paths start below it
    ("Recording 3/x.txt" when looking at Encounter 7). With `query.within`
    and no `base`, the `within` record is the base."""

    query: RecordQuery = field(default_factory=RecordQuery)
    record_ids: list[str] | None = None
    fields: list[str] | None = None
    base: str | None = None
    layout: str = LAYOUT_TREE
    # Only records of these kinds (schema names), when no single `query.schema`
    # is given: how an export that takes "any kind beneath" a schema stays within
    # that schema's own tree instead of every record in the collection.
    schemas: list[str] | None = None
    # Also the files of every record beneath each selected one: "these
    # encounters, and everything inside them". Without it, only the selected
    # records' own files.
    below: bool = False
    # With `query.within` and a `query.schema`: also the files of the `within`
    # record itself (the record a list of what it contains is inside), so
    # "its files" means all of them, not only its children's.
    with_within: bool = False
    # The tables made beside the files (`tables`; each says what its rows are,
    # where it is written and its columns), and whether the files themselves are
    # taken (`files`: False is tables alone).
    tables: list[TableSpec] = field(default_factory=list)
    files: bool = True


@dataclass
class FileItem:
    path: str  # relative, "/"-separated; unique within a plan
    sha256: str
    filename: str  # the name the file carries (resolved from the field's template)
    size: int
    record_id: str
    record_name: str
    field: str
    # Where the content is, as the store reports it.
    volume: str | None = None
    state: str = "unknown"
    available: bool = False
    reason: str = ""
    fix: str = ""
    # The file on disk right now (only filled when asked for).
    source: str | None = None
    # Whether the server holds it (None: this project follows no server).
    sent: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sent": self.sent,
            "path": self.path,
            "sha256": self.sha256,
            "filename": self.filename,
            "size": self.size,
            "record_id": self.record_id,
            "record_name": self.record_name,
            "field": self.field,
            "volume": self.volume,
            "state": self.state,
            "available": self.available,
            "reason": self.reason,
            "fix": self.fix,
            "source": self.source,
        }


# Where a file is, as one word a person can filter by: the name of the drive
# that holds it (reachable or not), or one of these.
PLACE_SERVER = "server"  # another device added it; only the server has it
PLACE_MISSING = "missing"  # on no drive this project knows, and no server
PLACE_ARRIVING = "arriving"  # a device just sent the record and is uploading it
PLACE_KEPT = "kept"  # its field keeps files on devices, off the host
# Filters that group places.
PLACE_HERE = "here"  # on a drive of this computer that can be read now
PLACE_UNREACHABLE = "unreachable"  # on a drive of this computer that can't
# Whether the server has a file (only while following a server).
PLACE_SENT = "sent"  # the server holds it
PLACE_UNSENT = "unsent"  # on a drive here (readable or not), not on the server
SERVER_STATES = (PLACE_SENT, PLACE_UNSENT)
# Words that mean a kind of place, never a drive: no drive may be called one,
# so a place filter or a destination can't be taken for a drive.
PLACE_WORDS = frozenset(
    {
        PLACE_SERVER,
        PLACE_MISSING,
        PLACE_ARRIVING,
        PLACE_KEPT,
        PLACE_HERE,
        PLACE_UNREACHABLE,
        PROJECT,
    }
)


def place_of(item: FileItem) -> tuple[str, str]:
    """(place, kind) of a file: the drive holding it and whether it can be read
    now (`drive` / `unreachable`), or `server` / `missing`. The one rule for
    where a file is, behind the Files tab's summary, its Where filter and the
    actions that pick files by place."""
    if item.volume:
        return item.volume, ("drive" if item.available else "unreachable")
    if item.state == "remote":
        return PLACE_SERVER, "server"
    if item.state == "arriving":
        return PLACE_ARRIVING, "arriving"
    if item.state == "kept":
        return PLACE_KEPT, "kept"
    return PLACE_MISSING, "missing"


def arriving_location() -> dict[str, Any]:
    """The `location` of a file a device sent a record for and is still
    uploading: the one word and wording for it, wherever it is said."""
    return {
        "volume": None,
        "state": "arriving",
        "available": None,
        "reason": "Uploading: the computer that added it is still sending it.",
        "fix": "",
    }


def kept_location(kind: str | None = None) -> dict[str, Any]:
    """The `location` of a file no drive here holds that stays on the devices
    that have it: its field is set not to upload to the host, or (`kind`, from
    `file_types.kind_of`) the authority doesn't store files of its kind."""
    return {
        "volume": None,
        "state": "kept",
        "available": None,
        "reason": (
            "Kept on devices: this field doesn't upload its files to the host."
            if kind is None
            else f"Stays on the device that has it: {not_taken([kind])}"
        ),
        "fix": "",
    }


def server_state(item: FileItem) -> str | None:
    """Whether the server has a file: `sent`, `unsent` (on a drive here, so it
    goes up once it can be read) or None (not following a server, or not here:
    nothing here can send it, and `place_of` says where it is)."""
    if item.sent is None:
        return None
    if item.sent:
        return PLACE_SENT
    return PLACE_UNSENT if item.volume else None


def in_place(item: FileItem, wanted: str) -> bool:
    """Whether a file is in `wanted`: a drive's name, `server`, `missing`, or
    the groups `here` (any readable drive) and `unreachable`."""
    place, kind = place_of(item)
    if wanted == PLACE_HERE:
        return kind == "drive"
    if wanted == PLACE_UNREACHABLE:
        return kind == "unreachable"
    return place == wanted


class HeldFile(NamedTuple):
    """One file value as a record holds it, read from the database alone (no
    record loaded, nothing named, no drive asked): which record and field,
    the file as written there, and the copy that record points at. (A tuple:
    a list of a big collection makes tens of thousands.)"""

    # The record, its collection and when it was made, each as the database
    # keeps it (a key to group and order by; `record_key` reads an id).
    record_id: Any
    dataset_id: Any
    created_at: Any
    field: str  # the field's name
    sha256: str
    filename: str  # as stored: the name it was added under
    size: int
    volume: str | None  # the copy the record uses (None: none here yet)
    # Drives holding a copy, when the record points at none.
    stored_on: tuple[str, ...] = ()
    on_server: bool = False  # the server said it holds it
    server_lacks: bool = False  # the server said it hasn't got it
    # A search matched it (always true when nothing was searched for).
    found: bool = True
    # Its field is set not to upload to the host: kept on devices.
    kept: bool = False


def record_key(raw: Any) -> str:
    """A record id as the database gave it, as the id is written."""
    if isinstance(raw, str) and len(raw) == 32:
        return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"
    return str(raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw)))


@dataclass
class MovePlan:
    """What moving picked files onto a drive would do."""

    files: int  # files that would be carried from another drive
    bytes: int
    from_server: int  # files only on the server, downloaded straight there
    already_there: int  # a copy is on the drive already: nothing to carry
    # Of `files`, those copied, not moved: records not picked point at the
    # copy they come from, so it stays.
    copied: int = 0
    # Of `already_there`, those whose records point elsewhere now: they will
    # use the copy on the drive (nothing is copied).
    repointed: int = 0
    # Space given back on other drives: copies nothing will point at.
    freed_bytes: int = 0


@dataclass
class PlaceSummary:
    """How much of a selection is in one place."""

    place: str
    kind: str  # drive | unreachable | server | missing
    files: int
    bytes: int
    reason: str = ""  # for an unreachable drive: why, in its own words
    fix: str = ""


def copy_key(item: "FileItem") -> str:
    """A file as stored: its content on the drive its record uses. Two copies
    of the same content are two files (each with its own records)."""
    return f"{item.sha256}@{item.volume or ''}"


@dataclass
class FileListing:
    """One page of a selection's files, with where all of them are."""

    total: int  # files matching (after the place and name filters)
    summary: list[PlaceSummary]  # every file of the selection, by place
    items: list[FileItem]
    # How many files of each kind (file field): {field, files, bytes}.
    kinds: list[dict[str, Any]] = field(default_factory=list)
    # Every file of the selection by whether the server has it
    # (`server_state`: {state, files, bytes}); empty when following none.
    server: list[dict[str, Any]] = field(default_factory=list)
    # For each listed file (by `copy_key`): the records here that use it
    # (each a FileItem: the record, the kind of file, where it sits)...
    uses: dict[str, list[FileItem]] = field(default_factory=dict)
    # ...and how many live records not listed here point at the same copy.
    others: dict[str, int] = field(default_factory=dict)
    # How many files are used by how many records ({records, files}, fewest
    # records first), before narrowing by that: the "used by" pick's choices.
    sharing: list[dict[str, int]] = field(default_factory=list)


@dataclass
class UnavailableGroup:
    """The files a selection holds on one drive that can't be reached."""

    volume: str | None  # None: not recorded on any drive this project knows
    state: str
    reason: str
    fix: str
    files: int
    bytes: int
    records: list[str]  # names of the records affected (first few)
    # What the drive is called, for sentences (`volume` is its key).
    label: str | None = None


@dataclass
class VolumeShare:
    """How much of a plan's reachable files one drive holds."""

    volume: str
    files: int
    bytes: int


@dataclass
class PlannedTable:
    """One table an export will make: its file name and the folder it is written
    in ("" = the top), the kind of record its rows are, how many rows, and its
    columns."""

    name: str
    kind: str
    rows: int
    columns: list[str]
    folder: str = ""
    format: str = "csv"
    shape: str = "rows"
    # The record whose folder it is in (None = the top), and the records that are
    # its rows. Not serialised: the plan already holds them.
    holder_id: str | None = None
    members: list[Any] = field(default_factory=list, repr=False)

    @property
    def path(self) -> str:
        """Where it is in the export, "/"-separated."""
        return f"{self.folder}/{self.name}" if self.folder else self.name

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "folder": self.folder,
            "path": self.path,
            "kind": self.kind,
            "rows": self.rows,
            "columns": self.columns,
            "format": self.format,
            "shape": self.shape,
        }


@dataclass
class FilePlan:
    """What a selection holds and how much of it can be reached now. Built
    before anything is made or opened, so a person is told what is out of
    reach first."""

    items: list[FileItem]
    unavailable: list[UnavailableGroup] = field(default_factory=list)
    # Same content listed twice in one folder, dropped from `items`.
    duplicates_dropped: int = 0
    # Where each record's file value is, for every value (a dropped repeat points
    # at the file that was kept): (record id, field) -> paths, in order. How an
    # export's spreadsheet says where the file is in its folder.
    paths: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    # The records the plan was made from, so a table of them needs no second
    # read of the selection. Never serialised.
    records: list[Any] = field(default_factory=list, repr=False)
    # The tables the selection asks for, beside the files.
    tables: list[PlannedTable] = field(default_factory=list)
    # How many of `items` carry a path and their record's name (they come
    # first): None = all of them. A preview names only the first few; its
    # totals are still of every file.
    named: int | None = None

    def paths_for(self, record_id: str, field_name: str) -> list[str]:
        return self.paths.get((record_id, field_name), [])

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def available(self) -> int:
        return sum(1 for i in self.items if i.available)

    @property
    def bytes(self) -> int:
        return sum(i.size for i in self.items)

    @property
    def available_bytes(self) -> int:
        return sum(i.size for i in self.items if i.available)

    @property
    def to_fetch(self) -> list[FileItem]:
        """Files only on the server (another device added them): an export
        downloads them first, so they don't make it incomplete."""
        return [i for i in self.items if i.state == "remote"]

    @property
    def complete(self) -> bool:
        return self.available + len(self.to_fetch) == self.total

    @property
    def by_volume(self) -> list[VolumeShare]:
        """The drives the reachable files are on, largest first."""
        shares: dict[str, VolumeShare] = {}
        for item in self.items:
            if item.available and item.volume:
                share = shares.setdefault(item.volume, VolumeShare(item.volume, 0, 0))
                share.files += 1
                share.bytes += item.size
        return sorted(shares.values(), key=lambda v: (-v.bytes, v.volume))

    @property
    def link_volume(self) -> str | None:
        """The drive a folder of links goes on: the one holding most of the
        files' bytes, so the least is copied. None when no file is on a drive."""
        shares = self.by_volume
        return shares[0].volume if shares else None

    def summary(self) -> str:
        if self.complete:
            return f"{self.total} file(s), all available."
        parts = []
        for g in self.unavailable:
            where = (
                f"on '{g.label or g.volume}'"
                if g.volume
                else "not stored on any known drive"
            )
            parts.append(f"{g.files} {where} ({g.reason or g.state})")
        return (
            f"{self.total - self.available} of {self.total} file(s) can't be "
            f"reached: {'; '.join(parts)}."
        )

    def to_dict(
        self, include_items: bool = True, offset: int = 0, limit: int | None = None
    ) -> dict[str, Any]:
        """The plan as the API sends it. A big selection's items go in pages
        (`offset`/`limit`) or not at all; the totals and the unreachable groups
        always cover the whole selection."""
        named = self.items if self.named is None else self.items[: self.named]
        shown = named[offset : None if limit is None else offset + limit]
        return {
            "total": self.total,
            "available": self.available,
            "bytes": self.bytes,
            "available_bytes": self.available_bytes,
            "complete": self.complete,
            "link_volume": self.link_volume,
            "by_volume": [
                {"volume": v.volume, "files": v.files, "bytes": v.bytes}
                for v in self.by_volume
            ],
            "duplicates_dropped": self.duplicates_dropped,
            "to_fetch": {
                "files": len(self.to_fetch),
                "bytes": sum(i.size for i in self.to_fetch),
            },
            # Files neither reachable here nor fetchable from a server: what
            # the store lacks (a release's citation is complete only without).
            "missing": {
                "files": self.total - self.available - len(self.to_fetch),
                "bytes": self.bytes
                - self.available_bytes
                - sum(i.size for i in self.to_fetch),
            },
            "tables": [t.to_dict() for t in self.tables],
            "summary": self.summary(),
            "unavailable": [
                {
                    "volume": g.volume,
                    "state": g.state,
                    "reason": g.reason,
                    "fix": g.fix,
                    "files": g.files,
                    "bytes": g.bytes,
                    "records": g.records,
                }
                for g in self.unavailable
            ],
            "items": [i.to_dict() for i in shown] if include_items else [],
        }


@dataclass
class ExportResult:
    dest: str
    # Where it was made: a volume name, or "project". None for a folder chosen
    # by path.
    location: str | None = None
    linked: int = 0  # hard links: the stored file under another name
    copied: int = 0
    unchanged: int = 0  # already in place from an earlier export
    removed: int = 0  # in the earlier export, no longer selected
    tables: int = 0  # tables written beside the files
    # Files left out: not reachable when planned, or gone by the time they were made.
    missing: list[FileItem] = field(default_factory=list)

    @property
    def written(self) -> int:
        return self.linked + self.copied

    def to_dict(self) -> dict[str, Any]:
        return {
            "dest": self.dest,
            "location": self.location,
            "linked": self.linked,
            "copied": self.copied,
            "unchanged": self.unchanged,
            "removed": self.removed,
            "tables": self.tables,
            "missing": [i.to_dict() for i in self.missing],
            "complete": not self.missing,
        }


@dataclass
class ExportInfo:
    """An export folder that is on disk now, for listing and cleaning up."""

    name: str
    location: str  # a volume name, or "project"
    path: str
    files: int
    # Space the folder takes: copies only (a link takes none). None when the
    # folder was made before this was recorded.
    bytes_on_disk: int | None
    linked: int | None
    copied: int | None
    updated: str | None  # ISO time of the last export into it

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class RemoveResult:
    path: str
    removed_files: int
    freed_bytes: int  # what copies gave back; links give back none
    # Files in the folder that the export didn't make (yours): left in place,
    # along with the folder.
    kept_files: int
    folder_removed: bool

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


# --- names ---------------------------------------------------------------


def safe_segment(name: str | None, fallback: str = "_") -> str:
    """One folder or file name that any filesystem takes: unsafe characters
    replaced, no leading/trailing dots or spaces, Windows device names
    refused, and a length cap (keeping a file's extension)."""
    text = _UNSAFE_RE.sub("_", (name or "").strip()).strip(" .")
    if not text:
        return fallback
    stem, dot, ext = text.rpartition(".")
    if not dot or not stem or len(ext) > 12:
        stem, ext = text, ""
    else:
        ext = "." + ext
    if stem.split(".")[0].casefold() in _RESERVED:
        stem = "_" + stem
    if len(stem) + len(ext) > MAX_SEGMENT:
        stem = stem[: max(MAX_SEGMENT - len(ext), 1)].rstrip(" .") or "_"
    return stem + ext


def pluralize(word: str) -> str:
    """ "Selection" -> "Selections", "Study" -> "Studies", "Class" -> "Classes".
    Plain English rules: it names a folder, not a sentence."""
    if not word:
        return word
    lower = word.lower()
    if lower.endswith("y") and len(word) > 1 and lower[-2] not in "aeiou":
        return word[:-1] + "ies"
    if lower.endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    return word + "s"


def group_folder(kind: str) -> str:
    """The folder that gathers the files of every record of one kind in one place
    ("Selection" -> "Selections")."""
    return safe_segment(pluralize(kind), "Files")


def folder_segments(
    parents: dict[str, str | None], names: dict[str, str]
) -> dict[str, str]:
    """A folder name for each record. `parents` maps record id -> its parent's
    id (None at the top) and `names` id -> display name. Records that would
    share a name inside one parent -- compared without regard to case, since
    a Windows or macOS drive does -- each get a short id appended
    ("Recording 3~a1b2c3d4"); the rest keep their plain name. Deterministic
    for a given set of records."""
    by_slot: dict[tuple[str | None, str], list[str]] = {}
    for rid, parent in parents.items():
        by_slot.setdefault(
            (parent, safe_segment(names.get(rid), rid[:8]).casefold()), []
        ).append(rid)
    out: dict[str, str] = {}
    for (_, _), rids in by_slot.items():
        for rid in rids:
            plain = safe_segment(names.get(rid), rid[:8])
            out[rid] = plain if len(rids) == 1 else _tagged(plain, rid[:8])
    return out


def _tagged(name: str, tag: str) -> str:
    """`name~tag`, kept within the length cap."""
    room = MAX_SEGMENT - len(tag) - 1
    return f"{name[:room].rstrip(' .') or '_'}~{tag}"


def file_names_in_folder(
    entries: list[tuple[str, str] | tuple[str, str, str | None]],
) -> tuple[list[str | None], int]:
    """Names for files that share one folder. `entries` is (filename, sha256) or
    (filename, sha256, owner) per file, `owner` being the name of the record the
    file belongs to. Two files with the same name (any case) and different
    content are told apart: by `<owner> - <name>` when every one of them has a
    different owner, otherwise by `~<hash>` before the extension. The same name
    and content twice is one file -- the repeat comes back as None.
    Returns (names, repeats)."""
    groups: dict[str, list[int]] = {}
    for i, entry in enumerate(entries):
        groups.setdefault(safe_segment(entry[0], "file").casefold(), []).append(i)
    names: list[str | None] = [None] * len(entries)
    repeats = 0
    for idxs in groups.values():
        distinct = list(dict.fromkeys(entries[i][1] for i in idxs))
        owners = _owners_of(entries, idxs)
        seen: set[str] = set()
        for i in idxs:
            filename, sha = entries[i][0], entries[i][1]
            plain = safe_segment(filename, "file")
            if sha in seen:
                repeats += 1
                continue
            seen.add(sha)
            if len(distinct) == 1:
                names[i] = plain
            elif owners is not None:
                names[i] = safe_segment(f"{owners[sha]} - {plain}", plain)
            else:
                p = PurePosixPath(plain)
                stem, ext = (p.stem, p.suffix) if p.suffix else (plain, "")
                names[i] = _tagged(stem, sha[:8]) + ext
    return names, repeats


def _owners_of(
    entries: list[tuple[str, str] | tuple[str, str, str | None]], idxs: list[int]
) -> dict[str, str] | None:
    """Each different file's owner, if every one has one and no two share a name
    (so the owner can tell them apart); else None."""
    owner_of: dict[str, str] = {}
    for i in idxs:
        entry = entries[i]
        owner = entry[2] if len(entry) > 2 else None  # type: ignore[misc]
        if not owner:
            return None
        owner_of.setdefault(entry[1], owner)
    if len({o.casefold() for o in owner_of.values()}) != len(owner_of):
        return None
    return owner_of


def join_path(*segments: str) -> str:
    return posixpath.join(*segments) if segments else ""
