"""Copy content-addressed files from one object store to another.

`copy_objects(source, destination, shas)` is the one public way for a host to
move a set of files between two stores (a hub copying a release's files from
one repo's location to another's). It is also reached as
`civex.context.copy_objects`.

Which way the bytes travel depends on the two stores:

- drive to drive: a hard link where both are on one filesystem, else a copy
  (hashed on the way, so a bad source is never stored under the wrong name);
- bucket to bucket on the same endpoint, profile and region: the bucket copies
  it itself (`copy_object`; `upload_part_copy` in parts past 5 GiB), so the
  bytes never reach this machine;
- anything else (a bucket with other credentials, drive to bucket and back):
  streamed, never through a temporary file the size of the object. Into a
  bucket from a bucket it is a multipart upload fed from the ranged reader.

The destination's inventory is written exactly as a normal put writes it (its
own session, if it has one; the caller commits, or passes `commit`, called
after each file that was stored). A file the destination already holds is
left alone, so a run can be repeated.

Where a bucket is on either side, `workers` files travel at once (a bucket
answers each request in a fixed time, whatever its size, so one at a time is
slow): only the bucket's requests run on other threads; every question to an
inventory, every record, `commit` and `on_progress` stay on the caller's.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from civex.domain.exceptions import ValidationError
from civex.services.transfer_gate import TransferGate, open_gate

_SHA = re.compile(r"[0-9a-f]{64}")
_CHUNK = 1024 * 1024


@dataclass
class CopyResult:
    copied: int = 0
    skipped: int = 0  # the destination already held them
    absent: list[str] = field(default_factory=list)  # the source doesn't hold them
    bytes_copied: int = 0
    # How the copied ones travelled: "link", "copy", "server_side", "stream".
    methods: dict[str, int] = field(default_factory=dict)
    # Not copied because the copy was no longer wanted (`gate`): left for
    # another run, nothing of them stored.
    stopped: list[str] = field(default_factory=list)


def copy_objects(
    source: Any,
    destination: Any,
    shas: Iterable[str],
    *,
    on_progress: Callable[[int, int], None] | None = None,
    commit: Callable[[], None] | None = None,
    workers: int | None = None,
    gate: TransferGate | None = None,
) -> CopyResult:
    """Copy the files `shas` (sha256 hex) from `source` to `destination`, both
    stores from `civex.context.make_store`.

    Every sha is checked (`^[0-9a-f]{64}$`) before anything is copied;
    ValidationError otherwise. A file the destination holds is skipped; one the
    source doesn't hold is listed in `absent` (the caller decides what a
    missing file means). Duplicates count once.

    `on_progress(done, total)` is called after each file is dealt with
    (copied, skipped or absent); `total` is the number of distinct shas.
    `commit` is called after each file that was stored, for a destination with
    a session the caller wants committed as it goes (a lost lease then keeps
    the work done). A file that comes out as other bytes than its name says is
    never stored under that name: ValidationError. Idempotent.

    `workers` files at once where a bucket is on either side (default
    `S3_WORKERS`; 1 is one at a time); drive to drive is always one at a time
    (a link or a local copy gains nothing from more).

    `gate` (`civex.services.transfer_gate`) is asked before each file: one
    no longer wanted is not copied and is listed in `stopped`. (A copy has
    no smaller boundary a caller can see: a file under way finishes.)"""
    gate = gate or open_gate()
    wanted = list(dict.fromkeys(shas))
    for sha in wanted:
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            raise ValidationError("Not a file hash: expected 64 lowercase hex digits")
    total = len(wanted)
    result = CopyResult()
    have = destination.exists_many(wanted)
    if have and getattr(destination, "has_inventory", False):
        # A bucket's inventory can be stale: believe only what the bucket says
        # (without one, exists_many has already asked the bucket).
        have = destination.confirm_held(have)
    if have and commit:
        commit()  # looking found (and recorded) files the inventory didn't know
    todo = [sha for sha in wanted if sha not in have]
    result.skipped = total - len(todo)
    done = result.skipped
    if on_progress and done:
        on_progress(done, total)

    def go(sha: str) -> bool:
        why = gate.why_not(sha)
        gate.done(sha)  # asked once: a copy has no smaller boundary
        if why is None:
            return True
        result.stopped.append(sha)
        return False

    if (workers is None or workers > 1) and _bucket_on_a_side(source, destination):
        moves: Iterator[tuple[str, tuple[str, int] | None]] = _copy_parallel(
            source, destination, todo, workers, go
        )
    else:
        moves = ((sha, _copy_one(source, destination, sha)) for sha in todo if go(sha))
    for sha, moved in moves:
        if moved is None:
            result.absent.append(sha)
        else:
            how, size = moved
            if how == "present":
                result.skipped += 1
            else:
                result.copied += 1
                result.bytes_copied += size
                result.methods[how] = result.methods.get(how, 0) + 1
                if commit:
                    commit()
        done += 1
        if on_progress:
            on_progress(done, total)
    return result


def _bucket_on_a_side(source: Any, destination: Any) -> bool:
    from civex.repositories.local.file_store import VolumeAwareFileObjectStore
    from civex.repositories.s3.store import S3ObjectStore

    known = (VolumeAwareFileObjectStore, S3ObjectStore)
    return (
        isinstance(source, known)
        and isinstance(destination, known)
        and (
            isinstance(source, S3ObjectStore) or isinstance(destination, S3ObjectStore)
        )
    )


def _copy_parallel(
    source: Any,
    destination: Any,
    shas: list[str],
    workers: int | None,
    go: Callable[[str], bool],
) -> Iterator[tuple[str, tuple[str, int] | None]]:
    """`_copy_one` for each, several at once, yielded in order on the
    caller's thread: where each is (a drive path, a bucket size) is asked here,
    the bucket's requests run on the bucket pool with session-less twins of
    the stores, and what arrived is recorded (or, into a drive, taken in from
    memory) here. What the files on their way hold in memory stays within
    `S3_BUFFER_BYTES`: a file streamed into a bucket holds itself whole up to
    `MULTIPART_MIN` (else a part), one coming down to a drive is held whole,
    so only those up to `S3_BUFFER_FILE_MAX` come down this way; a bigger one
    is copied on this thread, alone, as `_copy_one` does."""
    from civex.domain.exceptions import VolumeUnavailableError
    import io

    from civex.repositories.s3 import store as s3
    from civex.repositories.s3.store import (
        S3ObjectStore,
        _is_missing,
        _Reader,
        in_parallel,
    )

    src_s3 = isinstance(source, S3ObjectStore)
    dst_s3 = isinstance(destination, S3ObjectStore)
    sizes = source.sizes_of(shas) if src_s3 else {}
    bare_src = source.detached() if src_s3 else None
    bare_dst = destination.detached() if dst_s3 else None
    same = src_s3 and dst_s3 and _same_account(source, destination)

    def jobs() -> Iterator[tuple[str, Any, int]]:
        for sha in shas:  # read on this thread, as the pool frees up
            if not go(sha):
                continue
            if src_s3:
                size = sizes.get(sha)
                yield sha, size, size or 0
            else:
                try:
                    path = source.object_path(sha)
                    yield sha, path, path.stat().st_size
                except FileNotFoundError:
                    yield sha, None, 0

    def alone(job: tuple[str, Any, int]) -> bool:
        """Down to a drive and too big to hold: copied on this thread."""
        return not dst_s3 and job[2] > s3.S3_BUFFER_FILE_MAX

    def cost(job: tuple[str, Any, int]) -> int:
        if job[1] is None or same or alone(job):
            return 0
        return min(job[2], s3.MULTIPART_MIN) if dst_s3 else job[2]

    def work(job: tuple[str, Any, int]) -> tuple[str, int, Any] | None:
        sha, where, _ = job
        if where is None:
            return None
        if alone(job):
            return "alone", 0, None
        try:
            if not src_s3:  # a drive into a bucket
                assert bare_dst is not None
                return (
                    "stream",
                    bare_dst.put_path_expecting(where, sha, check=False),
                    True,
                )
            assert bare_src is not None
            size = int(where)
            if dst_s3:
                assert bare_dst is not None
                if same:
                    try:
                        bare_dst.copy_from(bare_src, sha, size)
                        return "server_side", size, False
                    except VolumeUnavailableError:
                        pass  # not allowed across these buckets: stream it
                reader = _Reader(
                    bare_src.client, bare_src._cfg.bucket, bare_src.key_of(sha), size
                )
                with reader:
                    bare_dst.put_reader(reader, sha, size, check=False)
                return "stream", size, True
            # A bucket into a drive: into memory (it is small), hashed on the
            # way; the drive takes it in on the caller's thread.
            spool = io.BytesIO()
            try:
                hasher = hashlib.sha256()
                reader = _Reader(
                    bare_src.client, bare_src._cfg.bucket, bare_src.key_of(sha), size
                )
                with reader:
                    while chunk := reader.read(_CHUNK):
                        hasher.update(chunk)
                        spool.write(chunk)
                _same_content(hasher.hexdigest(), sha)
                spool.seek(0)
                return "spool", size, spool
            except BaseException:
                spool.close()
                raise
        except FileNotFoundError:
            return None  # the source lost it meanwhile
        except Exception as e:
            if _is_missing(e):
                return None
            raise

    for (sha, _, _), done in in_parallel(
        work, jobs(), workers, s3.S3_BUFFER_BYTES, cost
    ):
        moved = done.result()
        if moved is None:
            yield sha, None
            continue
        how, size, extra = moved
        if how == "alone":
            yield sha, _copy_one(source, destination, sha)
            continue
        if how == "spool":
            with extra:
                taken = destination.import_chunks(
                    sha, iter(lambda: extra.read(_CHUNK), b""), size
                )
            yield sha, (("present", 0) if taken == "present" else (taken, size))
            continue
        destination.record_stored(sha, size, verified=bool(extra))
        yield sha, (how, size)


def _same_account(a: Any, b: Any) -> bool:
    """Two buckets one set of credentials reaches: the very same client, or
    (for stores that build their own) the same endpoint, profile and region
    (credentials are never in the settings, only these name them). A client
    handed in is only known to be the same account as itself."""
    if a._injected or b._injected:
        return a._client is b._client
    ca, cb = a._cfg, b._cfg

    def key(c: Any) -> tuple[Any, ...]:
        return (
            c.endpoint,
            c.profile,
            c.region,
            c.access_key_env,
            c.secret_key_env,
            c.session_token_env,
        )

    return key(ca) == key(cb)


def _read_or_none(source: Any, sha: str) -> Any:
    try:
        return source.open(sha)
    except FileNotFoundError:
        return None


def _copy_one(source: Any, destination: Any, sha: str) -> tuple[str, int] | None:
    """(how, size) once stored, ("present", 0) if it appeared meanwhile, None
    when the source hasn't got it (or lost it meanwhile)."""
    from civex.domain.exceptions import VolumeUnavailableError
    from civex.repositories.local.file_store import VolumeAwareFileObjectStore
    from civex.repositories.s3.store import S3ObjectStore, _is_missing

    src_drive = isinstance(source, VolumeAwareFileObjectStore)
    dst_drive = isinstance(destination, VolumeAwareFileObjectStore)
    src_s3 = isinstance(source, S3ObjectStore)
    dst_s3 = isinstance(destination, S3ObjectStore)

    def drive_path() -> Any:
        try:
            return source.object_path(sha)
        except FileNotFoundError:
            return None

    try:
        if src_drive:
            path = drive_path()
            if path is None:
                return None
            if dst_drive:
                # A tracked file is the person's own: copied, never linked.
                link = source.tracked_place_of(path) is None
                how, size = destination.import_object(sha, path, link=link)
                return None if how == "absent" else (how, size)
            if dst_s3:
                return "stream", destination.put_path_expecting(path, sha)
        elif src_s3:
            size = source.size_of(sha)
            if size is None:
                return None
            if dst_s3:
                if _same_account(source, destination):
                    try:
                        destination.copy_from(source, sha, size)
                        return "server_side", size
                    except VolumeUnavailableError:
                        pass  # not allowed across these buckets: stream it
                reader = _read_or_none(source, sha)
                if reader is None:
                    return None
                with reader:
                    if not destination.put_reader(reader, sha, size):
                        return "present", 0
                return "stream", size
            if dst_drive:
                reader = _read_or_none(source, sha)
                if reader is None:
                    return None
                with reader:
                    how = destination.import_chunks(
                        sha, iter(lambda: reader.read(_CHUNK), b""), size
                    )
                return ("present", 0) if how == "present" else (how, size)
    except FileNotFoundError:
        return None  # the source lost it meanwhile
    except Exception as e:
        if src_s3 and _is_missing(e):
            return None
        raise

    # Any other pair of stores that follow the protocol: hashed first, so
    # wrong bytes are never handed to the destination.
    reader = _read_or_none(source, sha)
    if reader is None:
        return None
    with reader:
        if not (hasattr(reader, "seekable") and reader.seekable()):
            raise ValidationError("A store's reader must be seekable to be copied")
        hasher = hashlib.sha256()
        size = 0
        while chunk := reader.read(_CHUNK):
            hasher.update(chunk)
            size += len(chunk)
        _same_content(hasher.hexdigest(), sha)
        reader.seek(0)
        again = hashlib.sha256()

        def chunks() -> Any:
            while chunk := reader.read(_CHUNK):
                again.update(chunk)
                yield chunk

        ref = destination.put_chunks(chunks(), sha)
    _same_content(again.hexdigest(), sha)  # it changed between the two reads
    _same_content(ref.sha256, sha)
    return "stream", size


def _same_content(found: str, wanted: str) -> None:
    if found != wanted:
        raise ValidationError(
            f"The source's bytes for {wanted} hash to {found}; it was not stored "
            "under that name"
        )
