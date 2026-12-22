"""Building zip archives of stored files without holding any of them in memory."""

from __future__ import annotations

import os
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Iterable

from civex.domain import tables
from civex.domain.dtos import FileRef
from civex.domain.exceptions import ValidationError
from civex.domain.file_access import FilePlan, FileSelection
from civex.domain.deposit import FIXED_DATE
from civex.services.file_access_service import MISSING_NOTE, FileAccessService
from civex.services.file_service import FileService
from civex.services.progress import Progress


def write_zip(
    dest: Path | BinaryIO,
    file_svc: FileService,
    entries: Iterable[tuple[str, FileRef]],
    data_member: tuple[str, Path] | None = None,
    extra_members: Iterable[tuple[str, Path]] = (),
    on_file: Callable[[int], None] | None = None,
    compression: int = zipfile.ZIP_DEFLATED,
    fixed_date: bool = False,
) -> None:
    """Write `entries` (archive name, blob) to `dest`, preceded by an optional
    local file (e.g. the CSV an export was written to) and any `extra_members`
    (archive name, local file; e.g. a MISSING.txt). Each blob is copied
    from its on-disk object by `zipfile`, which streams in fixed-size chunks
    -- unlike `zf.writestr(name, file_svc.retrieve(...))`, peak memory is
    independent of file size. `on_file` is told each blob's size as it goes
    in. Raises FileNotFoundError for a blob that is not stored locally; the
    caller owns cleanup of `dest`. `dest` may be a file object that cannot
    seek (each member then carries a data descriptor, so the zip is written
    front to back in one pass); `compression` is zipfile's (a deposit stores
    already compressed files as they are, `ZIP_STORED`). `fixed_date`:
    every member dated 1980-01-01, not by its file, so the same content makes
    the same zip (a release's)."""

    def put(path: str | Path, name: str) -> None:
        if not fixed_date:
            zf.write(path, arcname=name)
            return
        info = zipfile.ZipInfo(name, date_time=FIXED_DATE)
        info.compress_type = compression
        size = os.path.getsize(path)
        with (
            open(path, "rb") as src,
            zf.open(info, "w", force_zip64=size >= 2**31 - 1) as member,
        ):
            shutil.copyfileobj(src, member, 1024 * 1024)

    with zipfile.ZipFile(dest, "w", compression) as zf:
        if data_member is not None:
            name, path = data_member
            put(path, name)
        for name, path in extra_members:
            put(path, name)
        for name, ref in entries:
            on_disk = file_svc.local_path(ref.sha256)
            if on_disk is not None:
                put(on_disk, name)
            else:
                # Not on a disk here (a bucket): copied through in chunks.
                # The size is told up front so a file past 2 GiB is written
                # as zip64 (a stream of unknown size would stop at 2 GiB).
                info = zipfile.ZipInfo(
                    name, **({"date_time": FIXED_DATE} if fixed_date else {})
                )
                info.compress_type = compression
                info.file_size = ref.size
                with zf.open(info, "w", force_zip64=ref.size >= 2**31 - 1) as member:
                    for chunk in file_svc.stream(ref.sha256):
                        member.write(chunk)
            if on_file:
                on_file(ref.size)


@dataclass
class Download:
    """What a person is handed: a file made in the scratch folder, and the name
    and type to give it."""

    path: Path
    filename: str
    media_type: str


def build_download(
    access: FileAccessService,
    file_svc: FileService,
    selection: FileSelection,
    plan: FilePlan,
    scratch: Path,
    name: str | None = None,
    dest: Path | None = None,
    beside: list[tuple[str, Path]] | None = None,
    progress: Progress | None = None,
    prefix: str = "",
    missing_note: bool = True,
    fixed_date: bool = False,
) -> Download:
    """The selection as one thing to hand over, with the same paths and the same
    tables as a folder export: a zip of the files, their tables and (if some
    couldn't be reached) a MISSING.txt, or -- when the selection is one table and
    nothing else -- just that table. Built in `scratch`, or at `dest` when given.
    `beside` are more files to put at the top of the zip (a release's
    bag). `prefix` is put before each file's path (a bag's `data/files/`).
    `missing_note=False`: the caller puts MISSING.txt in `beside` itself.
    `progress` is told how many files have gone into
    the zip, of how many. Raises FileNotFoundError for a blob that is not
    stored locally."""
    made = access.write_tables(selection, plan, scratch)
    entries = access.zip_entries(plan)
    note = access.missing_note(plan) if missing_note else None
    if not entries and not note and not made and not beside:
        raise ValidationError("There is nothing to export.")
    if not entries and not note and not beside and len(made) == 1:
        path = made[0][1]
        planned = plan.tables[0]
        fmt = planned.format
        filename = planned.name
        if name:
            filename = name + tables.extension(fmt)
        if dest is not None:
            path.replace(dest)
            path = dest
        return Download(path, filename, tables.media_type(fmt))
    extra = list(made) + list(beside or [])
    if note:
        note_path = scratch / MISSING_NOTE
        note_path.write_text(note, "utf-8")
        extra.append((MISSING_NOTE, note_path))
    target = dest or scratch / "export.zip"
    try:
        done = [0]

        def copied(size: int) -> None:
            done[0] += 1
            if progress:
                progress.advance(done[0])
                progress.add_bytes(size)

        if progress:
            progress.phase(
                "Copying files", len(entries), sum(ref.size for _, ref in entries)
            )
        named: Iterable[tuple[str, FileRef]] = (
            ((prefix + path, ref) for path, ref in entries) if prefix else entries
        )
        write_zip(
            target,
            file_svc,
            named,
            extra_members=extra,
            on_file=copied,
            fixed_date=fixed_date,
        )
    except FileNotFoundError:
        target.unlink(missing_ok=True)
        raise
    return Download(target, f"{name or 'files'}.zip", "application/zip")
