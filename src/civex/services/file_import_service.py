"""Bringing a folder of files in as records: the importer's one backend.

Not a workflow, and no second engine. Like the spreadsheet import
(`import_service`), it calls what already exists: the one walker
(`folder_scan`), the one path-reading engine (`domain/path_fields`, applied by
`filename_extract`), the store's own copy (`FileService.store`, which hashes
while it copies and keeps one copy of any content), the record service's add
and patch (the host API Save as records uses, through a `WorkflowContext`),
the lookup Save as records matches rows with (`found_by_key`) and the one
duplicate rule (`domain/file_import.classify`).

The steps a person takes, each a method here, shared by the API and the CLI:

1. `scan` a folder: names, sizes and counts only, nothing opened.
2. `propose` fields from the scan's sample paths; the person confirms or
   corrects them (`preview` shows what rules read from sample paths).
3. `check` the import against the whole folder: how many files fit, how
   many bytes would be copied, the room for them, what would be sent to the
   host, about how long it takes.
4. `run` it: each file that fits is copied into the store (hashed as it is
   copied), classified, and made a record, a batch at a time, each batch
   committed on its own (a write transaction is never held across copying).
   It stops at the next chunk when asked and carries on where it stopped
   (`file_import_runs`).
5. `decide` on the files a run left out for the person.

Saved imports are kept as files in `_civex/imports/<key>.json` on this
computer (an import reads folders on this computer, so it is never offered by
a host serving other people's projects: `features.SERVER_PATH_IMPORT`).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from civex.domain import features, file_import as fi, path_fields, permissions
from civex.domain.dtos import FileRef, RoomSummary
from civex.domain.exceptions import (
    AllVolumesFull,
    CivexError,
    CopyStopped,
    FeatureUnavailableError,
    NotFoundError,
    ValidationError,
)
from civex.domain.field_descriptors import UPLOAD_KEY
from civex.domain.naming import slugify, validate_name
from civex.pid_lock import LockBusy, pid_lock
from civex.pid_lock import held as pid_lock_held
from civex.services import folder_scan
from civex.services.tracking_service import FileChangedWhileRead
from civex.services.file_import_runs import (
    ADDED,
    DONE,
    FAILED,
    FAILED_RUN,
    LEFT,
    REPLACED,
    RUNNING,
    SKIPPED,
    STOPPED,
    UNFIT,
    FileRow,
    RunInfo,
    RunStore,
    undo_to,
)

if TYPE_CHECKING:
    from civex.context import AppContext
    from civex.workflows.workflow_context import WorkflowContext

log = logging.getLogger(__name__)

#: Files a run copies and saves between commits, and the bytes at most.
BATCH_FILES = 50
BATCH_BYTES = 2 * 1024**3
#: Unfitting paths named per reason in a check.
UNFIT_EXAMPLES = 5
#: Reading the drive to estimate its speed: at most this long, this much.
_RATE_SECONDS = 1.5
_RATE_BYTES = 256 * 1024**2
_FILE_DTYPES = ("file", "file_list")


@dataclass
class UnfitGroup:
    reason: str
    files: int = 0
    examples: list[str] = field(default_factory=list)


@dataclass
class ImportCheck:
    """What running an import on a folder would do, before anything is copied."""

    files: int  # files that fit
    bytes: int  # their bytes: at most what is copied
    unfit: int  # files of the chosen types whose path doesn't fit
    unfit_groups: list[UnfitGroup]
    left_out: int  # files not of the chosen types or folders
    room: RoomSummary | None  # None: files are kept in a bucket
    sends_to_host_bytes: int  # at most this goes up in sync (0: none)
    read_rate: float | None  # bytes a second the drive was read at
    estimate_seconds: float | None
    confirm_above: int  # a run of more bytes than this needs them repeated
    problems: list[str]  # what stops the run
    warnings: list[str]
    stopped: bool = False
    track: bool = False  # the files are read where they are, not copied


@dataclass
class SavedImport:
    key: str
    spec: fi.FileImportSpec
    runs: int
    last_run: RunInfo | None


def import_key(name: str) -> str:
    """The file name a saved import is kept under, from its name."""
    key = re.sub(r"[^a-z0-9_-]+", "-", slugify(name).lower()).strip("-_")
    return key or "import"


class FileImportService:
    def __init__(self) -> None:
        # Set by `build_context` once the context exists.
        self._app_ctx: AppContext | None = None
        self._pacers: dict[str, Any] = {}

    @property
    def _ctx(self) -> AppContext:
        assert self._app_ctx is not None
        return self._app_ctx

    # -- where things are kept ----------------------------------------------

    def _home(self) -> Path:
        return self._ctx.config.civex_dir / "imports"

    @property
    def runs(self) -> RunStore:
        return RunStore(self._home() / "runs")

    def offered(self) -> None:
        """Refuse (501) where the host doesn't read folders on its computer."""
        if not features.enabled(self._ctx.features, features.SERVER_PATH_IMPORT):
            raise FeatureUnavailableError(features.SERVER_PATH_IMPORT)

    def check_folder(self, folder: str) -> None:
        """Refuse a folder that isn't one on this computer, before any work."""
        self._root(folder)

    def _root(self, folder: str) -> Path:
        """The folder to read, which must be a folder on this computer."""
        self.offered()
        root = Path(folder).expanduser()
        if not root.is_absolute() or not root.is_dir():
            raise ValidationError(f"'{folder}' is not a folder on this computer.")
        return root

    # -- saved imports ------------------------------------------------------

    def _saved_path(self, key: str) -> Path:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", key or ""):
            raise NotFoundError(f"No saved import '{key}'.")
        return self._home() / f"{key}.json"

    def list_saved(self) -> list[SavedImport]:
        self.offered()
        home = self._home()
        if not home.is_dir():
            return []
        out: list[SavedImport] = []
        for path in sorted(home.glob("*.json")):
            spec = fi.FileImportSpec.from_dict(
                json.loads(path.read_text(encoding="utf-8"))
            )
            runs = self.runs.list(saved=path.stem)
            out.append(
                SavedImport(path.stem, spec, len(runs), runs[0] if runs else None)
            )
        return out

    def get_saved(self, key: str) -> fi.FileImportSpec:
        self.offered()
        path = self._saved_path(key)
        if not path.is_file():
            raise NotFoundError(f"No saved import '{key}'.")
        return fi.FileImportSpec.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def save(self, spec: fi.FileImportSpec, key: str | None = None) -> str:
        """Keep the import to run again (as `key`, else a key made from its
        name, new). Saving changes nothing in the project."""
        self.offered()
        problems = fi.problems(spec)
        if problems:
            raise ValidationError(" ".join(problems))
        if key is None:
            base = import_key(spec.name)
            key, n = base, 2
            while self._saved_path(key).exists():
                key = f"{base}_{n}"
                n += 1
        path = self._saved_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(spec.to_dict(), indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return key

    def delete_saved(self, key: str) -> None:
        self.offered()
        path = self._saved_path(key)
        if not path.is_file():
            raise NotFoundError(f"No saved import '{key}'.")
        path.unlink()

    # -- looking ------------------------------------------------------------

    def scan(
        self,
        folder: str,
        should_stop: Callable[[], bool] | None = None,
        progress: Callable[[folder_scan.ScanSummary], None] | None = None,
    ) -> folder_scan.ScanSummary:
        """What is in the folder: names, sizes and counts, nothing opened."""
        return folder_scan.summarise(
            self._root(folder), should_stop=should_stop, progress=progress
        )

    def propose(
        self, samples: list[str], spec: fi.FileImportSpec | None = None
    ) -> list[path_fields.Proposal]:
        """The shapes of the sample paths and the fields that vary in them.
        With `spec`, only the samples its rules don't read yet (a shape to
        add); a proposed field is named like a field of the kind when it
        names one, so it fills that field."""
        self.offered()
        paths = [path_fields.normalise(p) for p in samples]
        if spec is not None:
            paths = [
                p
                for p in paths
                if folder_scan.matches(p, spec.extensions, spec.folders)
                and path_fields.apply(p, spec.rules).problem is not None
            ]
        return path_fields.propose(paths)

    def teach(self, spec: fi.FileImportSpec, samples: list[str]) -> fi.FileImportSpec:
        """`spec` with the most common shape of the sample paths its rules
        don't read yet added (`path_fields.merge`): a field it already fills
        gets another pattern, a new one is added."""
        shapes = self.propose(samples, spec)
        if not shapes:
            return spec
        return replace(spec, rules=path_fields.merge(spec.rules, shapes[0]))

    def preview(
        self, spec: fi.FileImportSpec, samples: list[str]
    ) -> list[tuple[str, path_fields.Reading]]:
        """What the rules read from each sample path of the chosen types."""
        self.offered()
        problems = path_fields.check(spec.rules)
        if problems:
            raise ValidationError(" ".join(problems))
        out = []
        for p in samples:
            p = path_fields.normalise(p)
            if folder_scan.matches(p, spec.extensions, spec.folders):
                out.append((p, path_fields.apply(p, spec.rules)))
        return out

    def _walk_fitting(
        self,
        root: Path,
        spec: fi.FileImportSpec,
        after: str | None = None,
        *,
        on_error: Callable[[str, OSError], None] | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> Iterator[tuple[folder_scan.ScannedFile, path_fields.Reading]]:
        """The files of `root` the import takes, with what their paths read;
        never the project's own folders (its drives may be on the same disk)."""
        for n, f in enumerate(
            folder_scan.walk(
                root, after=after, on_error=on_error, exclude=self._own_folders()
            )
        ):
            if stop is not None and n % 500 == 0 and stop():
                raise CopyStopped("Stopped.")
            if folder_scan.matches(f.path, spec.extensions, spec.folders):
                yield f, path_fields.apply(f.path, spec.rules)

    def _own_folders(self) -> set[str]:
        """The project folder and every storage drive's, as real paths (not
        a tracked drive's: it is the person's own files)."""
        config = self._ctx.config
        root = config.project_root
        out = {os.path.realpath(root)}
        for v in (config.store.volumes if config.store else {}).values():
            if not v.tracked:
                out.add(os.path.realpath(root / Path(v.path).expanduser()))
        return out

    def _keying(self, spec: fi.FileImportSpec) -> tuple[dict[str, str], str | None]:
        """How values are compared: the rules' fields and types, and the
        collection's zone (an offset-less datetime is read in it)."""
        dtypes = {r.field: r.dtype for r in spec.rules}
        try:
            tz = self._ctx.collection_svc.get(spec.collection).timezone
        except NotFoundError:
            tz = None
        # A datetime field's own zone comes first, as the record service
        # reads it (one zone for all: the import's datetime fields share it).
        try:
            schema = self._ctx.schema_svc.get(spec.kind)
        except NotFoundError:
            return dtypes, tz
        for rf in self._ctx.schema_svc.collect_fields(schema):
            zone = (rf.field.restrictions or {}).get("timezone")
            if rf.field.name in dtypes and dtypes[rf.field.name] == "datetime" and zone:
                return dtypes, zone
        return dtypes, tz

    def check(
        self,
        spec: fi.FileImportSpec,
        folder: str,
        should_stop: Callable[[], bool] | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> ImportCheck:
        """What running `spec` on `folder` would do (see `ImportCheck`):
        the whole folder is walked once, names only."""
        root = self._root(folder)
        problems = fi.problems(spec)
        warnings: list[str] = []
        fits = bytes_ = unfit = left_out = 0
        groups: dict[str, UnfitGroup] = {}
        biggest: tuple[int, str] | None = None
        stopped = False
        told = time.monotonic()
        unreadable: list[str] = []
        for f in folder_scan.walk(
            root,
            on_error=lambda p, e: unreadable.append(p),
            exclude=self._own_folders(),
        ):
            now = time.monotonic()
            if now - told >= 0.5:
                told = now
                if should_stop is not None and should_stop():
                    stopped = True
                    break
                if progress is not None:
                    progress(fits, bytes_)
            if not folder_scan.matches(f.path, spec.extensions, spec.folders):
                left_out += 1
                continue
            reading = path_fields.apply(f.path, spec.rules)
            if reading.problem is not None:
                unfit += 1
                reason = _reason(reading.problem)
                g = groups.get(reason)
                if g is None and len(groups) < 50:
                    g = groups[reason] = UnfitGroup(reason)
                if g is not None:
                    g.files += 1
                    if len(g.examples) < UNFIT_EXAMPLES:
                        g.examples.append(f.path)
                continue
            fits += 1
            bytes_ += f.size
            if biggest is None or f.size > biggest[0]:
                biggest = (f.size, f.path)
        if unreadable:
            warnings.append(
                f"{len(unreadable)} folders or files can't be read, such as "
                f"{unreadable[0]}; they are left out."
            )
        tracking = spec.keep == fi.TRACK
        if tracking:
            problems += self._tracking_problems(root)
        room = None if tracking else self._room(spec)
        if room is not None and bytes_ > room.connected_bytes:
            warnings.append(
                f"Up to {_size(bytes_)} may be copied and the drives connected "
                f"now have room for {_size(room.connected_bytes)}. Files already "
                "in Civex are not copied again; a run stops when the room runs out."
            )
        if fits == 0:
            problems.append("No file fits the import.")
        rate = _read_rate(root / biggest[1]) if biggest else None
        sends = self._sends_to_host(spec, bytes_)
        return ImportCheck(
            files=fits,
            bytes=bytes_,
            unfit=unfit,
            unfit_groups=sorted(groups.values(), key=lambda g: -g.files),
            left_out=left_out,
            room=room,
            sends_to_host_bytes=sends,
            read_rate=rate,
            estimate_seconds=bytes_ / rate if rate else None,
            confirm_above=fi.CONFIRM_ABOVE,
            problems=problems,
            warnings=warnings,
            stopped=stopped,
            track=spec.keep == fi.TRACK,
        )

    def _tracking_problems(self, root: Path) -> list[str]:
        """Why the folder can't be tracked where it is, if it can't."""
        try:
            self._ctx.tracking_svc.can_track(str(root))
        except (ValidationError, FeatureUnavailableError) as e:
            return [str(e)]
        return []

    def _collection_id(self, spec: fi.FileImportSpec) -> str | None:
        try:
            return str(self._ctx.collection_svc.get(spec.collection).id)
        except NotFoundError:
            return None

    def _room(self, spec: fi.FileImportSpec) -> RoomSummary | None:
        return self._ctx.file_svc.room(self._collection_id(spec))

    def _sends_to_host(self, spec: fi.FileImportSpec, size: int) -> int:
        """At most how much of the copied files sync would send to the host:
        none without a host, or when the file field keeps its files on the
        devices (`upload_to_host` off). The setting is never changed here."""
        if not self._ctx.config.sync.remote:
            return 0
        try:
            schema = self._ctx.schema_svc.get(spec.kind)
        except NotFoundError:
            return size
        for rf in self._ctx.schema_svc.collect_fields(schema):
            if rf.field.name == spec.file_field:
                if (rf.field.restrictions or {}).get(UPLOAD_KEY) is False:
                    return 0
        return size

    # -- running ------------------------------------------------------------

    def start(
        self,
        spec: fi.FileImportSpec,
        folder: str,
        *,
        confirm_bytes: int | None = None,
        limit: int | None = None,
        saved: str | None = None,
        read_limit: int | None = None,
    ) -> RunInfo:
        """Check the import can run and make its run, at once (nothing is
        walked here: `run` first counts what it will copy, then copies). A run
        of more than `CONFIRM_ABOVE` bytes copies only when `confirm_bytes`
        (the size the person was shown, by the check) is at least what it
        counts, else it stops asking for the size; so no terabyte copy starts
        by accident. `limit`: only the first files (a try). `read_limit`:
        files kept where they are are read at most this many bytes a second
        (None: as fast as the drive gives them)."""
        root = self._root(folder)
        problems = fi.problems(spec)
        if problems:
            raise ValidationError(" ".join(problems))
        self._may_run(spec)
        info = RunInfo(
            id=self.runs.new_id(),
            folder=str(root),
            spec=spec.to_dict(),
            saved=saved,
            limit=limit,
            confirmed_bytes=confirm_bytes,
            read_limit=read_limit,
        )
        if spec.keep == fi.TRACK:
            # Refused now if it can't be tracked; but nothing is written on
            # the drive or in the settings until the run's size is confirmed
            # (`_place_tracked`): a run never confirmed leaves nothing.
            self._ctx.tracking_svc.can_track(str(root))
        if saved is not None:
            self.save(replace(spec, last_folder=str(root)), saved)
        return self.runs.create(info)

    def resume(self, run_id: str, *, confirm_bytes: int | None = None) -> RunInfo:
        """Make a stopped run ready to carry on (`run` it again).
        `confirm_bytes`: the size the person confirmed (see `start`)."""
        self.offered()
        info = self.run_info(run_id)
        if info.status == DONE:
            raise ValidationError("That import has finished.")
        if pid_lock_held(self.runs.lock_path(run_id)):
            raise ValidationError(_BUSY)
        if confirm_bytes is not None:
            info.confirmed_bytes = max(info.confirmed_bytes or 0, confirm_bytes)
        info.needs_confirm = None
        info.status, info.error, info.finished = RUNNING, None, None
        self.runs.save(info)
        return info

    def run_info(self, run_id: str) -> RunInfo:
        info = self.runs.get(run_id)
        if info is None:
            raise NotFoundError(f"No import run '{run_id}'.")
        return info

    def _may_run(self, spec: fi.FileImportSpec) -> None:
        """Every permission the run needs, asked before anything changes."""
        ctx = self._ctx
        perms = ctx.project.permissions
        try:
            dataset = ctx.collection_svc.get(spec.collection)
        except NotFoundError:
            if not spec.new_collection:
                raise
            perms.require(permissions.CHANGE_STRUCTURE)
            return
        perms.require(permissions.WRITE_RECORDS, dataset.id)
        perms.require(permissions.ADD_FILES, dataset.id)
        if self._makes_structure(spec):
            perms.require(permissions.CHANGE_STRUCTURE)

    def _makes_structure(self, spec: fi.FileImportSpec) -> bool:
        try:
            schema = self._ctx.schema_svc.get(spec.kind)
        except NotFoundError:
            return True
        have = {rf.field.name for rf in self._ctx.schema_svc.collect_fields(schema)}
        wanted = [r.field for r in spec.rules] + [spec.file_field]
        return any(name not in have for name in wanted)

    def _prepare(self, spec: fi.FileImportSpec) -> str:
        """Make what the import asks for and isn't there yet (the collection
        only when the person asked for it, the kind, the fields), and say the
        file field's type. Asking again changes nothing."""
        ctx = self._ctx
        try:
            ctx.collection_svc.get(spec.collection)
        except NotFoundError:
            if not spec.new_collection:
                raise
            ctx.collection_svc.create(spec.collection.strip())
        schemas = ctx.schema_svc
        try:
            schema = schemas.get(spec.kind)
        except NotFoundError:
            if not spec.kind_label:
                raise
            validate_name(spec.kind, "key")
            schemas.create(spec.kind, label=spec.kind_label)
            schema = schemas.get(spec.kind)
        if schema.parent_id:
            raise ValidationError(
                f"'{schema.name}' records belong inside another record, so "
                "files can't be brought in as them on their own."
            )
        have = {rf.field.name: rf.field for rf in schemas.collect_fields(schema)}
        file_field = have.get(spec.file_field)
        if file_field is None:
            if not spec.create_file_field:
                raise ValidationError(f"There is no field '{spec.file_field}'.")
            validate_name(spec.file_field, "key")
            schemas.add_field(spec.kind, spec.file_field, "file", label="File")
            dtype = "file"
        elif file_field.dtype not in _FILE_DTYPES:
            raise ValidationError(f"'{spec.file_field}' is not a file field.")
        else:
            dtype = file_field.dtype
        for rule in spec.rules:
            if rule.field in have:
                continue
            if not rule.create:
                raise ValidationError(f"There is no field '{rule.field}'.")
            validate_name(rule.field, "key")
            schemas.add_field(
                spec.kind, rule.field, rule.dtype, label=rule.label or rule.field
            )
        return dtype

    def run(
        self,
        run_id: str,
        should_stop: Callable[[], bool] | None = None,
        progress: Callable[[RunInfo], None] | None = None,
    ) -> RunInfo:
        """Do the run (made by `start`, or stopped and `resume`d): copy, sort
        and save a batch of files at a time, from where it got to. Ends with
        the run's status: done, stopped (asked to, or out of room: run it
        again to carry on) or failed."""
        info = self.run_info(run_id)
        if info.status in (DONE,):
            return info
        try:
            with pid_lock(self.runs.lock_path(run_id)):
                return self._run_locked(info, should_stop, progress)
        except LockBusy:
            raise ValidationError(_BUSY) from None

    def _run_locked(
        self,
        info: RunInfo,
        should_stop: Callable[[], bool] | None,
        progress: Callable[[RunInfo], None] | None,
    ) -> RunInfo:
        run_id = info.id
        info = self.run_info(run_id)  # as it is now we hold it
        if info.status == DONE:
            return info
        info.status, info.error = RUNNING, None
        self.runs.save(info)
        spec = fi.FileImportSpec.from_dict(info.spec)
        stop = should_stop or (lambda: False)
        try:
            root = self._run_root(info)
            # The drive the folder is on: an empty mount point left behind
            # when it is unplugged is not it.
            device = root.stat().st_dev
            if not info.counted:
                self._count(info, root, spec, stop, progress)
            left = max(info.total_bytes - info.done_bytes, 0)
            if not _confirmed(left, info.confirmed_bytes):
                raise _NeedsConfirm(left)
            if spec.keep == fi.TRACK and info.tracked_volume is None:
                root = self._place_tracked(info, root)
                device = root.stat().st_dev
            self._may_run(spec)
            file_dtype = self._prepare(spec)
            self._ctx.commit()
            with self.runs.rows(run_id) as rows:
                self._settle(rows, spec)

                def unreadable(path: str, e: OSError) -> None:
                    # A drive unplugged (or a share dropped) stops the run, to
                    # carry on later; a folder it may not read is noted.
                    if not _still_there(root, device):
                        raise FolderGone(info.folder)
                    rows.write([FileRow(path, 0, 0, FAILED, reason=_why_unreadable(e))])

                batch: list[tuple[folder_scan.ScannedFile, path_fields.Reading]] = []
                size = fitting = 0
                for f, reading in self._walk_fitting(
                    root, spec, after=info.checkpoint, on_error=unreadable, stop=stop
                ):
                    if reading.problem is None:
                        if (
                            info.limit is not None
                            and info.done_files + fitting >= info.limit
                        ):
                            break
                        fitting += 1
                        size += f.size
                    batch.append((f, reading))
                    if len(batch) >= BATCH_FILES or size >= BATCH_BYTES:
                        self._batch(
                            info, spec, root, file_dtype, batch, rows, stop, device
                        )
                        batch, size, fitting = [], 0, 0
                        if progress is not None:
                            progress(info)
                    if stop():
                        raise CopyStopped("Stopped.")
                if batch:
                    self._batch(info, spec, root, file_dtype, batch, rows, stop, device)
            info.status = DONE
        except CopyStopped:
            self._ctx.rollback()
            info.status = STOPPED
        except _Grew:
            info.status = STOPPED
            info.error = (
                "The folder has grown since it was counted. Carry on to count it again."
            )
        except _NeedsConfirm as e:
            info.status, info.needs_confirm = STOPPED, e.size
            verb = "reads" if spec.keep == fi.TRACK else "copies"
            info.error = (
                f"This {verb} up to {_size(e.size)}. Confirm that size to go on."
            )
        except FolderGone:
            self._ctx.rollback()
            info.status = STOPPED
            info.error = (
                "The folder isn't there any more. Plug the drive back in and carry on."
            )
        except AllVolumesFull as e:
            self._ctx.rollback()
            info.status, info.error = STOPPED, f"Out of room: {e}"
        except Exception as e:
            self._ctx.rollback()
            info.status = FAILED_RUN
            info.error = str(e).splitlines()[0] if str(e) else type(e).__name__
            if not isinstance(e, CivexError):
                log.exception("file import %s failed", run_id)
        info.finished = time.time()
        with self.runs.rows(run_id) as rows:
            self._settle(rows, spec)
            info.counts = _counts(rows)
        self.runs.save(info)
        if progress is not None:
            progress(info)
        return info

    def _place_tracked(self, info: RunInfo, root: Path) -> Path:
        """The size confirmed: the folder is tracked on its drive from now on
        (its marker and settings entry written), and the run reads it there."""
        info.tracked_volume, info.tracked_folder = self._ctx.tracking_svc.place(
            str(root)
        )
        self.runs.save(info)
        return self._run_root(info)

    def _run_root(self, info: RunInfo) -> Path:
        """The folder a run reads: for files kept where they are, the tracked
        folder where its drive is now (found by its marker)."""
        if info.tracked_volume is None:
            return self._root(info.folder)
        self.offered()
        tracking = self._ctx.tracking_svc
        status = tracking.status(info.tracked_volume)
        if not status.reachable:
            raise FolderGone(info.folder)
        root = tracking.root(info.tracked_volume) / (info.tracked_folder or "")
        if not root.is_dir():
            raise FolderGone(info.folder)
        return root

    def _count(
        self,
        info: RunInfo,
        root: Path,
        spec: fi.FileImportSpec,
        stop: Callable[[], bool],
        progress: Callable[[RunInfo], None] | None,
    ) -> None:
        """What the run will copy: the files that fit and their bytes, by one
        walk of names, told as it goes (a stop keeps nothing: the next try
        counts again)."""
        info.total_files = info.total_bytes = 0
        told = time.monotonic()
        for f, reading in self._walk_fitting(root, spec, stop=stop):
            if reading.problem is not None:
                continue
            info.total_files += 1
            info.total_bytes += f.size
            if info.limit is not None and info.total_files >= info.limit:
                break
            now = time.monotonic()
            if now - told >= 0.5:
                told = now
                if stop():
                    raise CopyStopped("Stopped.")
                self.runs.save(info)
                if progress is not None:
                    progress(info)
        if info.total_files == 0:
            raise ValidationError("No file in the folder fits the import.")
        info.counted = True
        self.runs.save(info)

    def _settle(self, rows: Any, spec: fi.FileImportSpec) -> None:
        """Rows written before their database change was committed (a crash
        or failure between the two): kept when the record holds the file,
        else back to how they were. So a batch done again never makes a
        record twice."""
        while pending := rows.pending():
            ids = sorted({r.record_id for r in pending if r.record_id})
            held: dict[str, set[str]] = {}
            for rec in self._ctx.record_svc.get_many(ids, as_stored=True):
                held[str(rec.id)] = set(_shas_in(rec.data.get(spec.file_field)))
            saved = [
                r.path
                for r in pending
                if r.record_id and r.sha256 in held.get(r.record_id, set())
            ]
            kept = set(saved)
            rows.settle(saved, [r for r in pending if r.path not in kept])

    def _batch(
        self,
        info: RunInfo,
        spec: fi.FileImportSpec,
        root: Path,
        file_dtype: str,
        batch: list[tuple[folder_scan.ScannedFile, path_fields.Reading]],
        rows: Any,
        stop: Callable[[], bool],
        device: int,
    ) -> None:
        """Copy, sort and save one batch, then commit it and move the
        checkpoint past it. A stop in the middle keeps nothing of the batch
        (the files copied stay in the store, so the next try finds them)."""
        collection_id = self._collection_id(spec)
        names = [r.field for r in spec.rules]
        keying = self._keying(spec)
        out: list[FileRow] = []
        copied: list[tuple[FileRow, FileRef]] = []
        # A batch done again (its checkpoint never saved): what it brought in
        # already stays as it is.
        done = {
            p: r
            for p, r in rows.get([f.path for f, _ in batch]).items()
            if r.state in (ADDED, REPLACED)
        }
        for f, reading in batch:
            if f.path in done:
                out.append(done[f.path])
                continue
            if reading.problem is not None:
                out.append(
                    FileRow(f.path, f.size, f.mtime, UNFIT, reason=reading.problem)
                )
                continue
            try:
                ref = self._keep(info, root, f.path, collection_id, stop)
            except FileChangedWhileRead as e:
                out.append(FileRow(f.path, f.size, f.mtime, FAILED, reason=str(e)))
                continue
            except OSError as e:
                if not _still_there(root, device):
                    raise FolderGone(str(root)) from e
                out.append(
                    FileRow(f.path, f.size, f.mtime, FAILED, reason=_why_unreadable(e))
                )
                continue
            key = fi.values_key(reading.values, *keying)
            row = FileRow(
                f.path,
                f.size,
                f.mtime,
                state=ADDED,
                sha256=ref.sha256,
                vkey=None if key is None else json.dumps(key),
                values=reading.values,
            )
            copied.append((row, ref))
            out.append(row)
        self._sort_and_save(spec, file_dtype, names, copied, rows)
        self._commit_rows(rows, out, {id(r) for r, _ in copied}, "")
        info.checkpoint = batch[-1][0].path
        for row in out:
            info.counts[row.state] = info.counts.get(row.state, 0) + 1
            if row.state != UNFIT:
                info.done_files += 1
                info.done_bytes += row.size
        self.runs.save(info)
        if info.done_bytes > max(info.total_bytes, info.confirmed_bytes or 0) + (
            fi.CONFIRM_ABOVE
        ):
            # The folder grew past what was counted and confirmed: counted
            # again before more goes, and a large rest asked about again.
            info.counted = False
            self.runs.save(info)
            raise _Grew()

    def _keep(
        self,
        info: RunInfo,
        root: Path,
        path: str,
        collection_id: str | None,
        stop: Callable[[], bool] | None,
    ) -> FileRef:
        """The file at `path` (from the run's folder) as a file of the
        records: copied into the store (hashed as it is copied), or, for a
        run that keeps files where they are, fingerprinted where it is and
        tracked. A run's own pace (`read_limit`) holds how fast it reads."""
        name = path.rsplit("/", 1)[-1]
        if info.tracked_volume is None:
            if info.spec.get("keep") == fi.TRACK:  # never copied instead
                raise ValidationError("Confirm the run's size first.")
            return self._ctx.file_svc.store(
                root / path, collection_id, filename=name, stop=stop
            )
        self._may_add(collection_id)
        on_drive = "/".join(p for p in (info.tracked_folder, path) if p)
        return self._ctx.tracking_svc.track(
            info.tracked_volume, on_drive, name, stop=stop, pace=self._pace(info)
        )

    def _may_add(self, collection_id: str | None) -> None:
        if collection_id is not None:
            self._ctx.project.permissions.require(permissions.ADD_FILES, collection_id)

    def _pace(self, info: RunInfo) -> Callable[[int], None] | None:
        if not info.read_limit:
            return None
        pacer = self._pacers.get(info.id)
        if pacer is None:
            from civex.services.upload_pacer import UploadPacer

            pacer = self._pacers[info.id] = UploadPacer(
                str(info.read_limit / 1024 / 1024)
            )
        return pacer.take

    def _commit_rows(
        self,
        rows: Any,
        out: list[FileRow],
        changed: set[int],
        undo: str,
        reasons: dict[str, str | None] | None = None,
    ) -> None:
        """Save the rows, then commit the database, then mark them saved: the
        rows of records made or changed are written as pending first (going
        back to `undo`, with the reason they had (`reasons`, by path), if the
        commit never happens, see `_settle`)."""
        pending = [r for r in out if id(r) in changed and r.state in (ADDED, REPLACED)]
        for r in pending:
            r.undo = undo_to(undo, (reasons or {}).get(r.path))
        rows.write(out)
        try:
            self._ctx.commit()
        except Exception:
            self._ctx.rollback()
            raise
        rows.settle([r.path for r in pending])
        for r in pending:
            r.undo = None

    def _wctx(self) -> WorkflowContext:
        from civex.workflows.workflow_context import WorkflowContext

        # Work for no one record: the records go at the top of the collection.
        return WorkflowContext(record=None, dataset=None, _app_ctx=self._ctx)

    def _sort_and_save(
        self,
        spec: fi.FileImportSpec,
        file_dtype: str,
        names: list[str],
        copied: list[tuple[FileRow, FileRef]],
        rows: Any,
    ) -> None:
        """Which case each copied file is (against the collection and the
        files of the run before it), and what becomes of it."""
        if not copied:
            return
        wctx = self._wctx()
        shas = [ref.sha256 for _, ref in copied]
        content = self._content_holders(spec, names, shas)
        for sha, vkeys in rows.vkeys_holding(shas).items():
            content.setdefault(sha, []).extend(
                None if v is None else tuple(json.loads(v)) for v in vkeys
            )
        by_values = self._value_holders(
            wctx, spec, names, [row.values or {} for row, _ in copied]
        )
        for vkey, run_shas in rows.shas_holding(
            [row.vkey for row, _ in copied if row.vkey]
        ).items():
            for sha in run_shas:
                by_values.setdefault(tuple(json.loads(vkey)), []).append((None, sha))
        for row, ref in copied:
            key = None if row.vkey is None else tuple(json.loads(row.vkey))
            holders = by_values.get(key, []) if key is not None else []
            row.case = fi.classify(
                key, content.get(ref.sha256, []), [s for _, s in holders], ref.sha256
            )
            what = fi.action(spec, row.case)
            file_value: Any = ref.to_dict()
            if file_dtype == "file_list":
                file_value = [file_value]
            try:
                if what == fi.ADD:
                    data = {**(row.values or {}), spec.file_field: file_value}
                    made = wctx.create_record(spec.collection, spec.kind, data)
                    row.state, row.record_id = ADDED, str(made.id)
                elif what == fi.REPLACE:
                    targets = {rid for rid, _ in holders if rid is not None}
                    if any(rid is None for rid, _ in holders) or len(targets) != 1:
                        # Never one file of this import over another's.
                        row.state = LEFT
                        row.reason = (
                            "another file of this import has these values"
                            if any(rid is None for rid, _ in holders)
                            else "several records have these values"
                        )
                    else:
                        (target,) = targets
                        wctx.patch_record(target, {spec.file_field: file_value})
                        row.state, row.record_id = REPLACED, target
                elif what == fi.SKIP:
                    row.state = SKIPPED
                else:
                    row.state = LEFT
            except CivexError as e:
                row.state, row.reason = FAILED, str(e)
                continue
            if row.state in (ADDED, REPLACED):
                # Later files of the batch see it as later batches would: a
                # file of this import (no record to replace).
                content.setdefault(ref.sha256, []).append(key)
                if key is not None:
                    by_values.setdefault(key, []).append((None, ref.sha256))

    def _content_holders(
        self, spec: fi.FileImportSpec, names: list[str], shas: list[str]
    ) -> dict[str, list[tuple | None]]:
        """For each content, the value keys of the records of the import's
        kind in its collection that hold it."""
        using = self._ctx.file_info_svc.records_using(shas)
        ids = sorted({rid for rids in using.values() for rid in rids})
        if not ids:
            return {}
        records = {
            str(r.id): r
            for r in self._ctx.record_svc.get_many(ids, as_stored=True)
            if r.schema_name == spec.kind
        }
        collection = self._collection_id(spec)
        keying = self._keying(spec)
        out: dict[str, list[tuple | None]] = {}
        for sha, rids in using.items():
            for rid in rids:
                r = records.get(rid)
                if r is None or str(r.dataset_id) != collection:
                    continue
                out.setdefault(sha, []).append(fi.values_key(r.data, *keying))
        return out

    def _value_holders(
        self,
        wctx: WorkflowContext,
        spec: fi.FileImportSpec,
        names: list[str],
        values: list[dict[str, Any]],
    ) -> dict[tuple, list[tuple[str | None, str]]]:
        """For each value key, the (record id, content) of the records of the
        kind in the collection with those values, asked a batch at a time the
        way Save as records matches rows."""
        if not names:
            return {}
        from civex.workflows.builtins._table_rows import found_by_key

        dtypes, tz = self._keying(spec)
        # Dates and datetimes are asked for as stored (a datetime as its UTC
        # instant), so one read without an offset finds its record.
        asks = [
            [
                fi.same(v[n], dtypes[n], tz)
                if dtypes[n] in ("date", "datetime")
                else v[n]
                for n in names
            ]
            for v in values
            if all(v.get(n) is not None for n in names)
        ]
        if not asks:
            return {}
        found = found_by_key(
            wctx, spec.collection, spec.kind, "", {n: dtypes[n] for n in names}, asks
        )
        out: dict[tuple, list[tuple[str | None, str]]] = {}
        for records in found.values():
            for record in records:
                data = record.get("data") or {}
                key = fi.values_key(data, dtypes, tz)
                if key is None:
                    continue
                # A record with these values and no file is one too: its
                # file is "another" (none), to be filled or left.
                for sha in _shas_in(data.get(spec.file_field)) or [""]:
                    out.setdefault(key, []).append((str(record["id"]), sha))
        return out

    # -- deciding later -------------------------------------------------------

    def decide(
        self,
        run_id: str,
        case: str,
        choice: str,
        should_stop: Callable[[], bool] | None = None,
    ) -> dict[str, int]:
        """Do `choice` for every file the run left out for the person in
        `case` (add them, replace the file of the record with their values,
        or leave them out for good). A file whose copy isn't in the store any
        more is copied again from the folder, when it is there."""
        try:
            with pid_lock(self.runs.lock_path(run_id)):
                return self._decide(run_id, case, choice, should_stop)
        except LockBusy:
            raise ValidationError(_BUSY) from None

    def _decide(
        self,
        run_id: str,
        case: str,
        choice: str,
        should_stop: Callable[[], bool] | None,
    ) -> dict[str, int]:
        info = self.run_info(run_id)
        if case not in fi.CHOICES or choice not in fi.CHOICES[case]:
            raise ValidationError(f"'{choice}' is not a choice for {case}.")
        spec = replace(
            fi.FileImportSpec.from_dict(info.spec),
            duplicates={
                **fi.FileImportSpec.from_dict(info.spec).duplicates,
                case: choice,
            },
        )
        self._may_run(spec)
        file_dtype = self._prepare(spec)
        names = [r.field for r in spec.rules]
        counts: dict[str, int] = {}
        try:
            root = self._run_root(info)
        except FolderGone:
            root = Path(info.folder)
        stop = should_stop or (lambda: False)
        with self.runs.rows(run_id) as rows:
            self._settle(rows, spec)
            after = ""
            while not stop():
                page = rows.page([LEFT], case, after, limit=BATCH_FILES)
                if not page:
                    break
                after = page[-1].path
                if choice in (fi.LEAVE, fi.SKIP):
                    for row in page:
                        row.state, row.reason = SKIPPED, "left out by the person"
                    rows.write(page)
                    counts[SKIPPED] = counts.get(SKIPPED, 0) + len(page)
                    continue
                copied: list[tuple[FileRow, FileRef]] = []
                reasons = {row.path: row.reason for row in page}
                try:
                    for row in page:
                        ref = self._stored_ref(info, row, root, spec, stop)
                        if ref is None:
                            row.reason = (
                                "not in Civex any more and the folder isn't here"
                            )
                            continue
                        copied.append((row, ref))
                except CopyStopped:
                    self._ctx.rollback()
                    break
                try:
                    self._decided(spec, file_dtype, names, copied, rows, case, choice)
                except Exception:
                    self._ctx.rollback()
                    raise
                self._commit_rows(rows, page, {id(r) for r, _ in copied}, LEFT, reasons)
                for row in page:
                    counts[row.state] = counts.get(row.state, 0) + 1
            # The run's counts are what its rows say now.
            info.counts = _counts(rows)
        self.runs.save(info)
        return counts

    def _decided(
        self,
        spec: fi.FileImportSpec,
        file_dtype: str,
        names: list[str],
        copied: list[tuple[FileRow, FileRef]],
        rows: Any,
        case: str,
        choice: str,
    ) -> None:
        # The case was decided when the run looked; what is done now is the
        # person's choice for it, whatever the collection holds meanwhile.
        _ = case
        wctx = self._wctx()
        by_values = self._value_holders(
            wctx, spec, names, [row.values or {} for row, _ in copied]
        )
        for row, ref in copied:
            key = None if row.vkey is None else tuple(json.loads(row.vkey))
            file_value: Any = ref.to_dict()
            if file_dtype == "file_list":
                file_value = [file_value]
            try:
                if choice == fi.ADD:
                    made = wctx.create_record(
                        spec.collection,
                        spec.kind,
                        {**(row.values or {}), spec.file_field: file_value},
                    )
                    row.state, row.record_id, row.reason = ADDED, str(made.id), None
                else:  # replace
                    targets = {
                        rid
                        for rid, _ in (by_values.get(key, []) if key else [])
                        if rid is not None
                    }
                    if len(targets) != 1:
                        row.reason = "no single record has these values now"
                        continue
                    (target,) = targets
                    wctx.patch_record(target, {spec.file_field: file_value})
                    row.state, row.record_id, row.reason = REPLACED, target, None
            except CivexError as e:
                row.state, row.reason = FAILED, str(e)

    def _stored_ref(
        self,
        info: RunInfo,
        row: FileRow,
        root: Path,
        spec: fi.FileImportSpec,
        stop: Callable[[], bool] | None = None,
    ) -> FileRef | None:
        name = row.path.rsplit("/", 1)[-1]
        if row.sha256 and self._ctx.file_svc.exists(row.sha256):
            return FileRef(row.sha256, name, row.size)
        if not (root / row.path).is_file():
            return None
        try:
            ref = self._keep(info, root, row.path, self._collection_id(spec), stop)
        except FileChangedWhileRead:
            return None
        return ref if ref.sha256 == row.sha256 else None

    def left_out(
        self, run_id: str, case: str | None = None, after: str = "", limit: int = 100
    ) -> list[FileRow]:
        """The files a run left out for the person (or couldn't fit or read)."""
        self.run_info(run_id)
        with self.runs.rows(run_id) as rows:
            states = [LEFT] if case else [LEFT, UNFIT, FAILED]
            return rows.page(states, case, after, limit)


def _shas_in(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [str(v["sha256"]) for v in items if isinstance(v, dict) and v.get("sha256")]


def _reason(problem: str) -> str:
    """A path's problem as the group it is counted in (the value left out)."""
    return re.sub(r"'[^']*'", "'…'", problem)


_BUSY = "That import is being run already (here, in another window or from the command line)."


class FolderGone(Exception):
    """The folder being brought in went away (a drive unplugged)."""


def _still_there(root: Path, device: int) -> bool:
    """Whether the folder is still there, on the drive it was on."""
    try:
        if root.stat().st_dev != device:
            return False
        with os.scandir(root) as it:
            next(it, None)
    except OSError:
        return False
    return True


def _why_unreadable(e: OSError) -> str:
    return f"Couldn't read it: {e.strerror or e}"


def _counts(rows: Any) -> dict[str, int]:
    """A run's counts, as its rows say."""
    return {state: sum(by_case.values()) for state, by_case in rows.counts().items()}


class _Grew(Exception):
    """More was brought in than was counted and confirmed (`_batch`)."""


class _NeedsConfirm(Exception):
    def __init__(self, size: int) -> None:
        self.size = size


def _confirmed(size: int, confirm_bytes: int | None) -> bool:
    """The one guard against a large copy started by accident."""
    return size <= fi.CONFIRM_ABOVE or (
        confirm_bytes is not None and confirm_bytes >= size
    )


def _read_rate(path: Path) -> float | None:
    """Bytes a second the drive gives, from reading part of one file (at
    most `_RATE_SECONDS`): an estimate only."""
    try:
        started = time.monotonic()
        read = 0
        with path.open("rb") as f:
            while read < _RATE_BYTES and time.monotonic() - started < _RATE_SECONDS:
                chunk = f.read(4 * 1024 * 1024)
                if not chunk:
                    break
                read += len(chunk)
        took = time.monotonic() - started
    except OSError:
        return None
    if read < 8 * 1024 * 1024 or took <= 0:
        return None  # too little to say
    return read / took


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    return f"{n} bytes"
