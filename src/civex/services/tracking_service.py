"""Tracked drives: files Civex records and uses where they are, never copied.

A drive (an external disk, a network share) whose files are left where they
are is one volume of kind "tracked" (`VolumeConfig`): its path is the drive's
root, where its identity marker (`.civex-volume`) is, and the folders tracked
on it are listed inside it, never as volumes of their own. Civex only ever
reads a tracked drive: the store refuses anything that would write, move or
remove a file there (`VolumeAwareFileObjectStore._mutable`); the marker is the
one file Civex writes on it.

A file becomes a record only once it is fingerprinted (hashed where it is,
read once): the importer does that a batch at a time in the background when
an import keeps its files where they are (`FileImportService`, keep=track),
through `track`. Its path, size and modification time are kept beside its hash
(`tracked_files`); a file whose size or time is not what was hashed is never
used as that content again (`store._tracked_present`, on every use), and
`check` flags it changed, or missing, for the person to decide on. Nothing is
ever removed from the records because a file changed or went.

Identity is the marker, not the path: a drive found at another mount point is
followed by its marker. A drive whose marker is gone shows as missing until
the person picks it by hand (`pick`), which checks it before writing a new
marker. Stopping tracking forgets the files (and, if asked, the records that
held only them); the files stay.

This reads disks on the computer it runs on, so a host serving other people's
projects never offers it (`features.SERVER_PATH_IMPORT`, `offered`).
"""

from __future__ import annotations

import hashlib
import logging
import os
import posixpath
import random
import re
import stat
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from civex import fs_locations
from civex.config import VOLUME_KIND_TRACKED, Config, ConfigStore, VolumeConfig
from civex.domain import features
from civex.domain.dtos import DERIVED_FILE_KEYS, FileRef, VolumeStatus
from civex.domain.exceptions import (
    CopyStopped,
    FeatureUnavailableError,
    NotFoundError,
    ValidationError,
)
from civex.domain.naming import slugify
from civex.repositories.local import tracked_index
from civex.repositories.local.file_store import (
    SUSPECT,
    VolumeAwareFileObjectStore,
    read_marker,
    SAME,
    SHIFTED,
    tracked_match,
    tracked_unchanged,
)
from civex.repositories.local.tracked_index import CHANGED, MISSING, OK, Tracked

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.repositories.protocols import FileReferenceRepository

log = logging.getLogger(__name__)

_CHUNK = 1024 * 1024
#: Files looked at per batch by `check` (and committed together).
CHECK_BATCH = 1000
#: Picking a drive by hand re-hashes a sample of its files first: at most
#: this many, and this many bytes.
SAMPLE_FILES = 8
SAMPLE_BYTES = 256 * 1024**2


@dataclass
class TrackedFolder:
    path: str  # from the drive's root, POSIX ('' = the whole drive)
    files: int = 0
    bytes: int = 0
    changed: int = 0
    missing: int = 0


@dataclass
class TrackedDrive:
    key: str
    label: str
    path: str  # where the drive is now (its configured root, or where its marker was found)
    status: VolumeStatus
    marker: bool  # False: kept without a marker (a drive that won't take one)
    folders: list[TrackedFolder]
    files: int = 0
    bytes: int = 0
    changed: int = 0
    missing: int = 0


@dataclass
class Candidate:
    """A connected drive the person may pick as a tracked drive."""

    path: str
    label: str
    folders_found: int  # how many of the drive's tracked folders are there
    marker: str | None  # the marker found there, if any


@dataclass
class CheckReport:
    looked: int = 0
    ok: int = 0
    changed: int = 0
    missing: int = 0
    back: int = 0  # missing or changed before, as fingerprinted again now
    stopped: bool = False


@dataclass
class UntrackPlan:
    folder: str
    files: int = 0
    bytes: int = 0
    # Records whose every file was only here: removed too when asked.
    records_only_here: int = 0
    records_removed: int = 0
    done: bool = False
    examples: list[str] = field(default_factory=list)


@dataclass
class AcceptReport:
    accepted: int = 0  # files fingerprinted again
    records_moved: int = 0  # records now using the new content
    # Records left on the old content, which is still held elsewhere (another
    # drive, Civex storage, or the host): never switched without the person.
    records_kept: int = 0
    stopped: bool = False


class FileChangedWhileRead(OSError):
    """The file changed while it was being fingerprinted."""


def drive_root(path: Path) -> Path:
    """The root of the drive (mount point) `path` is on."""
    here = Path(os.path.realpath(path))
    while not os.path.ismount(here) and here.parent != here:
        here = here.parent
    return here


def _rel(path: Path, root: Path) -> str:
    rel = os.path.relpath(path, root)
    return "" if rel == "." else Path(rel).as_posix()


def _inside(rel: str, folder: str) -> bool:
    """Whether drive path `rel` is the folder `folder` or in it."""
    return folder == "" or rel == folder or rel.startswith(folder + "/")


class TrackingService:
    def __init__(
        self,
        config: Config,
        config_store: ConfigStore,
        store: VolumeAwareFileObjectStore,
        refs: FileReferenceRepository,
    ) -> None:
        self._config = config
        self._config_store = config_store
        self._store = store
        self._refs = refs
        # Set by `build_context` once the context exists.
        self._app_ctx: AppContext | None = None

    @property
    def _ctx(self) -> AppContext:
        assert self._app_ctx is not None
        return self._app_ctx

    @property
    def _session(self) -> Any:
        return self._store._session

    def offered(self) -> None:
        """Refuse (501) where the host doesn't read disks on its computer: a
        host never reads people's disks."""
        if not features.enabled(self._ctx.features, features.SERVER_PATH_IMPORT):
            raise FeatureUnavailableError(features.SERVER_PATH_IMPORT)

    # -- the drives -----------------------------------------------------------

    def _volumes(self) -> dict[str, VolumeConfig]:
        return self._config.store_config.volumes

    def _key(self, ref: str) -> str:
        key = self._config.store_config.find_volume(ref)
        if key is None or not self._volumes()[key].tracked:
            raise NotFoundError(f"No tracked drive '{ref}'.")
        return key

    def root(self, key: str) -> Path:
        """Where the drive is now."""
        return self._store._resolve_path(self._volumes()[key])

    def drives(self) -> list[TrackedDrive]:
        self.offered()
        return [self._drive(k) for k, vc in self._volumes().items() if vc.tracked]

    def drive(self, ref: str) -> TrackedDrive:
        self.offered()
        return self._drive(self._key(ref))

    def _drive(self, key: str) -> TrackedDrive:
        vc = self._volumes()[key]
        status = self._store.volume_status(key)  # first: finds a moved drive
        out = TrackedDrive(
            key=key,
            label=vc.display,
            path=fs_locations.normalise(str(self.root(key))),
            status=status,
            marker=vc.marker,
            folders=[],
        )
        for folder in vc.folders:
            f = TrackedFolder(folder)
            for state, (n, size) in tracked_index.counts(
                self._session, key, folder
            ).items():
                f.files += n
                f.bytes += size
                if state == CHANGED:
                    f.changed += n
                elif state == MISSING:
                    f.missing += n
            out.folders.append(f)
            out.files += f.files
            out.bytes += f.bytes
            out.changed += f.changed
            out.missing += f.missing
        return out

    def files(
        self,
        ref: str,
        states: list[str] | None = None,
        folder: str = "",
        after: str = "",
        limit: int = 100,
    ) -> list[Tracked]:
        """The drive's tracked files, in path order, a page at a time."""
        self.offered()
        key = self._key(ref)
        for s in states or []:
            if s not in tracked_index.STATES:
                raise ValidationError(f"'{s}' is not a state of a tracked file.")
        return tracked_index.page(
            self._session,
            key,
            states=states or None,
            prefix=folder.strip("/"),
            after=after,
            limit=max(1, min(limit, 1000)),
        )

    # -- starting to track a folder -----------------------------------------

    def _own_folders(self) -> list[str]:
        """The project folder and every store drive's, as real paths."""
        root = self._config.project_root
        out = [os.path.realpath(root)]
        for vc in self._volumes().values():
            if not vc.tracked:
                out.append(os.path.realpath(self._store._resolve_path(vc)))
        return out

    def _refuse_own(self, folder: Path) -> None:
        here = os.path.realpath(folder)
        for own in self._own_folders():
            try:
                common = os.path.commonpath([here, own])
            except ValueError:
                continue
            if common in (here, own):
                raise ValidationError(
                    f"{folder} is Civex's own storage, or holds it: it can't be tracked."
                )

    def status(self, ref: str) -> VolumeStatus:
        return self._store.volume_status(self._key(ref))

    def can_track(self, folder: str) -> None:
        """Refuse a folder that can't be tracked where it is (what `place`
        would refuse), changing nothing."""
        self.offered()
        path = Path(folder).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise ValidationError(f"'{folder}' is not a folder on this computer.")
        self._refuse_own(path)
        self._drive_at(drive_root(path))

    def place(self, folder: str) -> tuple[str, str]:
        """Start tracking `folder` (a folder on this computer): the tracked
        drive it is on, made the first time a folder on that drive is
        tracked, and the folder's path on it. Asking again changes nothing.

        A drive is known by its marker. A drive tracked before whose marker
        is gone is never matched again on its own: it must be picked by hand
        (`pick`)."""
        self.offered()
        path = Path(folder).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise ValidationError(f"'{folder}' is not a folder on this computer.")
        self._refuse_own(path)
        root = drive_root(path)
        rel = _rel(Path(os.path.realpath(path)), root)
        key = self._drive_at(root)
        fresh = self._config_store.load()
        vols = fresh.store_config.volumes
        if key is None:
            key = self._new_drive(root, fresh)
        vc = vols[key]
        if any(_inside(rel, f) for f in vc.folders):
            folders = vc.folders
        else:
            folders = sorted([f for f in vc.folders if not _inside(f, rel)] + [rel])
        vc.folders = folders
        vc.path = fs_locations.normalise(str(root))
        self._config_store.save(fresh)
        self._config.store_config.volumes[key] = vc
        return key, rel

    def _drive_at(self, root: Path) -> str | None:
        """The tracked drive at `root`, if it is one already."""
        marker = read_marker(root)
        where = fs_locations.normalise(str(root))
        for key, vc in self._volumes().items():
            if not vc.tracked:
                continue
            if marker and vc.id == marker:
                return key
            if fs_locations.normalise(str(self.root(key))) == where or vc.path == where:
                if not vc.marker:
                    return key
                if marker != vc.id:
                    # Never matched on its own (it may be another drive at the
                    # same place): the person picks it by hand.
                    raise ValidationError(
                        f"'{vc.display}' was tracked at {where}, and the drive "
                        "there now has no Civex marker. If it is that drive, pick "
                        "it by hand on its page first; if it is another drive, "
                        f"connect '{vc.display}' first."
                    )
        if marker and any(v.id == marker for v in self._volumes().values()):
            raise ValidationError(
                "That drive is one of Civex's storage drives: its folders can't be tracked."
            )
        return None

    def _new_drive(self, root: Path, fresh: Config) -> str:
        """A tracked volume for the drive at `root`, with its marker written
        (the marker already there kept, when another project tracks it). A
        drive that won't take a marker is kept by its path, and logged."""
        vols = fresh.store_config.volumes
        name = (root.name or root.anchor or "drive").strip("/\\:") or "drive"
        label = name if name not in ("", "/") else "This computer"
        base = "tracked-" + (
            re.sub(r"[^a-z0-9_-]+", "-", slugify(label).lower()).strip("-_") or "drive"
        )
        key, n = base, 2
        while (
            key in vols
            or key in fresh.store_config.removed_volumes
            or self._config.store_config.find_volume(key)
        ):
            key = f"{base}-{n}"
            n += 1
        taken = {v.id for v in vols.values() if v.id}
        found = read_marker(root)
        vid = found if found and found not in taken else str(uuid.uuid4())
        vc = VolumeConfig(
            name=key,
            path=fs_locations.normalise(str(root)),
            id=vid,
            kind=VOLUME_KIND_TRACKED,
            label=None if label == key else label,
        )
        vols[key] = vc  # saved, and made live, by `place`
        if found != vid and not self._store.write_tracked_marker(vid, root):
            vc.marker = False
            log.warning(
                "Tracked drive %s: no marker could be written at %s; it is kept "
                "by its path and its tracked folders",
                key,
                root,
            )
        # Taken out of the store's own lists, should they name it.
        fresh.store_config.volume_queue = [
            v for v in fresh.store_config.volume_queue if v != key
        ]
        return key

    # -- fingerprinting ---------------------------------------------------------

    def fingerprint(
        self,
        key: str,
        path: str,
        *,
        stop: Callable[[], bool] | None = None,
        pace: Callable[[int], None] | None = None,
    ) -> Tracked:
        """Hash the file at `path` (from the drive's root) where it is: read
        once, a chunk at a time. A file that changes while it is read is
        refused (`FileChangedWhileRead`): read again later."""
        full = self.root(key) / path
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        before = os.lstat(full)
        if not stat.S_ISREG(before.st_mode):
            raise FileChangedWhileRead(f"{path} is not a file")
        hasher = hashlib.sha256()
        fd = os.open(full, flags)
        with os.fdopen(fd, "rb") as f:
            opened = os.fstat(f.fileno())
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise FileChangedWhileRead(f"{path} was replaced while it was read")
            n = 0
            while chunk := f.read(_CHUNK):
                hasher.update(chunk)
                if pace is not None:
                    pace(len(chunk))
                n += 1
                if stop is not None and n % 16 == 0 and stop():
                    raise CopyStopped("Stopped.")
            after = os.fstat(f.fileno())
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise FileChangedWhileRead(f"{path} changed while it was read")
        return Tracked(path, hasher.hexdigest(), before.st_size, before.st_mtime_ns, OK)

    def track(
        self,
        key: str,
        path: str,
        filename: str,
        *,
        stop: Callable[[], bool] | None = None,
        pace: Callable[[int], None] | None = None,
    ) -> FileRef:
        """Fingerprint a file of the drive and record it as tracked (in this
        transaction: the caller commits it with the records that cite it). A
        file tracked already and as it was then is not read again (one
        missing before is used again); one tracked already but not as it was
        is flagged changed, never fingerprinted again here: the person
        accepts it (`accept`)."""
        known = tracked_index.get(self._session, key, [path]).get(path)
        if known is not None:
            full = self.root(key) / path
            try:
                st = os.lstat(full)
            except OSError:
                st = None
            usable = st is not None and known.state != CHANGED
            usable = usable and str(full) not in SUSPECT
            same = usable and st is not None and tracked_unchanged(st, known)
            shifted = (
                usable
                and not same
                and st is not None
                and self._same_after_shift(key, known, full, st)
            )
            if same or shifted:
                # Its time stays as fingerprinted unless hashing confirmed a
                # shifted one.
                assert st is not None
                when = st.st_mtime_ns if shifted else known.mtime_ns
                back = Tracked(known.path, known.sha256, known.size, when, OK)
                self._store.record_tracked(key, [back])
                return FileRef(known.sha256, filename, known.size, key)
            if st is not None:
                self.flag_changed(key, [known])
                raise FileChangedWhileRead(
                    f"{path} has changed since Civex fingerprinted it: use it as "
                    "it is now on the drive's page"
                )
        row = self.fingerprint(key, path, stop=stop, pace=pace)
        self._store.record_tracked(key, [row])
        return FileRef(row.sha256, filename, row.size, key)

    def _same_after_shift(
        self, key: str, row: Tracked, full: Path, st: os.stat_result
    ) -> bool:
        """A file whose time moved by whole hours (a FAT drive across a time
        zone or summer time change) is the same file only if it still hashes
        to what was fingerprinted."""
        if tracked_match(st, row) != SHIFTED:
            return False
        try:
            return self.fingerprint(key, row.path).sha256 == row.sha256
        except OSError:
            return False

    def flag_changed(self, key: str, rows: list[Tracked]) -> None:
        """These files of the drive are not as fingerprinted: flagged changed,
        and the copies no ok file holds any more forgotten (nothing on the
        drive is touched)."""
        tracked_index.set_state(self._session, key, [r.path for r in rows], CHANGED)
        self._store.forget_tracked_copies(key, {r.sha256 for r in rows})

    # -- checking what is there ---------------------------------------------

    def check(
        self,
        ref: str,
        should_stop: Callable[[], bool] | None = None,
        progress: Callable[[CheckReport], None] | None = None,
        *,
        folder: str = "",
    ) -> CheckReport:
        """Look at every tracked file of the drive (sizes and times only): one
        not as it was fingerprinted is flagged changed, one not there missing;
        one flagged before that is as it was again is used again. Nothing is
        removed from the records. A batch at a time, each committed; a stop
        keeps what was done."""
        self.offered()
        key = self._key(ref)
        status = self._store.volume_status(key)
        if not status.reachable:
            raise ValidationError(
                f"'{self._volumes()[key].display}' can't be read now: "
                f"{status.reason}. {status.fix}".strip()
            )
        report = CheckReport()
        root = self.root(key)
        self._store.flag_suspects()
        for rows in tracked_index.iter_rows(
            self._session, key, prefix=folder.strip("/"), batch=CHECK_BATCH
        ):
            if should_stop is not None and should_stop():
                report.stopped = True
                break
            if not self._check_rows(key, root, rows, report):
                # The drive went while it was looked at: what this batch
                # found is not taken as files gone.
                self._ctx.rollback()
                report.stopped = True
                raise ValidationError(
                    f"'{self._volumes()[key].display}' went away while it was "
                    "checked. Nothing more was flagged; check again once it is back."
                )
            self._ctx.commit()
            if progress is not None:
                progress(report)
        return report

    def _check_rows(
        self, key: str, root: Path, rows: list[Tracked], report: CheckReport
    ) -> bool:
        """Look at one batch; False (nothing changed) when files were not
        found because the drive itself is no longer there."""
        to_state: dict[str, list[str]] = {OK: [], CHANGED: [], MISSING: []}
        shifted: list[Tracked] = []
        rows = list(rows)
        for i, row in enumerate(rows):
            report.looked += 1
            full = root / row.path
            try:
                st = self._store._stat(key, full)
            except OSError:
                now = MISSING
            else:
                moved = False
                if str(full) in SUSPECT:  # read through and found changed
                    now = CHANGED
                    SUSPECT.discard(str(full))
                elif tracked_unchanged(st, row):
                    now = OK
                elif self._same_after_shift(key, row, full, st):
                    now, moved = OK, True  # the same file, hashed
                else:
                    now = CHANGED
                if moved:  # its new time kept, from the final state
                    if row.state == OK:
                        shifted.append(
                            Tracked(row.path, row.sha256, row.size, st.st_mtime_ns, OK)
                        )
                    else:  # back: recorded below with its new time
                        row = rows[i] = Tracked(
                            row.path, row.sha256, row.size, st.st_mtime_ns, row.state
                        )
            if now != row.state:
                to_state[now].append(row.path)
                if now == OK:
                    report.back += 1
            setattr(report, now, getattr(report, now) + 1)
        if any(r.state != MISSING for r in rows if r.path in set(to_state[MISSING])):
            if not self._still_here(key, root):
                return False
        for state, paths in to_state.items():
            if paths:
                tracked_index.set_state(self._session, key, paths, state)
        back = [r for r in rows if r.path in set(to_state[OK])]
        if back or shifted:
            self._store.record_tracked(
                key,
                [Tracked(r.path, r.sha256, r.size, r.mtime_ns, OK) for r in back]
                + shifted,
            )
        gone = {
            r.sha256
            for r in rows
            if r.path in set(to_state[CHANGED] + to_state[MISSING])
        }
        if gone:
            self._store.forget_tracked_copies(key, gone)
        return True

    def _still_here(self, key: str, root: Path) -> bool:
        """The drive is where it was looked at, as itself (its marker, or for
        a drive without one, its root)."""
        vc = self._volumes()[key]
        try:
            if vc.marker:
                return read_marker(root) == vc.id
            return root.is_dir()
        except OSError:
            return False

    # -- a drive whose marker is gone: picked by hand ---------------------------

    def candidates(self, ref: str) -> list[Candidate]:
        """The drives connected now the person may pick for this tracked
        drive, with how many of its tracked folders each holds (a hint only:
        nothing is matched on its own)."""
        self.offered()
        key = self._key(ref)
        vc = self._volumes()[key]
        out: list[Candidate] = []
        for d in fs_locations.mounted_drives():
            root = Path(d.path)
            try:
                found = fs_locations.guarded(
                    f"pick:{root}",
                    lambda r=root: sum((r / f).is_dir() for f in vc.folders),
                )
                marker = fs_locations.guarded(f"pick:{root}#marker", read_marker, root)
            except (fs_locations.Unresponsive, OSError):
                continue
            out.append(
                Candidate(fs_locations.normalise(d.path), d.label, found, marker)
            )
        return out

    def pick(self, ref: str, path: str) -> TrackedDrive:
        """The person says the drive at `path` is this tracked drive. It is
        checked first: some of its tracked files must be there as they were
        fingerprinted, and a sample of those is hashed again; a mismatch
        refuses it. Then it gets a new marker (or, on a drive that won't take
        one, is kept by its path), and every tracked file is looked at
        (`check`) so the changed and missing ones are flagged."""
        self.offered()
        key = self._key(ref)
        vc = self._volumes()[key]
        root = drive_root(Path(path).expanduser())
        if not root.is_dir():
            raise ValidationError(f"'{path}' is not a drive on this computer.")
        marker = read_marker(root)
        other = next(
            (
                v
                for k, v in self._volumes().items()
                if k != key and marker and v.id == marker
            ),
            None,
        )
        if other is not None:
            raise ValidationError(
                f"That drive is '{other.display}' in Civex, not '{vc.display}'."
            )
        self._sample(key, root)
        fresh = self._config_store.load()
        stored = fresh.store_config.volumes[key]
        stored.path = fs_locations.normalise(str(root))
        vc.path = stored.path
        assert vc.id
        if marker and marker != vc.id:
            # Another project's marker (or an old one of this drive): kept, and
            # taken as this drive's id, so neither loses the drive.
            log.warning(
                "Tracked drive %s picked at %s: took its marker %s", key, root, marker
            )
            stored.id = vc.id = marker
            stored.marker = vc.marker = True
        elif self._store._write_marker(root, vc.id):
            stored.marker = vc.marker = True
        else:
            stored.marker = vc.marker = False
            log.warning(
                "Tracked drive %s picked at %s: no marker could be written; kept "
                "by its path and its tracked folders",
                key,
                root,
            )
        self._config_store.save(fresh)
        self.check(key)
        return self._drive(key)

    def _sample(self, key: str, root: Path) -> None:
        """The rule a drive picked by hand must pass before it is trusted: of
        a sample of its tracked files (the first of each folder, then some at
        random), at least one is there as fingerprinted, and every one that
        is hashes to what it did."""
        vc = self._volumes()[key]
        picks: list[Tracked] = []
        for folder in vc.folders:
            picks += tracked_index.page(
                self._session,
                key,
                prefix=folder,
                states=[OK, CHANGED, MISSING],
                limit=1,
            )
        rest = tracked_index.page(self._session, key, limit=500)
        random.shuffle(rest)
        seen = {p.path for p in picks}
        picks += [r for r in rest if r.path not in seen][: SAMPLE_FILES * 4]
        matched = hashed = budget = 0
        for row in picks:
            full = root / row.path
            try:
                st = os.stat(full)
            except OSError:
                continue
            how = tracked_match(st, row)
            if how != SAME and how != SHIFTED:
                continue
            over = hashed >= SAMPLE_FILES or budget + row.size > SAMPLE_BYTES
            if how == SHIFTED and over:
                continue  # a shifted time counts only once hashed
            if how == SAME:
                matched += 1
            if over:
                continue
            got = hashlib.sha256()
            try:
                with full.open("rb") as f:
                    while chunk := f.read(_CHUNK):
                        got.update(chunk)
            except OSError:
                continue
            hashed += 1
            budget += row.size
            if got.hexdigest() != row.sha256:
                raise ValidationError(
                    f"{row.path} on that drive isn't the file Civex fingerprinted, "
                    "so it isn't this drive. Nothing was changed."
                )
            if how == SHIFTED:
                matched += 1
        if matched == 0:
            raise ValidationError(
                "None of the tracked files is on that drive as Civex knew it, so "
                "it isn't this drive. Nothing was changed."
            )

    # -- changed files: the person decides --------------------------------------

    def accept(
        self,
        ref: str,
        paths: list[str],
        should_stop: Callable[[], bool] | None = None,
    ) -> AcceptReport:
        """Use these changed files as they are now: fingerprint each again
        (each committed as it is done). The records that used a file's old
        content follow it to the new content (their history says so) only
        when the old content is held nowhere else: not by another file of a
        tracked drive, not in Civex storage, not on the host. Otherwise they
        keep it, as nothing says they came from this file."""
        self.offered()
        key = self._key(ref)
        rows = tracked_index.get(self._session, key, paths)
        report = AcceptReport()
        for path in paths:
            if should_stop is not None and should_stop():
                report.stopped = True
                break
            row = rows.get(path)
            if row is None or row.state != CHANGED:
                continue
            new = self.fingerprint(key, path, stop=should_stop)
            SUSPECT.discard(str(self.root(key) / path))
            self._store.record_tracked(key, [new])
            self._store.forget_tracked_copies(key, [row.sha256])
            users = [
                p
                for p in self._refs.pointers([row.sha256]).get(row.sha256, [])
                if p.live and p.record_id is not None
            ]
            if users and new.sha256 != row.sha256:
                if self._held_elsewhere(row.sha256):
                    report.records_kept += len(users)
                else:
                    for p in users:
                        self._repoint(
                            str(p.record_id), row.sha256, new, posixpath.basename(path)
                        )
                    report.records_moved += len(users)
            report.accepted += 1
            self._ctx.commit()
        return report

    def _held_elsewhere(self, sha: str) -> bool:
        """Whether content is still held anywhere known: a copy on any drive
        (the drive's own was just forgotten), or the host has it."""
        if self._store.copies([sha]).get(sha):
            return True
        from sqlalchemy import select

        from civex.db.models import ServerFile

        return (
            self._session.execute(
                select(ServerFile.sha256).where(ServerFile.sha256 == sha)
            ).first()
            is not None
        )

    def _repoint(self, record_id: str, old: str, new: Tracked, name: str) -> None:
        rec = self._ctx.record_svc.get(record_id)
        changes: dict[str, Any] = {}
        for key, value in rec.data.items():
            items = value if isinstance(value, list) else [value]
            if not any(isinstance(v, dict) and v.get("sha256") == old for v in items):
                continue
            fixed = [
                {
                    **{k: x for k, x in v.items() if k not in DERIVED_FILE_KEYS},
                    "sha256": new.sha256,
                    "size": new.size,
                }
                if isinstance(v, dict) and v.get("sha256") == old
                else v
                for v in items
            ]
            changes[key] = fixed if isinstance(value, list) else fixed[0]
        if changes:
            self._ctx.record_svc.patch(record_id, changes)

    # -- stopping ---------------------------------------------------------------

    def untrack(
        self,
        ref: str,
        folder: str,
        *,
        remove_records: bool = False,
        dry_run: bool = False,
        should_stop: Callable[[], bool] | None = None,
    ) -> UntrackPlan:
        """Stop tracking a folder of the drive: Civex forgets its files (the
        files themselves stay, untouched). With `remove_records`, the records
        whose every file was only in this folder go too (to Recently deleted,
        restorable). The last folder taken off removes the drive from Civex.
        `dry_run`: say what it would do."""
        self.offered()
        key = self._key(ref)
        vc = self._volumes()[key]
        folder = folder.strip("/")
        if folder not in vc.folders:
            raise NotFoundError(f"'{folder or '/'}' isn't tracked on '{vc.display}'.")
        plan = UntrackPlan(folder)
        only_here: set[str] = set()
        for rows in tracked_index.iter_rows(self._session, key, prefix=folder):
            if should_stop is not None and should_stop():
                raise CopyStopped("Stopped.")
            plan.files += len(rows)
            plan.bytes += sum(r.size for r in rows)
            if len(plan.examples) < 5:
                plan.examples += [r.path for r in rows[: 5 - len(plan.examples)]]
            only_here |= self._records_only_here(key, folder, rows)
            if not dry_run:
                tracked_index.forget(self._session, key, [r.path for r in rows])
                self._store.forget_tracked_copies(key, {r.sha256 for r in rows})
        plan.records_only_here = len(only_here)
        if dry_run:
            return plan
        if remove_records and only_here:
            plan.records_removed = self._ctx.record_svc.delete_many(sorted(only_here))
        fresh = self._config_store.load()
        stored = fresh.store_config.volumes.get(key)
        if stored is not None:
            stored.folders = [f for f in stored.folders if f != folder]
            vc.folders = list(stored.folders)
            if not stored.folders:
                tracked_index.forget_volume(self._session, key)
                del fresh.store_config.volumes[key]
                self._config.store_config.volumes.pop(key, None)
            self._config_store.save(fresh)
        self._ctx.commit()
        plan.done = True
        return plan

    def _records_only_here(
        self, key: str, folder: str, rows: list[Tracked]
    ) -> set[str]:
        """The live records holding these files that hold no file kept
        anywhere but this folder."""
        shas = list({r.sha256 for r in rows})
        records = {
            str(p.record_id)
            for ps in self._refs.pointers(shas).values()
            for p in ps
            if p.live and p.record_id is not None
        }
        if not records:
            return set()
        out: set[str] = set()
        for rec in self._ctx.record_svc.get_many(sorted(records), as_stored=True):
            mine = _shas_of(rec.data)
            if mine and all(self._only_here(key, folder, s) for s in mine):
                out.add(str(rec.id))
        return out

    def _only_here(self, key: str, folder: str, sha: str) -> bool:
        """Whether the content is on this computer only in `folder` of the
        drive (no copy of Civex's own, no file of the drive elsewhere)."""
        for volume, _ in self._store.copies([sha]).get(sha, []):
            if volume != key:
                return False
        holders = tracked_index.paths_of(self._session, key, [sha]).get(sha, [])
        return all(_inside(h.path, folder) for h in holders)


def _shas_of(data: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for value in data.values():
        for v in value if isinstance(value, list) else [value]:
            if isinstance(v, dict) and isinstance(v.get("sha256"), str):
                if "filename" in v:
                    out.add(v["sha256"])
    return out


__all__ = [
    "Candidate",
    "CheckReport",
    "TrackedDrive",
    "TrackedFolder",
    "TrackingService",
    "UntrackPlan",
    "drive_root",
]
