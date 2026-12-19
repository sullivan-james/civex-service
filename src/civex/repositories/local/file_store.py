"""
Volume-aware content-addressed file store.

Files are stored at:
    <volume_path>/<sha256[:2]>/<sha256[2:]>

On write, the store walks the configured queue and picks the first volume that
passes both gates:
  1. Civex allocation: civex_used + incoming_size <= allocated_gb
  2. Physical disk headroom: disk_free > full_below_gb

Each volume also gets a <volume_path>/manifest.jsonl -- one JSON line per
object recording {sha256, filename, size} the first time it's written. Object
paths carry no filename or extension of their own, so this is what makes a
copy of the volume directory self-describing without the database: someone
with only the raw files (no civex install, no DB) can still tell what each
blob originally was.

On read, volumes are searched in definition order. The `volume` field in
FileRef is a fast hint but resolution always falls back to scanning.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import threading
import json
import logging
import os
import shutil
import stat
import re
import time
import uuid
from pathlib import Path

import anyio.to_thread
from typing import (
    TYPE_CHECKING,
    Any,
    AsyncIterable,
    BinaryIO,
    Callable,
    Iterable,
    Iterator,
)

from civex import file_modes, fs_locations
from civex.repositories.local import inventory, tracked_index
from civex.repositories.streaming import pump, release_connection
from civex.processes import (
    pid_alive,
    process_namespace,
    process_start_token,
)
from civex.config import StoreConfig, VolumeConfig
from civex.domain.dtos import (
    RoomSummary,
    VOLUME_OFFLINE,
    VOLUME_ONLINE,
    VOLUME_READONLY,
    VOLUME_RETIRED,
    VOLUME_WRONG_DRIVE,
    DirectUpload,
    ResumedUpload,
    FileCopy,
    FileRef,
    StoredObjectInfo,
    UploadedPart,
    VolumeStatus,
)
from civex.domain.placement import PLACEMENT_FAIL
from civex.domain.transfers import (
    CopyResult,
    ItemFailed,
    TargetFull,
    TransferStopped,
    VolumeNotResponding,
)
from civex.domain.exceptions import (
    CopyStopped,
    AllVolumesFull,
    GCAlreadyRunningError,
    TrackedReadOnlyError,
    UploadBusyError,
    ValidationError,
    VolumeUnavailableError,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

_HEX2_RE = re.compile(r"^[0-9a-f]{2}$")
_HEX62_RE = re.compile(r"^[0-9a-f]{62}$")
_COPY_CHUNK = 1024 * 1024
_RECONCILE_BATCH = 5000
_MANIFEST_READ_LIMIT = 256 * 1024 * 1024  # larger manifests aren't read for names
_LOCATE_CHUNK = 500  # inventory lookups per query
_LOCATE_DISK_FALLBACK = 25  # blobs the inventory doesn't know, looked up on disk

_SCRATCH_DIRNAME = ".tmp"
_MARKER_FILENAME = ".civex-volume"
_GC_LOCK_FILENAME = ".gc.lock"
_TRANSFER_LOCK_FILENAME = ".transfer.lock"
# How long a request waits for another working on the same file's parts, and
# how old a lock file with no readable owner must be to be taken as abandoned.
_UPLOAD_LOCK_WAIT_SECONDS = 300.0
_UPLOAD_LOCK_ABANDONED_SECONDS = 6 * 3600.0
_UPLOAD_PART_STALE_SECONDS = 3600.0  # a part still "being written" for this long is not
_FINISHING = ".finishing"
# A copy that moves no bytes at all for this long is treated as its volume having
# stopped answering (a stuck network write can't be interrupted from outside).
STALL_SECONDS = 60.0
# While a finished write is being flushed to disk (one call that can't report
# progress) a copy may go quiet for size / this rate, if that is longer than
# STALL_SECONDS: a big file on a slow drive can take minutes to flush.
_MIN_SYNC_BYTES_PER_SECOND = 2 * 1024 * 1024
# Long enough that no real GC pass should ever take this long; a lock file
# older than this is assumed to be left behind by a process that crashed
# mid-run rather than one still working, and is reclaimed rather than
# deadlocking every future run.
_GC_LOCK_STALE_SECONDS = 3600


def _probe_root(root: Path) -> tuple[str | None, str | None]:
    """(why `root` can't be used, or None; the volume marker found there).

    Everything here can block on a dead network mount, so callers outside the
    project go through `fs_locations.guarded`."""
    try:
        if not root.exists():
            return f"path missing: {root}", None
        if not root.is_dir():
            return f"not a directory: {root}", None
        if not os.access(root, os.R_OK | os.X_OK):
            return f"not readable: {root}", None
    except OSError as e:  # e.g. a stale mount
        return f"cannot reach {root}: {e}", None
    return None, _read_marker(root)


class _CopyJob:
    """Shared between a copy and whoever is watching it."""

    def __init__(self) -> None:
        self.size = 0
        self.bytes = 0
        self.reused = False
        self.last_progress = time.monotonic()
        self.syncing = False
        self.abort = threading.Event()
        self.error: BaseException | None = None

    def touch(self) -> None:
        self.last_progress = time.monotonic()

    def stall_limit(self) -> float:
        """Seconds without progress before the copy counts as stalled."""
        if self.syncing:
            return max(STALL_SECONDS, self.size / _MIN_SYNC_BYTES_PER_SECOND)
        return STALL_SECONDS


def _hash_file(path: Path, job: _CopyJob | None = None) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_COPY_CHUNK):
            if job is not None:
                if job.abort.is_set():
                    raise TransferStopped()
                job.touch()
            hasher.update(chunk)
    return hasher.hexdigest()


def _read_marker(root: Path) -> str | None:
    """The volume id in `root`'s marker file, or None if there is no valid one."""
    try:
        return str(uuid.UUID((root / _MARKER_FILENAME).read_text("utf-8").strip()))
    except (OSError, ValueError):
        return None


def read_marker(root: Path) -> str | None:
    """The volume id of the marker at `root`, if it has a valid one."""
    return _read_marker(root)


# How far a tracked file's modification time may be from the one it was
# fingerprinted with and still be the same, where times are coarse: FAT keeps
# them to 2 s, exFAT to 10 ms, and network shares round them. A drive that
# keeps exact times (ext4, NTFS, APFS) gets no slack.
MTIME_SLACK_NS = 2_000_000_000
# A time with nothing finer than this is a coarse one: on a drive keeping
# times to the nanosecond (or 100 ns) that is about one file in 100,000.
_COARSE_NS = 10_000_000
# FAT keeps local time: a change of time zone or summer time moves every time
# by whole hours (at most 14).
MAX_SHIFT_HOURS = 14
_HOUR_NS = 3_600_000_000_000
SAME, SHIFTED, DIFFERENT = "same", "shifted", "different"


def tracked_match(st: os.stat_result, row: tracked_index.Tracked) -> str:
    """The one comparison of a tracked file with what was fingerprinted:
    SAME (a regular file of the same size and time, the time within
    `MTIME_SLACK_NS` where times are coarse), SHIFTED (the same size, its time
    off by whole hours: the same file only if hashing it says so) or
    DIFFERENT (another size is always a change)."""
    if not stat.S_ISREG(st.st_mode) or st.st_size != row.size:
        return DIFFERENT
    coarse = st.st_mtime_ns % _COARSE_NS == 0 or row.mtime_ns % _COARSE_NS == 0
    slack = MTIME_SLACK_NS if coarse else 0
    off = abs(st.st_mtime_ns - row.mtime_ns)
    if off <= slack:
        return SAME
    hours = round(off / _HOUR_NS)
    if 1 <= hours <= MAX_SHIFT_HOURS and abs(off - hours * _HOUR_NS) <= slack:
        return SHIFTED
    return DIFFERENT


def tracked_unchanged(st: os.stat_result, row: tracked_index.Tracked) -> bool:
    """Whether a tracked file may be used as it was fingerprinted without
    hashing it (`tracked_match` is SAME). A shifted one waits for a check."""
    return tracked_match(st, row) == SAME


class TrackedFileChanged(FileNotFoundError):
    """A tracked file's content is not what was fingerprinted (found when it
    was read through): to the reader, this content isn't here."""


# Tracked files found changed while read, though their size and time were
# not (paths): this process never uses them as their content again, and the
# drive's next check flags them.
SUSPECT: set[str] = set()

# Tracked drives found by their marker away from their configured path (id ->
# root), and when one was last looked for and not found.
_FOLLOWED: dict[str, Path] = {}
_FOLLOW_MISSED: dict[str, float] = {}
_FOLLOW_RETRY_SECONDS = 15.0


class _CheckedRead:
    """A tracked file opened for reading: read through from the start, its
    bytes are hashed, and reaching the end with other content than the one
    asked for is an error (a file changed in a way its size and time don't
    show). A read anywhere but where the hashing got to (parts read out of
    order) leaves the check to the receiver."""

    def __init__(self, f: BinaryIO, sha256: str, where: str, size: int) -> None:
        self._f = f
        self._sha = sha256
        self._where = where
        self._size = size
        self._hash: Any = hashlib.sha256()
        self._pos = 0  # bytes hashed
        self._at = 0  # where the next read starts

    def _saw(self, data: bytes | memoryview) -> None:
        at, self._at = self._at, self._at + len(data)
        if self._hash is None:
            return
        if at != self._pos:
            self._hash = None
            return
        if len(data):
            self._hash.update(data)
            self._pos += len(data)
            if self._pos < self._size:
                return
        digest, self._hash = self._hash.hexdigest(), None
        if digest != self._sha:
            # Not used as this content again (`_tracked_present`) until a
            # check flags it changed for the person.
            SUSPECT.add(self._where)
            raise TrackedFileChanged(
                f"{self._where} has changed since Civex fingerprinted it"
            )

    def read(self, n: int = -1) -> bytes:
        if n == 0:
            return b""
        data = self._f.read(n)
        self._saw(data)
        if n < 0:
            self._saw(b"")
        return data

    def readinto(self, buf: Any) -> int:
        if not len(buf):
            return 0
        got = self._f.readinto(buf)  # type: ignore[attr-defined]
        self._saw(memoryview(buf)[:got])
        return got

    def seek(self, offset: int, whence: int = 0) -> int:
        self._at = self._f.seek(offset, whence)
        return self._at

    def __getattr__(self, name: str) -> Any:
        return getattr(self._f, name)

    def __iter__(self) -> Iterator[bytes]:
        while chunk := self.read(_COPY_CHUNK):
            yield chunk

    def __enter__(self) -> _CheckedRead:
        return self

    def __exit__(self, *exc: object) -> None:
        self._f.close()


def _within(path: str, folder: str) -> bool:
    """Whether real path `path` is `folder` or inside it."""
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # different drives (Windows)
        return False


def _drive_roots() -> list[Path]:
    """The roots of the drives connected now (best effort)."""
    try:
        return [Path(d.path) for d in fs_locations.mounted_drives()]
    except OSError:
        return []


_OWNER: dict[int, str] = {}


def _owner_string() -> str:
    """Who holds a lock or marker: this process's id, its start time and the
    namespace its id is in (`pid|start|namespace`)."""
    pid = os.getpid()
    if pid not in _OWNER:
        _OWNER[pid] = f"{pid}|{process_start_token(pid) or ''}|{process_namespace()}"
    return _OWNER[pid]


def _owner_alive(owner: str) -> bool:
    """Whether the process `owner` names is still the one running: its id is in
    use and, where its start time can be read, is the same one. An owner from
    another pid namespace or host (containers sharing a volume) cannot be
    judged from here: it counts as alive, and only the age cutoff frees it."""
    pid_text, _, rest = owner.partition("|")
    token, _, namespace = rest.partition("|")
    if namespace and namespace != process_namespace():
        return True
    try:
        pid = int(pid_text)
    except ValueError:
        return False
    if not pid_alive(pid):
        return False
    if token:
        now = process_start_token(pid)
        if now is not None and now != token:
            return False  # a different process now has that id
    return True


class VolumeAwareFileObjectStore:
    supports_parts = True
    _deferred: list[tuple[str, str, int]] | None = None

    def __init__(
        self,
        store_config: StoreConfig,
        project_root: Path,
        session: Session | None = None,
    ) -> None:
        """With a `session`, per-volume usage is read from the
        `stored_objects` inventory table (see db.models.StoredObject) rather
        than by walking the volume, and survives across requests. Without
        one (standalone use, tests), usage falls back to a cached directory
        walk."""
        self._cfg = store_config
        self._root = project_root
        self._session = session
        self._used_cache: dict[str, int] = {}
        self._bootstrapped: set[str] = set()

    # ------------------------------------------------------------------
    # Protocol implementation
    # ------------------------------------------------------------------

    def put(
        self, data: bytes, original_filename: str, collection_id: str | None = None
    ) -> FileRef:
        sha256 = hashlib.sha256(data).hexdigest()
        size = len(data)

        # Content already stored is reused (idempotent), unless the collection
        # has a home without a copy: a home keeps every file its collection
        # uses, so a copy is written there (and only there).
        home = self._home(collection_id)
        writing_home = home is not None and self._can_write(home, size)[0]
        existing = self._existing_copy(
            sha256, collection_id, writing_to=home if writing_home else None
        )
        if existing is not None:
            return self._reuse(existing, sha256, original_filename, size)
        stored_elsewhere = self._any_copy(sha256) is not None
        candidates = (
            [home]
            if stored_elsewhere and home
            else self._write_candidates(collection_id)
        )

        reasons: list[str] = []
        for vol_name in candidates:
            can, reason = self._can_write(vol_name, size)
            if not can:
                reasons.append(f"{vol_name}: {reason}")
                continue

            try:
                tmp_path = self._scratch_path(vol_name)
            except VolumeUnavailableError as e:
                reasons.append(f"{vol_name}: {e}")
                continue
            dest = self._object_path(sha256, vol_name)
            try:
                # Written to a scratch file and renamed into place, same as
                # put_stream() -- a write that fails partway (e.g. ENOSPC)
                # never leaves a truncated/corrupt blob sitting at the
                # content-addressed path, since dest is only ever created by
                # an atomic same-filesystem rename.
                tmp_path.write_bytes(data)
                dest.parent.mkdir(exist_ok=True)
                file_modes.replace(tmp_path, dest)
            except OSError as e:
                tmp_path.unlink(missing_ok=True)
                if e.errno == errno.ENOSPC:
                    reasons.append(f"{vol_name}: no space left on device")
                    continue
                raise VolumeUnavailableError(
                    f"Cannot write to volume '{vol_name}': {e}"
                ) from e

            self._register(vol_name, sha256, size)
            self._append_manifest_best_effort(vol_name, sha256, original_filename, size)
            return FileRef(
                sha256=sha256,
                filename=original_filename,
                size=size,
                volume=vol_name,
            )

        if stored_elsewhere:  # the home couldn't take its copy: the file is stored
            copy = self._any_copy(sha256)
            assert copy is not None
            return self._reuse(copy, sha256, original_filename, size)
        raise self._all_volumes_full(size, reasons, collection_id)

    def _open_scratch_released(
        self, size_hint: int | None, collection_id: str | None
    ) -> tuple[str, Path]:
        """`_open_scratch`, then the transaction it may have opened ended
        (`AppContext.outside_transaction`) before the body is read."""
        opened = self._open_scratch(size_hint, collection_id)
        release_connection(self._session)
        return opened

    async def put_stream(
        self,
        chunks: AsyncIterable[bytes],
        original_filename: str,
        size_hint: int | None = None,
        collection_id: str | None = None,
    ) -> FileRef:
        """Stream-write `chunks` straight to disk, hashing incrementally so
        the full content never has to fit in memory at once -- unlike put(),
        which needs the whole object in a single `bytes` up front. Chunks
        are written to a scratch file on the chosen volume and the file is
        renamed into its content-addressed path once the digest is known;
        same-filesystem rename is atomic, so a reader can never observe a
        partially-written object at its final path.

        Unlike put(), volume selection can't fall back mid-stream: once
        bytes have been consumed from `chunks` (typically a live HTTP
        request body), they can't be replayed against a different volume.
        `size_hint` (e.g. a Content-Length header), when known upfront,
        still lets the allocation/headroom gate reject an unsuitable volume
        before a single byte is written; without it, running out of space
        partway through fails the upload outright instead of retrying on
        the next volume in queue.
        """
        # The disk and the database are used on worker threads, one step at a
        # time: a slow volume or a slow lookup never stops the event loop.
        vol_name, tmp_path = await anyio.to_thread.run_sync(
            self._open_scratch_released, size_hint, collection_id
        )
        hasher = hashlib.sha256()
        size = 0
        try:
            with tmp_path.open("wb") as f:

                def write(data: bytes | bytearray) -> None:
                    hasher.update(data)
                    f.write(data)

                size = await pump(chunks, write)
        except BaseException as e:
            tmp_path.unlink(missing_ok=True)
            if isinstance(e, OSError):
                raise self._write_error(vol_name, e, size, streamed=True) from e
            raise
        return await anyio.to_thread.run_sync(
            self._finalize,
            vol_name,
            tmp_path,
            hasher.hexdigest(),
            size,
            original_filename,
            collection_id,
        )

    # -- a big file in parts (`file_parts`) -------------------------------------
    #
    # A file too big for one request goes in numbered parts, several at a time.
    # They are written at their place in one scratch file (`<sha>.upload/data`,
    # made at its full size at the start); a part that arrived whole leaves a
    # marker (`<n>.done`), so after an interruption `begin_parts` says which
    # parts are held and only the rest are sent. `finish_parts` reads the file
    # once to check the hash, then renames it into place like any other write.

    def _upload_dir(self, sha256: str) -> tuple[str, Path] | None:
        for name, vc in self._cfg.volumes.items():
            d = self._resolve_path(vc) / _SCRATCH_DIRNAME / f"{sha256}.upload"
            if d.is_dir():
                return name, d
        return None

    @staticmethod
    def _part_meta(d: Path) -> dict[str, int]:
        try:
            meta = json.loads((d / "meta.json").read_text())
            return {"size": int(meta["size"]), "part_size": int(meta["part_size"])}
        except (OSError, ValueError, KeyError) as e:
            raise ValidationError("That upload was not begun here") from e

    @staticmethod
    def _parts_done(d: Path) -> list[int]:
        return sorted(
            int(f.name[:-5]) for f in d.glob("*.done") if f.name[:-5].isdigit()
        )

    def _upload_lock_path(self, sha256: str) -> Path:
        """Beside the file's `<sha>.upload` scratch, on the first volume: the
        store's root may be private to one process (a host gives each its
        own), a volume is what every process of the store shares."""
        vc = next(iter(self._cfg.volumes.values()))
        scratch = self._resolve_path(vc) / _SCRATCH_DIRNAME
        try:
            scratch.mkdir(exist_ok=True)
        except FileNotFoundError:
            # The volume is not there (never written to, or unplugged): the
            # volume's root is not recreated for a lock, and nothing can be
            # written to it meanwhile, so the store's own root will do.
            scratch = self._root / "_civex" / "uploads"
            scratch.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise VolumeUnavailableError(f"Cannot work on the first volume: {e}") from e
        return scratch / f"{sha256}.lock"

    @contextlib.contextmanager
    def _upload_lock(self, sha256: str) -> Iterator[None]:
        """One request at a time begins or finishes the parts of one file, in
        every process and on every platform: a lock file made with O_EXCL (no
        fcntl/msvcrt), naming its owner (process id and start time, so a
        process id that has been reused is not mistaken for the owner). A lock
        whose owner has gone (or that is very old) is taken over, by one
        waiter at a time (`_take_over`); a request waits for a live one, then
        gives up with a retryable error. (Windows: a file being deleted
        refuses a new one with PermissionError, which is "held" too.)"""
        path = self._upload_lock_path(sha256)
        deadline = time.monotonic() + _UPLOAD_LOCK_WAIT_SECONDS
        next_check = 0.0
        pause = 0.01
        while True:
            try:
                fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except (FileExistsError, PermissionError):
                now = time.monotonic()
                if now >= next_check:  # looked at now and then, not at every try
                    next_check = now + 1.0
                    if self._take_over(path):
                        next_check = 0.0
                        continue
                if now > deadline:
                    raise UploadBusyError(
                        "Another upload of this file is busy: try again"
                    ) from None
                time.sleep(pause)
                pause = min(pause * 2, 0.25)
                continue
            try:
                os.write(fd, _owner_string().encode())
            finally:
                os.close(fd)
            break
        try:
            yield
        finally:
            for _ in range(40):  # Windows: briefly refused while someone reads it
                try:
                    path.unlink(missing_ok=True)
                    break
                except PermissionError:
                    time.sleep(0.05)

    def _take_over(self, path: Path) -> bool:
        """Remove `path` if its owner is gone. One waiter at a time looks and
        removes (under a short guard file made the same way), so a waiter
        never removes the fresh lock another has just made after the stale one
        went: while the stale file is there nobody else can create the lock,
        and only the guard's holder removes it. Returns whether it removed
        one."""
        guard = path.with_name(path.name + ".takeover")
        try:
            os.close(os.open(str(guard), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except (FileExistsError, PermissionError):
            with contextlib.suppress(OSError):
                if time.time() - guard.stat().st_mtime > 30:  # its holder died
                    guard.unlink()
            return False
        try:
            if not self._upload_lock_abandoned(path):
                return False
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
            return True
        finally:
            for _ in range(40):
                try:
                    guard.unlink(missing_ok=True)
                    break
                except PermissionError:
                    time.sleep(0.05)

    @staticmethod
    def _marker_live(path: Path, max_age: float) -> bool:
        """Whether a marker file names a process that is still there (the one
        that made it, not another that has its id now) and is not older than
        `max_age`: otherwise it was left by one that died."""
        try:
            age = time.time() - path.stat().st_mtime
        except OSError:
            return False
        try:
            owner = path.read_text().strip()
        except OSError:
            return age < 60
        if not owner:
            return age < 60  # just made, not written yet: live
        return _owner_alive(owner) and age < max_age

    def _upload_lock_abandoned(self, path: Path) -> bool:
        try:
            age = time.time() - path.stat().st_mtime
        except OSError:
            return False  # released meanwhile: the next try takes it
        try:
            owner = path.read_text().strip()
        except OSError:
            return False
        if not owner:
            # Just made and not written yet: abandoned only if old.
            return age > 60
        return not _owner_alive(owner) or age > _UPLOAD_LOCK_ABANDONED_SECONDS

    def begin_parts(
        self,
        sha256: str,
        size: int,
        part_size: int,
        collection_id: str | None = None,
    ) -> tuple[int, list[int]]:
        """Begin (or pick up) receiving `sha256`'s `size` bytes in parts of
        `part_size`: the part size in force and the numbers of the parts
        already held. An upload begun for another size starts again. Two
        requests for one file never begin it twice (the second finds the
        first's and picks it up)."""
        with self._upload_lock(sha256):
            return self._begin_parts(sha256, size, part_size, collection_id)

    def _begin_parts(
        self,
        sha256: str,
        size: int,
        part_size: int,
        collection_id: str | None,
    ) -> tuple[int, list[int]]:
        found = self._upload_dir(sha256)
        if found is not None:
            meta: dict[str, int] = {}
            if (found[1] / "meta.json").exists():
                meta = self._part_meta(found[1])
            if meta.get("size") == size:
                return meta["part_size"], self._parts_done(found[1])
            shutil.rmtree(found[1], ignore_errors=True)
        reasons: list[str] = []
        for vol_name in self._write_candidates(collection_id):
            can, reason = self._can_write(vol_name, size)
            if not can:
                reasons.append(f"{vol_name}: {reason}")
                continue
            try:
                d = self._scratch_path(vol_name).parent / f"{sha256}.upload"
                d.mkdir(exist_ok=True)
                with (d / "data").open("wb") as f:
                    f.truncate(size)
                # Whole or absent: the upload exists once its meta does.
                tmp = d / f"meta.json.{uuid.uuid4().hex}.tmp"
                tmp.write_text(json.dumps({"size": size, "part_size": part_size}))
                os.replace(tmp, d / "meta.json")
            except (OSError, VolumeUnavailableError) as e:
                reasons.append(f"{vol_name}: {e}")
                continue
            return part_size, []
        raise self._all_volumes_full(size, reasons, collection_id)

    async def put_part(
        self, sha256: str, number: int, chunks: AsyncIterable[bytes]
    ) -> None:
        """Write part `number` (from 1) where it belongs. The bytes must be
        exactly the part's length; a part sent again replaces the one held.
        The disk and the database are used on worker threads."""
        run = anyio.to_thread.run_sync
        begun = await run(self._begin_part_released, sha256, number)
        if begun in ("drain", "finished"):
            if begun == "drain":
                async for _ in chunks:  # finished by another request: nothing to do
                    pass
            return
        assert isinstance(begun, tuple)
        vol, d, offset, want, writing = begun
        try:
            got = 0
            try:
                with (d / "data").open("r+b") as f:
                    f.seek(offset)
                    got = await pump(chunks, f.write, limit=want)
            except FileNotFoundError:
                if await run(self._any_copy, sha256) is not None:
                    return  # the file was finished while this part was on its way
                raise ValidationError("That upload was not begun here") from None
            except OSError as e:
                raise self._write_error(vol, e, got, streamed=True) from e
            if got != want:
                raise ValidationError(f"Part {number} is {got} bytes, not {want}")
            await run(self._end_part, sha256, d, number)
        finally:
            with contextlib.suppress(OSError):
                await run(lambda: writing.unlink(missing_ok=True))

    def _begin_part_released(self, sha256: str, number: int) -> Any:
        begun = self._begin_part(sha256, number)
        release_connection(self._session)
        return begun

    def _begin_part(self, sha256: str, number: int) -> Any:
        """The first half of `put_part`: "drain" (finished by another request,
        read the body and say nothing), "finished", or where the bytes go
        (volume, directory, offset, length, the marker that says a part is
        being written)."""
        found = self._upload_dir(sha256)
        if found is None:
            if self._any_copy(sha256) is not None:
                return "drain"
            raise ValidationError("That upload was not begun here")
        d = found[1]
        meta = self._part_meta(d)
        size, part_size = meta["size"], meta["part_size"]
        count = max(1, -(-size // part_size))
        if not 1 <= number <= count:
            raise ValidationError(f"There is no part {number} (1 to {count})")
        offset = (number - 1) * part_size
        want = min(part_size, size - offset)
        # A marker says a part is being written (a finish does not hash and
        # store the file under it); a finish says so too (no part is written
        # under it). Each sets its own, then looks for the other's, so one of
        # them always sees the other and backs off, retryably.
        writing = d / f"{number}.writing.{uuid.uuid4().hex}"
        try:
            writing.write_text(_owner_string())
        except FileNotFoundError:
            if self._any_copy(sha256) is not None:
                return "finished"
            raise ValidationError("That upload was not begun here") from None
        try:
            if self._marker_live(d / _FINISHING, _UPLOAD_LOCK_ABANDONED_SECONDS):
                raise UploadBusyError("The file is being finished: try again")
            (d / f"{number}.done").unlink(missing_ok=True)
        except BaseException:
            with contextlib.suppress(OSError):
                writing.unlink(missing_ok=True)
            raise
        return found[0], d, offset, want, writing

    def _end_part(self, sha256: str, d: Path, number: int) -> None:
        try:
            (d / f"{number}.done").touch()
        except FileNotFoundError:
            if self._any_copy(sha256) is None:
                raise ValidationError("That upload was not begun here") from None

    def finish_parts(
        self,
        sha256: str,
        size: int,
        original_filename: str,
        collection_id: str | None = None,
    ) -> FileRef:
        """Check every part is held and the whole hashes to `sha256` (one
        read), then store it. A whole that does not hash to it is dropped.
        Idempotent: the file already stored (a retry whose answer was lost, or
        another request that finished it first) is success; one finish at a
        time per file, the others wait and find it stored. While it runs no
        part is written, and it does not start while one is."""
        with self._upload_lock(sha256):
            found = self._upload_dir(sha256)
            if found is None:
                copy = self._any_copy(sha256)
                if copy is not None:
                    return self._reuse(copy, sha256, original_filename, size)
                raise ValidationError("That upload was not begun here")
            vol_name, d = found
            finishing = d / _FINISHING
            finishing.write_text(_owner_string())
            try:
                if any(
                    self._marker_live(w, _UPLOAD_PART_STALE_SECONDS)
                    for w in d.glob("*.writing.*")
                ):
                    raise UploadBusyError("A part is being written: try again")
                return self._finish_held(
                    sha256, size, original_filename, collection_id, vol_name, d
                )
            finally:
                with contextlib.suppress(OSError):
                    finishing.unlink(missing_ok=True)

    def _finish_held(
        self,
        sha256: str,
        size: int,
        original_filename: str,
        collection_id: str | None,
        vol_name: str,
        d: Path,
    ) -> FileRef:
        meta = self._part_meta(d)
        if meta["size"] != size:
            raise ValidationError(f"The upload is for {meta['size']} bytes, not {size}")
        count = max(1, -(-size // meta["part_size"]))
        missing = sorted(set(range(1, count + 1)) - set(self._parts_done(d)))
        if missing:
            raise ValidationError(f"Parts missing: {missing[:10]}")
        if _hash_file(d / "data") != sha256:
            shutil.rmtree(d, ignore_errors=True)
            raise ValidationError("The content does not match that hash")
        ref = self._finalize(
            vol_name, d / "data", sha256, size, original_filename, collection_id
        )
        shutil.rmtree(d, ignore_errors=True)
        return ref

    def put_chunks(
        self,
        chunks: Iterable[bytes],
        original_filename: str,
        size_hint: int | None = None,
        collection_id: str | None = None,
        volume: str | None = None,
    ) -> FileRef:
        """`put_stream` for chunks that arrive in this thread (a download from
        the server): written straight to a scratch file on the drive they go
        to, hashed as they come, then renamed into place, so each byte is
        written once. `volume` names the drive, else the collection's."""
        vol_name, tmp_path = self._open_scratch(size_hint, collection_id, volume)
        hasher = hashlib.sha256()
        size = 0
        try:
            with tmp_path.open("wb") as f:
                for chunk in chunks:
                    if not chunk:
                        continue
                    hasher.update(chunk)
                    f.write(chunk)
                    size += len(chunk)
        except BaseException as e:
            tmp_path.unlink(missing_ok=True)
            if isinstance(e, OSError):
                raise self._write_error(vol_name, e, size, streamed=True) from e
            raise
        return self._finalize(
            vol_name,
            tmp_path,
            hasher.hexdigest(),
            size,
            original_filename,
            collection_id,
        )

    def put_path(
        self,
        path: Path,
        original_filename: str | None = None,
        collection_id: str | None = None,
        volume: str | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> FileRef:
        """Store a file from disk by copying it in fixed-size chunks, so a
        multi-GB file never has to fit in memory (put(path.read_bytes())
        would). Unlike put_stream, the source is replayable, so a volume that
        runs out of space partway through falls through to the next one.
        `volume` names the one drive to write to (a person chose it, e.g. a
        file downloaded to be moved there), instead of the collection's."""
        name = original_filename or path.name
        size = path.stat().st_size
        reasons: list[str] = []
        candidates = [volume] if volume else self._write_candidates(collection_id)
        for vol_name in candidates:
            can, reason = self._can_write(vol_name, size)
            if not can:
                reasons.append(f"{vol_name}: {reason}")
                continue
            try:
                tmp_path = self._scratch_path(vol_name)
            except VolumeUnavailableError as e:
                reasons.append(f"{vol_name}: {e}")
                continue
            hasher = hashlib.sha256()
            written = 0
            try:
                with path.open("rb") as src, tmp_path.open("wb") as dst:
                    while chunk := src.read(_COPY_CHUNK):
                        if stop is not None and stop():
                            raise CopyStopped(f"Stopped copying {name}.")
                        hasher.update(chunk)
                        dst.write(chunk)
                        written += len(chunk)
            except CopyStopped:
                tmp_path.unlink(missing_ok=True)
                raise
            except OSError as e:
                tmp_path.unlink(missing_ok=True)
                if e.errno == errno.ENOSPC:
                    reasons.append(f"{vol_name}: no space left on device")
                    continue
                raise self._write_error(vol_name, e, written, streamed=False) from e
            return self._finalize(
                vol_name, tmp_path, hasher.hexdigest(), written, name, collection_id
            )
        raise self._all_volumes_full(size, reasons, collection_id)

    # -- shared write plumbing -------------------------------------------

    # -- placement and dedup: one place each ------------------------------

    def _write_candidates(self, collection_id: str | None) -> list[str]:
        """The volumes to try for a new write, in order. A collection with a
        placement tries its home first -- which need not be in the general
        write queue -- then, unless it is set to fail, the queue. Everything
        that picks a volume for new content calls this."""
        # A tracked drive is never written to, whatever the settings say.
        queue = [v for v in self._cfg.volume_queue if not self.is_tracked(v)]
        place = self._cfg.placement.get(collection_id) if collection_id else None
        if (
            place is None
            or place.volume not in self._cfg.volumes
            or self.is_tracked(place.volume)
        ):
            return queue
        if place.on_unavailable == PLACEMENT_FAIL:
            return [place.volume]
        return [place.volume, *(v for v in queue if v != place.volume)]

    def _all_volumes_full(
        self, size: int | None, reasons: list[str], collection_id: str | None
    ) -> AllVolumesFull:
        place = self._cfg.placement.get(collection_id) if collection_id else None
        fail = place is not None and place.on_unavailable == PLACEMENT_FAIL
        what = f" for {size / 1_048_576:.1f} MB" if size else ""
        head = (
            f"This collection's home volume '{place.volume}' can't take the file"
            f"{what}, and the collection is set to fail rather than use another volume."
            if fail and place is not None
            else f"No volume in queue has space{what}."
        )
        return AllVolumesFull(f"{head} " + "; ".join(reasons))

    def _existing_copy(
        self,
        sha256: str,
        collection_id: str | None = None,
        writing_to: str | None = None,
    ) -> tuple[str, Path | None] | None:
        """A copy to reuse instead of storing the content again, or None to
        store it. The one dedup rule: content already stored is reused where
        it is, except that a collection's home keeps a copy of every file the
        collection uses, so content stored elsewhere is written again when it
        is being written to that home (`writing_to`) and the home has none.
        `path` is None when the copy is on a volume that can't be reached right
        now: the same content is not copied onto another volume just because
        the first one is unplugged."""
        copy = self._any_copy(sha256)
        if copy is None:
            return None
        home = self._home(collection_id)
        if home is None or copy[0] == home:
            return copy
        on_home = self._copy_on(sha256, home)
        if on_home is not None:
            return on_home
        return None if writing_to == home else copy

    def _any_copy(self, sha256: str) -> tuple[str, Path | None] | None:
        """A copy of this content to reuse: one to read, else one recorded on
        a volume that can't be reached right now (path None). Civex's own
        copies only: a file on a tracked drive is the person's, and may change
        or go, so content asked to be stored is stored."""
        return self._locate(sha256, tracked=False) or self._offline_copy(
            sha256, tracked=False
        )

    def _copy_on(self, sha256: str, volume: str) -> tuple[str, Path | None] | None:
        """The copy on that volume, if the inventory records one (or, with no
        inventory, it is on disk); path None when the volume can't be reached."""
        if self.is_tracked(volume):
            return None
        if self._session is not None:
            if volume not in dict(self.copies([sha256]).get(sha256, [])):
                return None
            if not self.volume_status(volume).reachable:
                return volume, None
        path = self._object_path(sha256, volume)
        return (volume, path) if path.exists() else None

    def _home(self, collection_id: str | None) -> str | None:
        """The collection's home drive, if it has one that exists."""
        return self._cfg.homes().get(collection_id) if collection_id else None

    def _offline_copy(
        self, sha256: str, *, tracked: bool = True
    ) -> tuple[str, None] | None:
        """A copy recorded on a volume that can't be reached now, when no
        reachable volume is recorded to hold one (a recorded copy on a
        reachable volume that isn't there is a stale row, not "unplugged")."""
        if self._session is None:
            return None
        rows = [v for v, _ in self.copies([sha256]).get(sha256, [])]
        if not tracked:
            rows = [v for v in rows if not self.is_tracked(v)]
        if any(self.volume_status(v).reachable for v in rows):
            return None
        return (rows[0], None) if rows else None

    def _reuse(
        self,
        existing: tuple[str, Path | None],
        sha256: str,
        filename: str,
        size: int,
    ) -> FileRef:
        volume, path = existing
        if path is not None and not self.is_tracked(volume):
            self._touch(path)  # refreshes mtime, so GC's grace period protects it
        return FileRef(sha256=sha256, filename=filename, size=size, volume=volume)

    def _scratch_path(self, vol_name: str) -> Path:
        """A fresh scratch path on `vol_name`. Creates only the scratch
        directory itself, never the volume root: if the volume went away
        after `_can_write` checked it, this fails instead of quietly
        recreating the root on the parent filesystem."""
        self._mutable(vol_name)
        scratch_dir = self._resolve_path(self._cfg.volumes[vol_name]) / _SCRATCH_DIRNAME
        try:
            scratch_dir.mkdir(exist_ok=True)
        except OSError as e:
            raise VolumeUnavailableError(
                f"Cannot write to volume '{vol_name}': {e}"
            ) from e
        return scratch_dir / f"{uuid.uuid4().hex}.part"

    def _open_scratch(
        self,
        size_hint: int | None,
        collection_id: str | None = None,
        volume: str | None = None,
    ) -> tuple[str, Path]:
        """First candidate volume passing the allocation/headroom gates (or
        the one `volume` named), plus a fresh scratch path on it."""
        reasons: list[str] = []
        candidates = [volume] if volume else self._write_candidates(collection_id)
        for vol_name in candidates:
            can, reason = self._can_write(vol_name, size_hint or 0)
            if not can:
                reasons.append(f"{vol_name}: {reason}")
                continue
            try:
                return vol_name, self._scratch_path(vol_name)
            except VolumeUnavailableError as e:
                reasons.append(f"{vol_name}: {e}")
        raise self._all_volumes_full(size_hint, reasons, collection_id)

    @staticmethod
    def _write_error(
        vol_name: str, e: OSError, written: int, *, streamed: bool
    ) -> VolumeUnavailableError:
        if e.errno == errno.ENOSPC and streamed:
            return VolumeUnavailableError(
                f"Volume '{vol_name}' ran out of space mid-upload "
                f"({written / 1_048_576:.1f} MB written); the upload "
                "can't resume on another volume once bytes have "
                "been streamed -- retry the upload from the start."
            )
        return VolumeUnavailableError(f"Cannot write to volume '{vol_name}': {e}")

    def _finalize(
        self,
        vol_name: str,
        tmp_path: Path,
        sha256: str,
        size: int,
        original_filename: str,
        collection_id: str | None = None,
    ) -> FileRef:
        """Rename a fully-written scratch file into its content-addressed
        path, or discard it if the same content is already stored (and this
        isn't the copy the collection's home keeps: `_existing_copy`)."""
        self._mutable(vol_name)
        existing = self._existing_copy(sha256, collection_id, writing_to=vol_name)
        if existing is not None:
            tmp_path.unlink(missing_ok=True)
            return self._reuse(existing, sha256, original_filename, size)
        dest = self._object_path(sha256, vol_name)
        try:
            dest.parent.mkdir(exist_ok=True)
            file_modes.replace(tmp_path, dest)
        except OSError as e:
            tmp_path.unlink(missing_ok=True)
            raise VolumeUnavailableError(
                f"Cannot finalize upload on volume '{vol_name}': {e}"
            ) from e
        self._register(vol_name, sha256, size)
        self._append_manifest_best_effort(vol_name, sha256, original_filename, size)
        return FileRef(
            sha256=sha256, filename=original_filename, size=size, volume=vol_name
        )

    def import_object(
        self, sha256: str, source: Path, *, link: bool = True
    ) -> tuple[str, int]:
        """Take the file at `source` (another store's copy of `sha256`) in as
        this store's own: a hard link when `source` is on the same filesystem as
        the drive it goes to (no bytes move, no room needed), else a copy, hashed
        as it is written so a source whose bytes are not `sha256` is refused
        (ValidationError) and never stored. Returns (how, size): how is "link",
        "copy", "present" (already held) or "absent" (the source is gone, or is
        not a regular file: a symlink is never followed, not even one swapped in
        while this runs); size is that of the stored inode. Recorded in the
        inventory like any put; no name is known, so no manifest line is
        written. `link=False`: always a copy (a tracked file is never linked)."""
        if self._existing_copy(sha256) is not None:
            return "present", 0
        try:
            before = os.lstat(source)
        except FileNotFoundError:
            return "absent", 0
        if not stat.S_ISREG(before.st_mode):
            return "absent", 0
        same = (before.st_dev, before.st_ino)
        size = before.st_size
        reasons: list[str] = []
        for vol_name in self._write_candidates(None):
            can, reason = self._can_write(vol_name, 0)
            if not can:
                reasons.append(f"{vol_name}: {reason}")
                continue
            try:
                tmp_path = self._scratch_path(vol_name)
            except VolumeUnavailableError as e:
                reasons.append(f"{vol_name}: {e}")
                continue
            how = "link"
            try:
                try:
                    if not link:
                        raise OSError("copy asked for")
                    os.link(source, tmp_path, follow_symlinks=False)
                except OSError:  # another filesystem, or a drive without links
                    if not os.path.lexists(source):
                        return "absent", 0
                    how = "copy"
                    can, reason = self._can_write(vol_name, before.st_size)
                    if not can:
                        reasons.append(f"{vol_name}: {reason}")
                        continue
                    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                    hasher = hashlib.sha256()
                    size = 0
                    fd = os.open(source, flags)
                    with os.fdopen(fd, "rb") as src, tmp_path.open("wb") as dst:
                        opened = os.fstat(src.fileno())
                        if (
                            not stat.S_ISREG(opened.st_mode)
                            or (opened.st_dev, opened.st_ino) != same
                        ):
                            return "absent", 0
                        while chunk := src.read(_COPY_CHUNK):
                            hasher.update(chunk)
                            dst.write(chunk)
                            size += len(chunk)
                    if hasher.hexdigest() != sha256:
                        raise ValidationError(
                            f"The source's bytes for {sha256} hash to "
                            f"{hasher.hexdigest()}; it was not stored under that name"
                        )
                else:
                    linked = os.lstat(tmp_path)
                    if (
                        not stat.S_ISREG(linked.st_mode)
                        or (linked.st_dev, linked.st_ino) != same
                    ):
                        return "absent", 0  # swapped for something else
                    size = linked.st_size
                dest = self._object_path(sha256, vol_name)
                dest.parent.mkdir(exist_ok=True)
                file_modes.replace(tmp_path, dest)
            except FileNotFoundError:
                if not os.path.lexists(source):  # taken away while it was read
                    return "absent", 0
                raise VolumeUnavailableError(
                    f"Cannot write to volume '{vol_name}'"
                ) from None
            except OSError as e:
                if e.errno == errno.ENOSPC:
                    reasons.append(f"{vol_name}: no space left on device")
                    continue
                if e.errno == errno.ELOOP:  # a symlink swapped in
                    return "absent", 0
                raise VolumeUnavailableError(
                    f"Cannot write to volume '{vol_name}': {e}"
                ) from e
            finally:
                tmp_path.unlink(missing_ok=True)
            self._register(vol_name, sha256, size)
            return how, size
        raise self._all_volumes_full(size, reasons, None)

    def import_chunks(
        self, sha256: str, chunks: Iterable[bytes], size_hint: int | None = None
    ) -> str:
        """Store `chunks` as `sha256`, hashed as they are written to a scratch
        file on the drive they go to: kept only if they hash to `sha256`
        (ValidationError otherwise; nothing is left, recorded or named).
        Returns "stream", or "present" if already held. No manifest line."""
        if self._existing_copy(sha256) is not None:
            return "present"
        vol_name, tmp_path = self._open_scratch(size_hint)
        hasher = hashlib.sha256()
        size = 0
        try:
            with tmp_path.open("wb") as f:
                for chunk in chunks:
                    if chunk:
                        hasher.update(chunk)
                        f.write(chunk)
                        size += len(chunk)
            if hasher.hexdigest() != sha256:
                raise ValidationError(
                    f"The source's bytes for {sha256} are not that content; it was "
                    "not stored under that name"
                )
            dest = self._object_path(sha256, vol_name)
            dest.parent.mkdir(exist_ok=True)
            file_modes.replace(tmp_path, dest)
        except OSError as e:
            raise self._write_error(vol_name, e, size, streamed=True) from e
        finally:
            tmp_path.unlink(missing_ok=True)
        self._register(vol_name, sha256, size)
        return "stream"

    def get(self, sha256: str) -> bytes:
        located = self._locate(sha256)
        if located is not None and self.is_tracked(located[0]):
            with self.open(sha256) as f:  # hashed as it is read
                return f.read()
        path = self._find_object(sha256)
        if path is None:
            raise FileNotFoundError(f"Object {sha256} not found in any volume")
        return path.read_bytes()

    def open(self, sha256: str) -> BinaryIO:
        located = self._locate(sha256)
        if located is None:
            raise FileNotFoundError(f"Object {sha256} not found in any volume")
        volume, path = located
        f = path.open("rb")
        if self.is_tracked(volume):
            # Checked against the file opened, so one changed or swapped in
            # since it was looked at is not read as this content; read through
            # whole, it is hashed too.
            rows = [r for p, r in self._tracked_rows(sha256, volume) if p == path]
            try:
                if not rows or not tracked_unchanged(os.fstat(f.fileno()), rows[0]):
                    raise FileNotFoundError(
                        f"{path} has changed since Civex fingerprinted it"
                    )
            except BaseException:
                f.close()
                raise
            return _CheckedRead(f, sha256, str(path), rows[0].size)  # type: ignore[return-value]
        return f

    def exists(self, sha256: str) -> bool:
        return self._find_object(sha256) is not None

    def exists_many(self, shas: Iterable[str]) -> set[str]:
        """Which of these files are held: what `exists` answers for each, from
        one inventory lookup for the lot (a few queries) instead of one each.
        A file the inventory knows nothing of is looked for on the drives, as
        `exists` does."""
        wanted = list(dict.fromkeys(shas))
        if self._session is None:
            return {sha for sha in wanted if self.exists(sha)}
        copies = self.copies(wanted)
        reachable: dict[str, bool] = {}
        held: set[str] = set()
        for sha in wanted:
            rows = copies.get(sha)
            if not rows:
                if self._find_unrecorded(sha) is not None:
                    held.add(sha)
                continue
            for name, _size in rows:
                if name not in reachable:
                    reachable[name] = self.volume_status(name).reachable
                if reachable[name] and self._present(sha, name) is not None:
                    held.add(sha)
                    break
        return held

    # -- straight to storage: not from a drive -------------------------------
    #
    # A drive on this machine can only be written through this process, so
    # there is no target to hand an uploader, and nothing this store writes
    # is ever unverified: it hashed every byte itself.

    def upload_target(
        self,
        upload_id: str,
        size: int,
        sha256: str | None = None,
        parts: bool = False,
    ) -> DirectUpload | None:
        return None

    def complete_upload(
        self,
        upload_id: str,
        size: int,
        sha256: str,
        original_filename: str,
        multipart_id: str | None = None,
        parts: list[UploadedPart] | None = None,
    ) -> FileRef:
        raise VolumeUnavailableError("Files on a drive are not uploaded directly")

    def resume_upload(
        self, upload_id: str, size: int, multipart_id: str
    ) -> ResumedUpload | None:
        return None

    def abort_upload(self, upload_id: str, multipart_id: str | None = None) -> None:
        return None

    def download_url(self, sha256: str, filename: str | None = None) -> str | None:
        return None

    def verify(
        self,
        shas: Iterable[str] | None = None,
        progress: Callable[[int], None] | None = None,
    ) -> list[str]:
        """Every file written to a drive was hashed on the way in, so nothing
        is waiting to be checked. With `shas`, read back exactly those files'
        copies on drives that answer and hash them: a match is marked
        verified, a copy that doesn't match is removed (it isn't the file) and
        the file returned. `progress` is told how many have been read."""
        if shas is None or self._session is None:
            return []
        bad: list[str] = []
        wanted = list(dict.fromkeys(shas))
        done = 0
        for i in range(0, len(wanted), 100):
            page = wanted[i : i + 100]
            good: dict[str, list[str]] = {}
            for sha, rows in self.copies(page).items():
                for volume, _ in rows:
                    if not self.volume_status(volume).reachable:
                        continue
                    if self.is_tracked(volume):
                        if self._verify_tracked(sha, volume):
                            good.setdefault(volume, []).append(sha)
                        else:
                            bad.append(sha)
                        continue
                    try:
                        same = _hash_file(self.path_on(sha, volume)) == sha
                    except FileNotFoundError:
                        continue
                    if same:
                        good.setdefault(volume, []).append(sha)
                    else:
                        log.warning("%s on %s does not hash to its name", sha, volume)
                        self.delete(sha, volume=volume)
                        bad.append(sha)
                done += 1
                if progress:
                    progress(done)
            for volume, ok in good.items():
                inventory.mark_verified(self._session, volume, ok)
        return sorted(set(bad))

    # -- where is it? -------------------------------------------------------

    def copies(self, shas: Iterable[str]) -> dict[str, list[tuple[str, int]]]:
        """Every copy the inventory records of each file, as (volume, size), on
        volumes that exist, in the order the volumes are configured. A file
        with no copy here is absent. A few queries, no disk access."""
        if self._session is None:
            return {}
        return inventory.copies(self._session, shas, self._cfg.volumes)

    def homes(self) -> dict[str, str]:
        """Collection id -> its home drive (each keeps a copy of every file its
        collection uses: domain.placement)."""
        return self._cfg.homes()

    def readable_first(self, volumes: Iterable[str]) -> list[str]:
        """These volumes, the ones that can be read now first (each looked at
        once), keeping their order otherwise: which copy to use."""
        names = list(dict.fromkeys(volumes))
        reachable = {v: self.volume_status(v).reachable for v in names}
        return sorted(names, key=lambda v: not reachable[v])

    def copies_used(
        self, record_ids: Iterable[uuid.UUID]
    ) -> dict[tuple[uuid.UUID, str], str]:
        """(record, file) -> the volume of the copy that record uses, for the
        records that point at one on a volume that exists. A few queries."""
        if self._session is None:
            return {}
        return inventory.copies_used(self._session, record_ids, self._cfg.volumes)

    def locate_volumes(self, shas: Iterable[str]) -> dict[str, str | None]:
        """The volume to use for each file, for a whole batch at once: of its
        copies, one that can be read now, else one on a drive that isn't
        plugged in. From the inventory in a few queries; only a file it doesn't
        know (stored before it existed) is looked for on disk, a bounded number
        of them, and recorded when found, so it isn't looked for again."""
        wanted = list(dict.fromkeys(shas))
        copies = self.copies(wanted)
        statuses: dict[str, bool] = {}

        def readable(volume: str) -> bool:
            if volume not in statuses:
                statuses[volume] = self.volume_status(volume).reachable
            return statuses[volume]

        found: dict[str, str | None] = {}
        for sha, rows in copies.items():
            # Civex's own copies before a tracked drive's.
            volumes = sorted((v for v, _ in rows), key=self.is_tracked)
            found[sha] = next((v for v in volumes if readable(v)), volumes[0])
        if self._session is None:
            unknown = wanted
        else:
            unknown = [s for s in wanted if s not in found][:_LOCATE_DISK_FALLBACK]
        for sha in unknown:
            located = self._find_unrecorded(sha)
            if located is not None:
                found[sha] = located[0]
        return {sha: found.get(sha) for sha in wanted}

    def copies_of(self, sha256: str) -> list[FileCopy]:
        """Every place this content is, as the inventory records it, each with
        whether it is on disk now (None when its volume can't be reached)."""
        mounts = fs_locations.all_mounts()
        volumes = [v for v, _ in self.copies([sha256]).get(sha256, [])]
        if not volumes:
            located = self._locate(sha256)  # recorded if found
            volumes = [located[0]] if located else []
        out: list[FileCopy] = []
        for name in volumes:
            path = self._object_path(sha256, name)
            status = self.volume_status(name)
            network = fs_locations.is_network_path(
                fs_locations.normalise(str(path)), mounts
            )
            present: bool | None = None
            if status.reachable:
                try:
                    present = self._present(sha256, name) is not None
                except OSError:
                    present = None
            out.append(FileCopy(name, str(path), present, status.state, network))
        return out

    def size_of(self, sha256: str) -> int | None:
        """The blob's size: from the inventory, else from a copy on disk."""
        rows = self.copies([sha256]).get(sha256)
        if rows:
            return rows[0][1]
        located = self._locate(sha256)
        if located is None:
            return None
        try:
            return located[1].stat().st_size
        except OSError:
            return None

    def offline_location(self, sha256: str) -> tuple[str, VolumeStatus] | None:
        """(volume, its status) if this content is recorded on a volume that
        can't be reached right now, so "gone" can be told from "not plugged in"."""
        copy = self._offline_copy(sha256)
        if copy is None:
            return None
        return copy[0], self.volume_status(copy[0])

    def path_on(self, sha256: str, volume: str) -> Path:
        """Where this content would be on `volume`: pure path arithmetic, no
        disk access, for a caller that already knows the volume (from the
        inventory) and so needn't search every volume for it. On a tracked
        drive, only a file still as it was fingerprinted (else a path that
        is not there)."""
        if self.is_tracked(volume):
            found = self._tracked_present(sha256, volume)
            if found is not None:
                return found
        return self._object_path(sha256, volume)

    def object_path(self, sha256: str) -> Path:
        path = self._find_object(sha256)
        if path is None:
            raise FileNotFoundError(f"Object {sha256} not found in any volume")
        return path

    def plain_path(self, sha256: str) -> Path | None:
        """`object_path` for reading the bytes straight off the disk: None
        when the copy is a tracked file, which is read through `open` (so a
        change its size and time don't show is caught)."""
        located = self._locate(sha256)
        if located is not None and self.is_tracked(located[0]):
            return None
        return self.object_path(sha256)

    def iter_objects(self) -> Iterator[StoredObjectInfo]:
        """Every object actually on disk, across every configured volume --
        including volumes no longer in the write queue -- yielded one at a
        time so callers (GC) never hold the whole listing in memory. Walks
        the volume directories rather than trusting manifest.jsonl or the
        inventory table: the manifest is append-only and best-effort, and
        the inventory is a cache of this very walk, so neither is the
        authoritative existence check GC sweeps against.
        """
        for name in self._cfg.volumes:
            yield from self._walk_volume(name)

    def volume_names(self) -> list[str]:
        """Every configured volume, in the queue or not."""
        return list(self._cfg.volumes)

    def list_objects(self) -> list[StoredObjectInfo]:
        """Materialised `iter_objects()`, for callers that want a list."""
        return list(self.iter_objects())

    def _walk_volume(
        self, name: str, *, strict: bool = False
    ) -> Iterator[StoredObjectInfo]:
        """Lazily scan `<root>/<2 hex>/<62 hex>` entries of one volume. Only
        the two-level object layout is visited -- scratch files, the
        manifest and anything foreign are skipped without being stat'd. One
        bad directory or unavailable volume costs only its own objects.

        `strict` is for callers that act on "that's everything" (a transfer
        emptying a volume): a volume or folder that can't be read then raises
        VolumeNotResponding instead of quietly yielding less."""
        if self.is_tracked(name):
            # Not Civex's files: a tracked drive is known from its index, never
            # by walking it, so nothing that cleans up by walking sees it.
            return
        status = self.volume_status(name)
        if not status.reachable:
            if strict:
                raise VolumeNotResponding(name, status.reason)
            log.warning(
                "Skipping volume '%s' while listing objects: %s", name, status.reason
            )
            return
        root = self._resolve_path(self._cfg.volumes[name])
        try:
            top = list(os.scandir(root))
        except FileNotFoundError:
            if strict:
                raise VolumeNotResponding(name, f"{root} is missing") from None
            return
        except OSError as e:
            if strict:
                raise VolumeNotResponding(name, str(e)) from e
            log.warning("Skipping volume '%s' while listing objects: %s", name, e)
            return
        for shard in top:
            if not _HEX2_RE.match(shard.name):
                continue
            try:
                if not shard.is_dir(follow_symlinks=False):
                    continue
                with os.scandir(shard.path) as it:
                    for entry in it:
                        if not _HEX62_RE.match(entry.name):
                            continue
                        try:
                            if not entry.is_file(follow_symlinks=False):
                                continue
                            stat = entry.stat(follow_symlinks=False)
                        except OSError:
                            # Removed by a concurrent GC/delete between the
                            # listing and the stat -- skip, don't abort.
                            continue
                        yield StoredObjectInfo(
                            sha256=shard.name + entry.name,
                            volume=name,
                            size=stat.st_size,
                            mtime=stat.st_mtime,
                        )
            except OSError as e:
                if strict:
                    raise VolumeNotResponding(
                        name, f"can't read folder {shard.name}: {e}"
                    ) from e
                log.warning(
                    "Skipping shard '%s' of volume '%s': %s", shard.name, name, e
                )

    def sweep_stale_scratch(
        self, older_than_seconds: float, dry_run: bool = False
    ) -> int:
        """Count (and, unless dry_run, remove) put_stream() scratch files
        (`.tmp/*.part`) older than `older_than_seconds` -- left behind when
        an upload was interrupted (client disconnect, process kill) before
        the rename into place. These are invisible to list_objects(), so
        nothing else cleans them up. Age is judged conservatively: an
        in-progress upload keeps writing to its part file, which bumps its
        mtime, so anything past the threshold is one that stopped
        receiving bytes, not just a slow one."""
        cutoff = time.time() - older_than_seconds
        count = 0
        for vc in self._cfg.volumes.values():
            if vc.tracked:  # Civex never writes scratch files there
                continue
            scratch_dir = self._resolve_path(vc) / _SCRATCH_DIRNAME
            if not scratch_dir.exists():
                continue
            for f in scratch_dir.glob("*.part"):
                try:
                    if f.stat().st_mtime < cutoff:
                        count += 1
                        if not dry_run:
                            f.unlink()
                except OSError:
                    continue
            for d in scratch_dir.glob("*.upload"):  # a big file's parts
                try:
                    if (d / "data").stat().st_mtime < cutoff:
                        count += 1
                        if not dry_run:
                            shutil.rmtree(d, ignore_errors=True)
                except OSError:
                    continue
        return count

    def delete(self, sha256: str, volume: str | None = None) -> bool:
        """Remove the copy on `volume`, or with no volume every copy that can
        be reached (one on a drive that isn't plugged in stays, and stays
        recorded). Returns False if no copy was removed. A tracked drive's file
        is never removed: naming its drive is refused, and with no volume its
        copy stays."""
        if volume is not None:
            self._mutable(volume)
            targets = [volume] if volume in self._cfg.volumes else []
        else:
            targets = [v for v, _ in self.copies([sha256]).get(sha256, [])]
            located = self._locate(sha256)
            if located is not None and located[0] not in targets:
                targets.append(located[0])
            targets = [v for v in targets if not self.is_tracked(v)]
        removed = False
        for name in targets:
            if not self.volume_status(name).reachable:
                continue
            path = self._object_path(sha256, name)
            try:
                file_modes.remove(path)
                removed = True
            except FileNotFoundError:
                # Already gone -- e.g. a second GC run (or any other deleter)
                # removed it between the listing and this unlink(). The end
                # state either caller wanted is achieved, so it isn't a failure.
                removed = removed or volume is not None
            self._used_cache.pop(name, None)
            self._unregister(sha256, name)
        return removed

    @contextlib.contextmanager
    def gc_lock(self) -> Iterator[None]:
        """Advisory lock so at most one garbage-collection pass runs at a
        time. Without it, two overlapping runs race on delete()'s
        exists-then-unlink check and can independently mark-and-sweep
        against a store that's mutating out from under both of them.

        A plain marker file whose existence is the lock, rather than
        fcntl/msvcrt advisory locking, so this works the same on every
        platform civex runs on. Raises GCAlreadyRunningError if another
        (non-stale) run already holds it.
        """
        lock_path = self._root / "_civex" / _GC_LOCK_FILENAME
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        if self._transfer_lock_is_live():
            raise GCAlreadyRunningError(
                "A storage transfer is running. Garbage collection waits until "
                "it has finished, so the two never work on the same files."
            )

        def _acquire() -> None:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, str(os.getpid()).encode())
            finally:
                os.close(fd)

        try:
            _acquire()
        except FileExistsError:
            if self._gc_lock_is_live():
                raise GCAlreadyRunningError(
                    "A garbage-collection pass is already running against "
                    "this object store. Wait for it to finish and retry."
                )
            log.warning(
                "Reclaiming a GC lock whose process has gone or that is older "
                "than %ds -- assuming the process that held it crashed.",
                _GC_LOCK_STALE_SECONDS,
            )
            lock_path.unlink(missing_ok=True)
            _acquire()

        try:
            yield
        finally:
            lock_path.unlink(missing_ok=True)

    # ------------------------------------------------------------------
    # Transfers: the primitives the transfer engine is built from
    # ------------------------------------------------------------------
    #
    # See civex.services.transfer_engine for the order they are used in, and why
    # that order loses nothing if it is interrupted anywhere.

    def iter_volume_objects(self, name: str) -> Iterator[StoredObjectInfo]:
        """Every object physically on one volume, lazily. Strict: a volume (or a
        folder in it) that can't be read raises VolumeNotResponding rather than
        looking emptier than it is."""
        return self._walk_volume(name, strict=True)

    def volume_path(self, name: str) -> Path:
        """Where a volume's folder is on disk (a relative path resolved against
        the project root)."""
        return self._resolve_path(self._cfg.volumes[name])

    def can_accept(self, volume: str, size: int) -> tuple[bool, str]:
        """Whether `volume` can take `size` more bytes right now: online and
        writable, within its allocation, with disk headroom. (The same gate a
        new upload passes.)"""
        return self._can_write(volume, size)

    def object_size(self, sha256: str, volume: str) -> int:
        """Size of the object on `volume`, from the disk."""
        path = self._object_path(sha256, volume)
        try:
            return self._stat(volume, path).st_size
        except FileNotFoundError:
            raise ItemFailed(
                f"it is no longer on '{self._cfg.label_of(volume)}'"
            ) from None
        except OSError as e:
            raise ItemFailed(
                f"it can't be read on '{self._cfg.label_of(volume)}': {e}",
                retryable=True,
            ) from e

    def _stat(self, volume: str, path: Path) -> os.stat_result:
        vc = self._cfg.volumes[volume]
        if self._inside_project(vc):
            return os.stat(path)
        try:
            return fs_locations.guarded(f"{path}#stat", os.stat, path)
        except fs_locations.Unresponsive as e:
            raise VolumeNotResponding(volume, str(e)) from None

    def transfer_object(
        self,
        sha256: str,
        source: str,
        target: str,
        *,
        verify: str = "copy",
        on_chunk: Callable[[int], None] | None = None,
    ) -> CopyResult:
        """Copy one object from `source` to `target` and leave it in place there,
        checked. The original is NOT touched: removing it is a separate step the
        caller takes only once the catalog says the object lives on `target`.

        The copy goes to a scratch file on the target, is hashed as it is
        written (and must equal `sha256`), is read back and hashed again when
        `verify` is "full", and is then renamed into place -- atomic, since the
        scratch file is on the same drive, whatever kind of drive that is. If
        the object is already complete on the target (an earlier run got that
        far) there is nothing to copy, and the result says so (`reused`).

        `on_chunk(n)` is told of each chunk and may raise TransferStopped to
        abandon the copy (its scratch file is discarded). Raises ItemFailed,
        TargetFull or VolumeNotResponding as appropriate."""
        self._mutable(target)
        job = _CopyJob()
        external = not (
            self._inside_project(self._cfg.volumes[source])
            and self._inside_project(self._cfg.volumes[target])
        )
        if not external:
            self._copy_classified(sha256, source, target, verify, job, on_chunk)
            return CopyResult(job.size, job.reused)

        # A drive outside the project may be a network share that stops
        # answering in the middle of a write, and a blocked write can't be
        # interrupted from outside. So the copy runs on a helper thread and this
        # one watches it: it can stop it (the helper checks between chunks),
        # and it gives up on it if no bytes move for STALL_SECONDS.
        worker = threading.Thread(
            target=self._copy_in_thread,
            args=(sha256, source, target, verify, job),
            daemon=True,
            name="civex-transfer-copy",
        )
        worker.start()
        reported = 0
        try:
            while worker.is_alive():
                worker.join(0.2)
                if on_chunk is not None and job.bytes > reported:
                    delta, reported = job.bytes - reported, job.bytes
                    on_chunk(delta)
                if time.monotonic() - job.last_progress > job.stall_limit():
                    job.abort.set()
                    raise self._stalled(source, target)
        except TransferStopped:
            job.abort.set()
            worker.join(2.0)
            raise
        if job.error is not None:
            raise job.error
        if on_chunk is not None and job.bytes > reported:
            try:
                on_chunk(job.bytes - reported)
            except TransferStopped:
                # The copy finished before the stop was noticed. Keep it (it is
                # complete and checked); the caller sees the stop request before
                # it starts the next file.
                pass
        return CopyResult(job.size, job.reused)

    def _copy_in_thread(
        self, sha256: str, source: str, target: str, verify: str, job: _CopyJob
    ) -> None:
        try:
            self._copy_classified(sha256, source, target, verify, job, None)
        except BaseException as e:  # noqa: BLE001 - handed to the thread that waits
            job.error = e

    def _stalled(self, source: str, target: str) -> VolumeNotResponding:
        for name in (source, target):
            if not self._inside_project(self._cfg.volumes[name]):
                status = self.volume_status(name)
                if not status.reachable:
                    return VolumeNotResponding(name, status.reason)
        name = target if not self._inside_project(self._cfg.volumes[target]) else source
        return VolumeNotResponding(name, f"no data moved for {STALL_SECONDS:g} seconds")

    def _copy_classified(
        self,
        sha256: str,
        source: str,
        target: str,
        verify: str,
        job: _CopyJob,
        on_chunk: Callable[[int], None] | None,
    ) -> None:
        """`_copy_blocking`, with what goes wrong named for the engine: a full
        target pauses the transfer, a quiet volume pauses it until it answers,
        and anything else is that one file's problem."""
        try:
            self._copy_blocking(sha256, source, target, verify, job, on_chunk)
        except VolumeUnavailableError as e:
            raise VolumeNotResponding(target, str(e)) from e
        except OSError as e:
            if e.errno == errno.ENOSPC:
                raise TargetFull(f"'{target}' has no space left") from e
            for name in (source, target):
                if not self.volume_status(name).reachable:
                    raise VolumeNotResponding(name, str(e)) from e
            if (
                isinstance(e, FileNotFoundError)
                and not self._object_path(sha256, source).exists()
            ):
                raise ItemFailed(f"it is no longer on '{source}'") from e
            raise ItemFailed(f"input/output error: {e}", retryable=True) from e

    def _copy_blocking(
        self,
        sha256: str,
        source: str,
        target: str,
        verify: str,
        job: _CopyJob,
        on_chunk: Callable[[int], None] | None,
    ) -> None:
        src = self._object_path(sha256, source)
        dst = self._object_path(sha256, target)
        src_stat = src.stat()
        job.size = src_stat.st_size
        job.touch()
        if dst.exists() and dst.stat().st_size == src_stat.st_size:
            # An earlier run copied it and stopped before finishing the move.
            if verify != "full" or _hash_file(dst) == sha256:
                job.reused = True
                return
        scratch = self._scratch_path(target)
        try:
            hasher = hashlib.sha256()
            with src.open("rb") as reader, scratch.open("wb") as writer:
                while chunk := reader.read(_COPY_CHUNK):
                    if job.abort.is_set():
                        raise TransferStopped()
                    hasher.update(chunk)
                    writer.write(chunk)
                    job.bytes += len(chunk)
                    job.touch()
                    if on_chunk is not None:
                        on_chunk(len(chunk))
                writer.flush()
                job.syncing = True
                try:
                    os.fsync(writer.fileno())
                finally:
                    job.syncing = False
                    job.touch()
            if job.bytes != src_stat.st_size:
                raise ItemFailed("it changed while it was being copied", retryable=True)
            if hasher.hexdigest() != sha256:
                raise ItemFailed(
                    f"the copy on '{source}' doesn't match its hash: the file is "
                    "corrupt or has been altered",
                    retryable=True,
                )
            if verify == "full" and _hash_file(scratch, job) != sha256:
                raise ItemFailed(
                    f"the copy on '{target}' didn't read back correctly", retryable=True
                )
            if job.abort.is_set():
                raise TransferStopped()
            dst.parent.mkdir(exist_ok=True)
            try:  # keep its age, so a recent upload stays inside GC's grace period
                os.utime(scratch, ns=(src_stat.st_atime_ns, src_stat.st_mtime_ns))
            except OSError:
                pass
            file_modes.replace(scratch, dst)
        except BaseException:
            scratch.unlink(missing_ok=True)
            raise

    def inventory_totals(self, volumes: Iterable[str]) -> dict[str, tuple[int, int]]:
        """(files, bytes) the catalog holds on each volume, for sizing a
        transfer before it starts. Close, not exact: the catalog can lag the
        disk, and a transfer counts what it actually finds."""
        wanted = list(volumes)
        totals = {v: (0, 0) for v in wanted}
        if self._session is None:
            for v in wanted:
                objs = list(self._walk_volume(v))
                totals[v] = (len(objs), sum(o.size for o in objs))
            return totals
        from sqlalchemy import func, select

        from civex.db.models import StoredObject

        rows = self._session.execute(
            select(
                StoredObject.volume,
                func.count(),
                func.coalesce(func.sum(StoredObject.size), 0),
            )
            .where(StoredObject.volume.in_(wanted))
            .group_by(StoredObject.volume)
        )
        for volume, files, size in rows:
            totals[volume] = (int(files), int(size))
        return totals

    def room_on(self, volume: str) -> int | None:
        """How many more bytes `volume` would take: what its allocation leaves,
        or the disk's free space less the headroom Civex keeps -- whichever is
        smaller. None if that can't be read right now (the volume is offline)."""
        vc = self._cfg.volumes[volume]
        if not self.volume_status(volume).reachable:
            return None
        room = self._allocation_room(volume)
        try:
            disk = self._disk_usage(vc, self._resolve_path(vc))
        except (OSError, fs_locations.Unresponsive):
            return None
        headroom = max(0, disk.free - int(self._cfg.full_below_gb * 1024**3))
        return headroom if room is None else min(room, headroom)

    def _allocation_room(self, volume: str) -> int | None:
        """What `volume`'s allocation leaves (from the catalog, so known when
        it is offline too); None when it has no allocation."""
        vc = self._cfg.volumes[volume]
        if vc.allocated_gb is None:
            return None
        return max(0, int(vc.allocated_gb * 1024**3) - self._civex_used(volume))

    def room_summary(self, collection_id: str | None = None) -> RoomSummary:
        """The room new files of a collection could use, over the volumes a
        write tries (`_write_candidates`): what the connected ones have
        (`room_on`), and what the offline ones' allocations leave; an offline
        volume with no allocation has room no one can say."""
        out = RoomSummary()
        for name in self._write_candidates(collection_id):
            if name not in self._cfg.volumes:
                continue
            room = self.room_on(name)
            if room is not None:
                out.connected_bytes += room
                continue
            label = self._cfg.volumes[name].display
            out.offline.append(label)
            known = self._allocation_room(name)
            if known is None:
                out.offline_unknown.append(label)
            else:
                out.offline_bytes += known
        return out

    def record_moves(
        self,
        added: list[tuple[str, str, int]],
        removed: list[tuple[str, str]] = [],  # noqa: B006 - never mutated
    ) -> None:
        """Say in the catalog that each (sha256, volume, size) in `added` is now
        on that volume, and each (sha256, volume) in `removed` no longer is (a
        moved file's original). The caller commits, and only then removes the
        originals from disk."""
        self._used_cache.clear()
        if self._session is None:
            return
        if added:
            self._upsert_inventory(added)
        for sha, volume in removed:
            self._unregister(sha, volume)

    def remove_from_volume(self, sha256: str, volume: str) -> bool:
        """Remove the object from exactly that volume (never searching others,
        which `delete()` falls back to). False if it was already gone."""
        self._mutable(volume)
        path = self._object_path(sha256, volume)
        self._used_cache.pop(volume, None)
        vc = self._cfg.volumes[volume]
        try:
            if self._inside_project(vc):
                file_modes.remove(path)
            else:
                fs_locations.guarded(f"{path}#unlink", file_modes.remove, path)
        except FileNotFoundError:
            return False
        except fs_locations.Unresponsive as e:
            raise OSError(
                f"volume '{self._cfg.label_of(volume)}' isn't responding"
            ) from e
        return True

    def read_manifest_names(self, volume: str) -> dict[str, str]:
        """sha256 -> original filename, from the volume's manifest, so a moved
        file keeps its name in its new home's manifest. Empty if the manifest is
        missing or too large to be worth reading."""
        path = self._resolve_path(self._cfg.volumes[volume]) / "manifest.jsonl"
        names: dict[str, str] = {}
        try:
            if path.stat().st_size > _MANIFEST_READ_LIMIT:
                return names
            with path.open(encoding="utf-8") as f:
                for line in f:
                    try:
                        entry = json.loads(line)
                        names[entry["sha256"]] = entry["filename"]
                    except (ValueError, KeyError, TypeError):
                        continue
        except OSError:
            pass
        return names

    def append_manifest(
        self, volume: str, sha256: str, filename: str | None, size: int
    ) -> None:
        self._append_manifest_best_effort(volume, sha256, filename or "", size)

    # -- one transfer at a time, and never alongside GC -----------------------

    def _lock_is_live(self, filename: str) -> bool:
        path = self._root / "_civex" / filename
        try:
            return time.time() - path.stat().st_mtime < _GC_LOCK_STALE_SECONDS
        except OSError:
            return False

    def _lock_owner(self, filename: str) -> int | None:
        """The id of the process that took a lock, or None if it can't be read."""
        try:
            return int((self._root / "_civex" / filename).read_text().strip())
        except (OSError, ValueError):
            return None

    def _owner_alive(self, filename: str) -> bool:
        """A lock whose process has gone (the server restarted, the terminal was
        closed, the machine lost power) is free at once, not an hour later. One
        with no readable id falls back to how recently it was touched."""
        if not self._lock_is_live(filename):
            return False
        owner = self._lock_owner(filename)
        return True if owner is None else pid_alive(owner)

    def _transfer_lock_is_live(self) -> bool:
        """Whether a transfer is really holding its lock."""
        return self._owner_alive(_TRANSFER_LOCK_FILENAME)

    def _gc_lock_is_live(self) -> bool:
        """Whether a garbage-collection pass is really holding its lock."""
        return self._owner_alive(_GC_LOCK_FILENAME)

    @contextlib.contextmanager
    def transfer_lock(self) -> Iterator[None]:
        """Held for as long as a transfer is moving files. Refuses to start while
        another transfer or a garbage-collection pass holds its lock, and makes
        GC refuse in turn, so the two never work on the same files at once.
        `touch_transfer_lock` keeps it fresh; one not touched for an hour is
        taken to belong to a process that died."""
        if self._gc_lock_is_live():
            raise GCAlreadyRunningError(
                "A garbage-collection pass is running. Wait for it to finish, "
                "then start the transfer."
            )
        lock_path = self._root / "_civex" / _TRANSFER_LOCK_FILENAME
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        # O_EXCL, so two processes (the server's worker and a terminal) that
        # reach for the lock at the same moment can't both get it.
        for _ in range(2):
            try:
                fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if self._transfer_lock_is_live():
                    raise GCAlreadyRunningError(
                        "A storage transfer is already running."
                    ) from None
                lock_path.unlink(missing_ok=True)  # its process is gone
                continue
            try:
                os.write(fd, str(os.getpid()).encode())
            finally:
                os.close(fd)
            break
        else:
            raise GCAlreadyRunningError("A storage transfer is already running.")
        try:
            yield
        finally:
            lock_path.unlink(missing_ok=True)

    def transfer_lock_held(self) -> bool:
        """Whether a live process is holding the transfer lock right now."""
        return self._transfer_lock_is_live()

    def touch_transfer_lock(self) -> None:
        try:
            os.utime(self._root / "_civex" / _TRANSFER_LOCK_FILENAME)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Stats (for CLI / UI)
    # ------------------------------------------------------------------

    def _disk_usage(self, vc: VolumeConfig, path: Path) -> Any:
        """shutil.disk_usage, time-limited for a volume outside the project (a
        network mount can stop answering). Raises OSError, or
        fs_locations.Unresponsive on timeout."""
        if self._inside_project(vc):
            return shutil.disk_usage(path)
        return fs_locations.guarded(f"{path}#usage", shutil.disk_usage, path)

    def _stat_volume(
        self,
        name: str,
        vc: VolumeConfig,
        warn_pct: float,
        *,
        in_queue: bool,
        mounts: list[fs_locations.Mount] | None = None,
    ) -> dict:
        path = self._resolve_path(vc)
        status = self.volume_status(name)
        available = status.reachable
        disk_free = disk_total = None
        if available:
            try:
                du = self._disk_usage(vc, path)
                disk_free = du.free
                disk_total = du.total
            except (OSError, fs_locations.Unresponsive) as e:
                available = False
                status = VolumeStatus(VOLUME_OFFLINE, f"cannot read disk usage: {e}")

        civex_used = self._civex_used(name) if available else None
        allocated_bytes = (
            int(vc.allocated_gb * 1024**3) if vc.allocated_gb is not None else None
        )

        warning = False
        if available:
            if allocated_bytes and civex_used is not None and allocated_bytes > 0:
                if (allocated_bytes - civex_used) / allocated_bytes < warn_pct:
                    warning = True
            if disk_free is not None and disk_total and disk_total > 0:
                if disk_free / disk_total < warn_pct:
                    warning = True

        return {
            "name": name,
            "label": vc.display,
            "path": vc.path,
            "allocated_gb": vc.allocated_gb,
            "civex_used_bytes": civex_used,
            "disk_free_bytes": disk_free,
            "disk_total_bytes": disk_total,
            "available": available,
            "state": status.state,
            "reason": status.reason,
            "fix": status.fix,
            "warning": warning,
            "in_queue": in_queue,
            "kind": vc.kind,
            "folders": list(vc.folders),
            "network": fs_locations.is_network_path(
                fs_locations.normalise(str(path)), mounts
            ),
        }

    def volume_stats(self) -> list[dict]:
        warn_pct = self._cfg.warn_below_pct / 100.0
        mounts = fs_locations.all_mounts()  # read once for every volume
        results = []
        for name in self._cfg.volume_queue:
            vc = self._cfg.volumes.get(name)
            if vc is None:
                continue
            results.append(
                self._stat_volume(name, vc, warn_pct, in_queue=True, mounts=mounts)
            )
        # Include volumes defined but not in queue
        for name, vc in self._cfg.volumes.items():
            if name not in self._cfg.volume_queue:
                results.append(
                    self._stat_volume(name, vc, warn_pct, in_queue=False, mounts=mounts)
                )
        return results

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _resolve_path(self, vc: VolumeConfig) -> Path:
        if vc.tracked and vc.id and vc.id in _FOLLOWED:
            return _FOLLOWED[vc.id]  # the drive's marker is somewhere else now
        p = Path(vc.path)
        return p if p.is_absolute() else self._root / p

    def _follow_tracked(self, name: str) -> bool:
        """Look for a tracked drive whose marker isn't at its configured path
        on the drives connected now (its drive letter or mount point
        changed), and use it there, in memory: config.toml is changed only by
        the person's own actions (`TrackingService`). At most every few
        seconds while it can't be found. True when it was found."""
        vc = self._cfg.volumes[name]
        if not vc.tracked or not vc.id or not vc.marker:
            return False
        _FOLLOWED.pop(vc.id, None)
        if time.monotonic() - _FOLLOW_MISSED.get(vc.id, -1e9) < _FOLLOW_RETRY_SECONDS:
            return False
        root = self.find_tracked_root(name)
        if root is None or root == Path(vc.path):
            _FOLLOW_MISSED[vc.id] = time.monotonic()
            return False
        _FOLLOWED[vc.id] = root
        _FOLLOW_MISSED.pop(vc.id, None)
        return True

    def _object_path(self, sha256: str, volume: str) -> Path:
        """Where this content is on `volume`: the content-addressed path on a
        store volume; on a tracked drive, the first file the index says holds
        it (a path that is never there when none does). The one resolver."""
        vc = self._cfg.volumes[volume]
        if vc.tracked:
            rows = self._tracked_rows(sha256, volume)
            if rows:
                return rows[0][0]
            return self._resolve_path(vc) / _MARKER_FILENAME / "untracked" / sha256
        return self._resolve_path(vc) / sha256[:2] / sha256[2:]

    def _append_manifest(
        self, volume: str, sha256: str, filename: str, size: int
    ) -> None:
        """Append one JSONL line recording this object's original filename.

        Only called on first write of a given hash (the idempotent-existing
        path in put() returns before reaching this), so each hash gets one
        line -- or, if two different uploads race to store the same content
        under different names, one line per name, which is useful rather
        than a bug.
        """
        self._mutable(volume)
        vc = self._cfg.volumes[volume]
        manifest_path = self._resolve_path(vc) / "manifest.jsonl"
        line = json.dumps(
            {"sha256": sha256, "filename": filename, "size": size},
            ensure_ascii=False,
        )
        with manifest_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _append_manifest_best_effort(
        self, volume: str, sha256: str, filename: str, size: int
    ) -> None:
        """Same as _append_manifest(), but never raises: the manifest is
        display metadata only (see list_objects()'s docstring), so a failure
        writing it must not fail an upload whose bytes are already durably
        stored at their final, content-addressed path."""
        try:
            self._append_manifest(volume, sha256, filename, size)
        except OSError:
            log.warning(
                "Failed to append manifest entry for %s on volume '%s' -- "
                "the object is stored, but display metadata for it may be "
                "missing.",
                sha256,
                volume,
                exc_info=True,
            )

    def _locate(self, sha256: str, *, tracked: bool = True) -> tuple[str, Path] | None:
        """(volume, path) of a copy to read. The inventory says which volumes
        hold one: those that can be reached are tried, in order (Civex's own
        copies before a tracked drive's), and no other volume is looked at.
        Only content the inventory knows nothing of is looked for on the
        volumes (`_find_unrecorded`). `tracked=False`: Civex's own copies only."""
        if self._session is not None:
            rows = self.copies([sha256]).get(sha256)
            if rows:
                for name, _size in sorted(rows, key=lambda r: self.is_tracked(r[0])):
                    if self.is_tracked(name) and not tracked:
                        continue
                    if not self.volume_status(name).reachable:
                        continue
                    path = self._present(sha256, name)
                    if path is not None:
                        return name, path
                return None
        return self._find_unrecorded(sha256)

    def _present(self, sha256: str, volume: str) -> Path | None:
        """The copy on `volume` if it is there now (on a tracked drive: a file
        still as it was fingerprinted), else None."""
        if self.is_tracked(volume):
            return self._tracked_present(sha256, volume)
        path = self._object_path(sha256, volume)
        return path if path.exists() else None

    def _find_unrecorded(self, sha256: str) -> tuple[str, Path] | None:
        """Content the inventory doesn't know (stored before it existed, or a
        request rolled back after writing), looked for on each volume once:
        what is found is recorded, so it isn't looked for again."""
        for name, vc in self._cfg.volumes.items():
            if vc.tracked:  # its files are known only from its index
                continue
            # One dead network mount must not stall every read: a volume
            # outside the project that isn't answering is skipped.
            if not self._inside_project(vc) and self._probe_volume(name)[0]:
                continue
            p = self._resolve_path(vc) / sha256[:2] / sha256[2:]
            if p.exists():
                if self._session is not None:
                    try:
                        self._register(name, sha256, p.stat().st_size)
                    except OSError:
                        pass
                return name, p
        return None

    def _find_object(self, sha256: str) -> Path | None:
        located = self._locate(sha256)
        return located[1] if located else None

    def _volume_of(self, sha256: str) -> str | None:
        located = self._locate(sha256)
        return located[0] if located else None

    @staticmethod
    def _touch(path: Path) -> None:
        """Bump an object's mtime when a new upload dedupes onto it. GC's
        grace period is judged by mtime, so without this an old, otherwise
        unreferenced blob that a user just re-uploaded (but whose record
        isn't committed yet) could be collected out from under them."""
        try:
            os.utime(path)
        except OSError:
            pass

    # -- usage accounting -------------------------------------------------

    def _register(self, volume: str, sha256: str, size: int) -> None:
        """Record a newly stored blob in the inventory (idempotent)."""
        self._used_cache.pop(volume, None)
        if self._session is None:
            return
        if self._deferred is not None:
            self._deferred.append((sha256, volume, size))
            return
        self._upsert_inventory([(sha256, volume, size)])

    @contextlib.contextmanager
    def batched_registration(self) -> Iterator[None]:
        """Within this block, stored files are recorded in the inventory
        together, at `flush_registrations` and on leaving (one statement for
        many files, which is most of what a small file costs to store). The
        bytes are on disk at once; the caller flushes before it commits. A
        blob on disk the inventory does not know is found by the clean-up
        (`reconcile_inventory`)."""
        self._deferred = []
        try:
            yield
        finally:
            try:
                self.flush_registrations()
            finally:
                self._deferred = None

    def flush_registrations(self) -> None:
        if self._deferred:
            rows, self._deferred = self._deferred, []
            self._upsert_inventory(rows)

    def _unregister(self, sha256: str, volume: str | None = None) -> None:
        """Forget the copy on `volume`, or every copy. Records that pointed at
        a copy that is gone point at the newest copy left, or at none."""
        if self._session is None:
            return
        inventory.forget_copy(self._session, sha256, volume)

    def _upsert_inventory(self, rows: list[tuple[str, str, int]]) -> None:
        # Verified as written: this store hashed every byte it put on a drive.
        assert self._session is not None
        inventory.upsert_copies(self._session, rows, verified=True)

    def reconcile_inventory(self) -> dict[str, int]:
        """Bring the `stored_objects` table back in line with disk: add rows
        for blobs present but unrecorded, drop rows whose blob is gone.
        Disk is authoritative. Streams in fixed-size batches, so memory is
        O(batch), not O(store). Returns {"added_or_updated", "removed"}.
        GC runs this, so any drift (a rolled-back upload, a crash between
        the rename and the commit, a file deleted by hand) is repaired by
        the next pass instead of accumulating."""
        if self._session is None:
            return {"added_or_updated": 0, "removed": 0}
        totals = {"added_or_updated": 0, "removed": 0}
        for name in self._cfg.volumes:
            r = self._reconcile_volume(name)
            totals["added_or_updated"] += r[0]
            totals["removed"] += r[1]
        return totals

    def _reconcile_volume(self, name: str) -> tuple[int, int]:
        assert self._session is not None
        from sqlalchemy import delete, select

        from civex.db.models import StoredObject

        if self.is_tracked(name):
            # Its rows follow its index (`tracked_files`), not a walk: its
            # files are not at the content-addressed paths.
            return 0, 0
        # An unavailable volume says nothing about what is on it: dropping
        # its rows because "no blob was found" would erase the accounting
        # for every object on a drive that is simply unplugged.
        status = self.volume_status(name)
        if not status.reachable:
            log.warning(
                "Skipping inventory reconcile of volume '%s': %s", name, status.reason
            )
            return 0, 0

        upserted = 0
        batch: list[tuple[str, str, int]] = []
        for obj in self._walk_volume(name):
            batch.append((obj.sha256, name, obj.size))
            if len(batch) >= _RECONCILE_BATCH:
                self._upsert_inventory(batch)
                upserted += len(batch)
                batch = []
        if batch:
            self._upsert_inventory(batch)
            upserted += len(batch)

        # A volume with no verified identity, no objects, and no sign this
        # store ever wrote to it is an empty directory -- most likely a mount
        # point with nothing mounted -- so it can't be taken as proof that the
        # inventory rows are stale. (A volume whose identity is verified, or
        # that was written to and then emptied, is reconciled normally.)
        if (
            upserted == 0
            and status.volume_id is None
            and not self._was_initialised(name)
            and self._session.execute(
                select(StoredObject.sha256).where(StoredObject.volume == name).limit(1)
            ).first()
        ):
            log.warning(
                "Volume '%s' is available but was never initialised and holds "
                "no objects, while the inventory lists some; leaving its rows "
                "in place.",
                name,
            )
            self._used_cache.pop(name, None)
            return upserted, 0

        removed = 0
        root = self._resolve_path(self._cfg.volumes[name])
        last = ""
        while True:
            shas = [
                sha
                for (sha,) in self._session.execute(
                    select(StoredObject.sha256)
                    .where(StoredObject.volume == name, StoredObject.sha256 > last)
                    .order_by(StoredObject.sha256)
                    .limit(_RECONCILE_BATCH)
                )
            ]
            if not shas:
                break
            last = shas[-1]
            gone = [s for s in shas if not (root / s[:2] / s[2:]).exists()]
            if gone:
                self._session.execute(
                    delete(StoredObject).where(
                        StoredObject.volume == name, StoredObject.sha256.in_(gone)
                    )
                )
                removed += len(gone)
        self._used_cache.pop(name, None)
        return upserted, removed

    def _civex_used(self, volume: str) -> int:
        vc = self._cfg.volumes.get(volume)
        if vc is None:
            return 0
        if self._session is not None:
            return self._inventory_used(volume)
        if volume in self._used_cache:
            return self._used_cache[volume]
        total = sum(o.size for o in self._walk_volume(volume))
        self._used_cache[volume] = total
        return total

    def _inventory_used(self, volume: str) -> int:
        """SUM(size) over the volume's inventory rows. A volume with no rows
        at all is scanned once to bootstrap the table -- covering an install
        upgraded from before the inventory existed, where the migration
        can't know the volume paths."""
        assert self._session is not None
        from sqlalchemy import func, select

        from civex.db.models import StoredObject

        if volume not in self._bootstrapped:
            has_rows = self._session.execute(
                select(StoredObject.sha256)
                .where(StoredObject.volume == volume)
                .limit(1)
            ).first()
            if has_rows is None:
                self._reconcile_volume(volume)
            self._bootstrapped.add(volume)
        total = self._session.execute(
            select(func.coalesce(func.sum(StoredObject.size), 0)).where(
                StoredObject.volume == volume
            )
        ).scalar_one()
        return int(total)

    # -- tracked drives: read where they are, never changed ------------------
    #
    # A tracked volume (`VolumeConfig.kind == "tracked"`) is a drive whose
    # files Civex fingerprinted where they are (`tracked_files`). Its copies
    # are read like any other, but nothing is ever written, moved, renamed or
    # removed there: every method that would asks `_mutable` first, the walks
    # and clean-ups pass it by, new content is never deduplicated onto it, and
    # no tracked file is hard-linked anywhere (a link is the same file: a
    # change of mode or content made through it changes the original). Its
    # marker is Civex's own file and the one thing written there
    # (`write_tracked_marker`). tests/services/test_tracked_read_only.py holds
    # every way in to this rule.

    def is_tracked(self, volume: str | None) -> bool:
        """Whether `volume` is a tracked drive (read only, ever)."""
        vc = self._cfg.volumes.get(volume) if volume else None
        return vc is not None and vc.tracked

    def _mutable(self, volume: str) -> None:
        """Refuse anything that would change a tracked drive: the one rule."""
        if self.is_tracked(volume):
            raise TrackedReadOnlyError(
                f"'{self._cfg.label_of(volume)}' is a tracked drive: Civex only "
                "reads its files, and never changes, moves or removes them."
            )

    def _tracked_rows(
        self, sha256: str, volume: str
    ) -> list[tuple[Path, tracked_index.Tracked]]:
        """The files of the drive the index says hold this content."""
        if self._session is None:
            return []
        root = self._resolve_path(self._cfg.volumes[volume])
        rows = tracked_index.paths_of(self._session, volume, [sha256]).get(sha256, [])
        return [(root / r.path, r) for r in rows]

    def _tracked_present(self, sha256: str, volume: str) -> Path | None:
        """A file of the drive holding this content that still has the size
        and modification time it was fingerprinted with (the check made on
        every use of a tracked file), else None."""
        for path, row in self._tracked_rows(sha256, volume):
            if str(path) in SUSPECT:
                continue
            try:
                st = self._stat(volume, path)
            except (OSError, VolumeNotResponding):
                continue
            if tracked_unchanged(st, row):
                return path
        return None

    def tracked_file(self, volume: str, path: str) -> Path:
        """Where a tracked file (`path` from the drive's root) is now."""
        vc = self._cfg.volumes[volume]
        return self._resolve_path(vc) / path

    def tracked_place_of(self, path: Path | str) -> tuple[str, str] | None:
        """(drive key, tracked folder) when `path` is in a tracked folder (or
        is one, or holds one), else None: such a place is never written to."""
        here = os.path.realpath(path)
        for name, vc in self._cfg.volumes.items():
            if not vc.tracked:
                continue
            root = self._resolve_path(vc)
            for folder in vc.folders:
                there = os.path.realpath(root / folder)
                if _within(here, there) or _within(there, here):
                    return name, folder
        return None

    def refuse_tracked_place(self, path: Path | str) -> None:
        """Refuse to make or write anything at `path` in a tracked folder."""
        found = self.tracked_place_of(path)
        if found is not None:
            raise TrackedReadOnlyError(
                f"{path} is in a folder tracked on '{self._cfg.label_of(found[0])}'"
                ": Civex never writes there. Choose a folder outside it."
            )

    def _verify_tracked(self, sha256: str, volume: str) -> bool:
        """Hash each of the drive's files said to hold this content; those
        that don't (or are no longer as fingerprinted) are flagged changed,
        never removed. Whether one still holds it."""
        if self._session is None:
            return False
        changed: list[str] = []
        held = False
        moved: list[tracked_index.Tracked] = []
        for path, row in self._tracked_rows(sha256, volume):
            try:
                st = self._stat(volume, path)
            except (OSError, VolumeNotResponding):
                continue  # missing: a check says so; not changed
            how = tracked_match(st, row)
            if how != DIFFERENT and _hash_file(path) == sha256:
                held = True
                if how == SHIFTED:  # the same file, its time moved: kept
                    moved.append(
                        tracked_index.Tracked(
                            row.path, row.sha256, row.size, st.st_mtime_ns, row.state
                        )
                    )
            else:
                log.warning("%s on tracked %s has changed", row.path, volume)
                changed.append(row.path)
        if moved:
            tracked_index.upsert(self._session, volume, moved)
        if changed:
            tracked_index.set_state(
                self._session, volume, changed, tracked_index.CHANGED
            )
            self.forget_tracked_copies(volume, [sha256])
        return held

    def flag_suspects(self) -> None:
        """Tracked files found changed while read (`SUSPECT`, this process
        only) are flagged changed in the index, so the finding outlives the
        process once the caller commits (a check, verify and each send of
        files call it). They stay suspect here as well."""
        if not SUSPECT or self._session is None:
            return
        for name, vc in self._cfg.volumes.items():
            if not vc.tracked:
                continue
            root = str(self._resolve_path(vc))
            rels = [
                Path(os.path.relpath(p, root)).as_posix()
                for p in list(SUSPECT)
                if _within(p, root)
            ]
            if not rels:
                continue
            rows = tracked_index.get(self._session, name, rels)
            ok = [r for r in rows.values() if r.state == tracked_index.OK]
            if ok:
                tracked_index.set_state(
                    self._session, name, [r.path for r in ok], tracked_index.CHANGED
                )
                self.forget_tracked_copies(name, {r.sha256 for r in ok})

    def forget_tracked_copies(self, volume: str, shas: Iterable[str]) -> None:
        """Forget the drive's copy of each content no ok file of it holds any
        more (records using it then use another copy, or none). Inventory
        only: nothing on the drive is touched."""
        if self._session is None:
            return
        wanted = list(dict.fromkeys(shas))
        left = tracked_index.copies_left(self._session, volume, wanted)
        for sha in wanted:
            if sha not in left:
                inventory.forget_copy(self._session, sha, volume)
        self._used_cache.pop(volume, None)

    def record_tracked(self, volume: str, rows: list[tracked_index.Tracked]) -> None:
        """Record fingerprinted files of the drive: the index, and a copy of
        each content in the inventory (verified: it was just hashed)."""
        if self._session is None or not rows:
            return
        tracked_index.upsert(self._session, volume, rows)
        good = [r for r in rows if r.state == tracked_index.OK]
        if good:
            inventory.upsert_copies(
                self._session,
                [(r.sha256, volume, r.size) for r in good],
                verified=True,
            )
        self._used_cache.pop(volume, None)

    def write_tracked_marker(self, volume_id: str, root: Path) -> bool:
        """Write a tracked drive's identity marker at `root`: the one file
        Civex writes on a tracked drive. False when the drive won't take it
        (a read-only share)."""
        return self._write_marker(root, volume_id)

    def find_tracked_root(self, volume: str) -> Path | None:
        """Where the drive is now, judged by its marker: its configured path
        when the marker there is its own, else the connected drive carrying
        its marker (a drive letter or mount point that changed). None when
        no connected drive carries it."""
        vc = self._cfg.volumes[volume]
        if not vc.tracked or not vc.id or not vc.marker:
            return None
        configured = Path(vc.path)
        for root in [configured, *_drive_roots()]:
            try:
                found = fs_locations.guarded(f"{root}#marker", _read_marker, root)
            except fs_locations.Unresponsive:
                continue
            if found == vc.id:
                return root
        return None

    # -- volume status: the single place that decides ------------------------
    #
    # Every code path that asks "can I use this volume?" -- writes, stats,
    # directory walks, inventory reconcile -- goes through volume_status().
    # Nothing else stats a volume root or reads its marker to decide that, so
    # changing what "usable" means is a change to this one method.
    #
    # A volume's identity is a UUID held in its VolumeConfig (`id`, in
    # config.toml) and repeated in a `.civex-volume` marker file in its root.
    # It is separate from the volume's name (its permanent key) and its label
    # (what it is called, which may change). It is *enforced* only for
    # volumes outside the project: a drive can only be unplugged, or swapped
    # for another, if it lives outside the project, and enforcing a marker on
    # the default `_civex/objects` would let a deleted dotfile lock a
    # single-volume install out of its own uploads. Without a database
    # session (standalone use) there is no identity to check at all.

    def _probe_volume(self, name: str) -> tuple[VolumeStatus | None, str | None]:
        """(an offline status if the volume's root can't be reached, else None;
        the identity marker found there). A volume outside the project may be a
        network mount that has stopped answering, so it is probed under a time
        limit and reported offline rather than freezing the caller."""
        vc = self._cfg.volumes.get(name)
        if vc is None:
            return (
                VolumeStatus(
                    VOLUME_OFFLINE,
                    "volume not configured",
                    "Add it with `civex store add`.",
                ),
                None,
            )
        root = self._resolve_path(vc)
        try:
            if self._inside_project(vc):
                problem, marker = _probe_root(root)
            else:
                problem, marker = fs_locations.guarded(str(root), _probe_root, root)
        except fs_locations.Unresponsive as e:
            return (
                VolumeStatus(
                    VOLUME_OFFLINE,
                    f"not responding: {root} ({e})",
                    "Check the network connection or the drive, then try again.",
                ),
                None,
            )
        if problem is not None:
            return (
                VolumeStatus(
                    VOLUME_OFFLINE,
                    problem,
                    "Plug the drive in, or change the volume's path.",
                ),
                None,
            )
        return None, marker

    def _path_status(self, name: str) -> VolumeStatus | None:
        """An offline status if the volume's root can't be reached, else None."""
        return self._probe_volume(name)[0]

    def volume_status(self, name: str) -> VolumeStatus:
        vc = self._cfg.volumes.get(name)
        if vc is not None and vc.tracked:
            return self._tracked_status(name)
        offline, marker = self._probe_volume(name)
        if offline is not None:
            return offline
        vc = self._cfg.volumes[name]
        root = self._resolve_path(vc)

        if not self._inside_project(vc):
            if vc.id is None:
                owner = next(
                    (
                        n
                        for n, other in self._cfg.volumes.items()
                        if n != name and other.id and other.id == marker
                    ),
                    None,
                )
                if owner is not None:
                    return VolumeStatus(
                        VOLUME_WRONG_DRIVE,
                        f"{root} is the drive of volume '{self._cfg.label_of(owner)}', "
                        f"not '{vc.display}'",
                        f"Plug in the drive for '{vc.display}', or change the volume's path.",
                    )
            elif marker != vc.id:
                seen = (
                    f"the marker of a different volume ({marker[:8]}...)"
                    if marker
                    else "no volume marker"
                )
                return VolumeStatus(
                    VOLUME_WRONG_DRIVE,
                    f"expected volume '{vc.display}' ({vc.id[:8]}...) at {root}, found {seen}",
                    "Plug in the right drive. If this is the right drive, adopt it "
                    "to give it this volume's identity.",
                )

        verified = vc.id if vc.id and marker == vc.id else None
        if vc.state == "readonly":
            return VolumeStatus(VOLUME_READONLY, "marked read-only", volume_id=verified)
        if vc.state == "retired":
            return VolumeStatus(VOLUME_RETIRED, "retired", volume_id=verified)
        return VolumeStatus(VOLUME_ONLINE, volume_id=verified)

    def _tracked_status(self, name: str) -> VolumeStatus:
        """A tracked drive's status: read-only whenever it can be used. Its
        identity is its marker; a drive whose marker is gone is shown as
        missing until the person picks it by hand (never matched or given a
        marker on its own). One kept without a marker (a read-only share) is
        judged by its tracked folders being there."""
        vc = self._cfg.volumes[name]
        offline, marker = self._probe_volume(name)
        if vc.marker and (offline is not None or marker != vc.id):
            if self._follow_tracked(name):
                offline, marker = self._probe_volume(name)
        if offline is not None:
            return VolumeStatus(
                VOLUME_OFFLINE,
                offline.reason,
                "Connect the drive. If it is connected, pick it on the drive's page.",
            )
        root = self._resolve_path(vc)
        if vc.marker and marker != vc.id:
            seen = "a different drive's marker" if marker else "no Civex marker"
            return VolumeStatus(
                VOLUME_WRONG_DRIVE,
                f"expected the tracked drive '{vc.display}' at {root}, found {seen}",
                "Pick the drive by hand on the drive's page.",
            )
        if (
            not vc.marker
            and vc.folders
            and not any((root / f).is_dir() for f in vc.folders)
        ):
            return VolumeStatus(
                VOLUME_WRONG_DRIVE,
                f"none of the tracked folders is at {root}",
                "Pick the drive by hand on the drive's page.",
            )
        return VolumeStatus(
            VOLUME_READONLY,
            "tracked: Civex only reads it",
            volume_id=vc.id if vc.marker else None,
        )

    def volume_label(self, name: str) -> str:
        """What volume `name` is called (its label, else the name)."""
        return self._cfg.label_of(name)

    def resolve_volume(self, ref: str) -> str:
        """The key of the volume `ref` names (`StoreConfig.resolve_volume`)."""
        return self._cfg.resolve_volume(ref)

    def volume_available(self, name: str) -> bool:
        return self.volume_status(name).reachable

    # -- volume identity ----------------------------------------------------
    #
    # A volume's id lives in its VolumeConfig (config.toml, next to its path)
    # and is repeated in the marker file. These methods change the in-memory
    # config and the marker; the caller (StoreService) persists the config.

    def register_volume(self, name: str) -> VolumeStatus:
        """Give `name` an identity if it has none. Leaves a drive that
        belongs to another volume alone."""
        self._mutable(name)  # a tracked drive gets its marker when picked
        status = self.volume_status(name)
        if self._cfg.volumes[name].id is None and status.state == VOLUME_ONLINE:
            self._assign_identity(name)
            return self.volume_status(name)
        return status

    def adopt_volume(self, name: str) -> VolumeStatus:
        """Declare that the drive at this volume's path *is* the volume,
        whatever its marker says: rewrite the marker with the volume's id (or
        give the volume one, if it has none yet). Not a tracked drive: that
        is picked by hand, and checked (`TrackingService.pick_drive`)."""
        self._mutable(name)
        offline = self._path_status(name)
        if offline is not None:
            raise VolumeUnavailableError(
                f"Cannot adopt '{self._cfg.label_of(name)}': {offline.reason}. {offline.fix}"
            )
        self._assign_identity(name)
        return self.volume_status(name)

    def _assign_identity(self, name: str) -> None:
        """Make the marker in `name`'s root carry the volume's id, first
        choosing one if it has none: the id already in the marker when no
        other configured volume has it (a drive from another project, a lost
        config), otherwise a new one."""
        vc = self._cfg.volumes[name]
        root = self._resolve_path(vc)
        vid = vc.id
        if vid is None:
            marker = _read_marker(root)
            taken = {v.id for n, v in self._cfg.volumes.items() if n != name and v.id}
            vid = marker if marker and marker not in taken else str(uuid.uuid4())
        if not self._write_marker(root, vid):
            raise VolumeUnavailableError(f"Cannot write a volume marker in {root}")
        vc.id = vid

    @staticmethod
    def _write_marker(root: Path, vid: str) -> bool:
        try:
            tmp = root / f"{_MARKER_FILENAME}.tmp"
            tmp.write_text(vid + "\n", encoding="utf-8")
            os.replace(tmp, root / _MARKER_FILENAME)
        except OSError:
            log.warning("Cannot write the volume marker in %s", root, exc_info=True)
            return False
        return True

    # -- on-demand creation -------------------------------------------------

    def _inside_project(self, vc: VolumeConfig) -> bool:
        """True for a volume whose path is relative and stays within the
        project root (the default `_civex/objects`). Only those may be
        created on demand: an absolute path can sit under a mount point that
        is currently empty, and creating it would silently write to the
        parent filesystem instead of the drive that belongs there."""
        if Path(vc.path).is_absolute():
            return False
        root = Path(os.path.normpath(self._root))
        return Path(os.path.normpath(root / vc.path)).is_relative_to(root)

    def _ensure_volume(self, name: str) -> VolumeStatus:
        """volume_status() for a volume about to be written: first creates
        the root if (and only if) the volume lives inside the project -- the
        one place a root is ever created implicitly. A volume's identity is
        never assigned here: that changes config.toml, which an upload must
        not do (`store add` and `store adopt` do it)."""
        status = self.volume_status(name)
        vc = self._cfg.volumes.get(name)
        if vc is None:
            return status
        if not status.reachable and self._inside_project(vc):
            try:
                self._resolve_path(vc).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                return VolumeStatus(VOLUME_OFFLINE, f"cannot create {vc.path}: {e}")
            status = self.volume_status(name)
        return status

    def _was_initialised(self, name: str) -> bool:
        """Whether this volume root has ever held objects written by this
        store. Every write appends to <root>/manifest.jsonl, which nothing
        deletes, so its absence means "an empty directory", not "a volume
        someone emptied". Used for a volume with no identity yet, where
        reconcile can't otherwise tell an unmounted mount point from an
        emptied drive."""
        vc = self._cfg.volumes.get(name)
        return vc is not None and (self._resolve_path(vc) / "manifest.jsonl").is_file()

    def _can_write(self, volume: str, incoming_size: int) -> tuple[bool, str]:
        vc = self._cfg.volumes.get(volume)
        if vc is None:
            return False, "volume not configured"

        status = self._ensure_volume(volume)
        if not status.writable:
            return False, f"volume {status.state.replace('_', ' ')}: {status.reason}"
        path = self._resolve_path(vc)

        if vc.allocated_gb is not None:
            allocated = int(vc.allocated_gb * 1024**3)
            used = self._civex_used(volume)
            if used + incoming_size > allocated:
                remaining = max(0, allocated - used)
                return False, (
                    f"allocation limit reached "
                    f"({remaining / 1_048_576:.0f} MB of {vc.allocated_gb:.1f} GB remaining)"
                )

        try:
            disk = self._disk_usage(vc, path)
        except (OSError, fs_locations.Unresponsive) as e:
            return False, f"cannot check disk space: {e}"
        full_bytes = int(self._cfg.full_below_gb * 1024**3)
        if disk.free < full_bytes + incoming_size:
            return False, (
                f"disk too full ({disk.free / 1_048_576:.0f} MB free, "
                f"need {self._cfg.full_below_gb:.1f} GB headroom)"
            )

        return True, ""


# Backward-compat alias so existing imports don't break immediately.
LocalFileObjectStore = VolumeAwareFileObjectStore
