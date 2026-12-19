"""An object store in an S3 bucket (or anything speaking its API: MinIO, R2).

One logical volume, `S3_VOLUME`, always online. Objects are keyed
`<prefix>/<sha[:2]>/<sha[2:]>`, the layout a drive uses, and the inventory is
the same `stored_objects` table (`repositories.local.inventory`), so where a
file is, how big it is and what a clean-up may remove are answered from the
database and never by listing the bucket, except in a reconcile.

Bytes needn't pass through civex: `upload_target` presigns a PUT (one, with the
sha256 checked by S3 itself, or a part each for a big file) and `download_url`
a GET; `complete_upload` records what went in. A file that went in by parts is
recorded unverified until `verify` reads it back, since S3 checks each part but
not the whole. What civex writes itself (`put*`) it hashed, so it is verified.

`boto3` is imported only when a client is needed (it is slow to import), and a
client can be given (tests give a fake).
"""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import hashlib
import logging
import math
import os
import re
import tempfile
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import AsyncIterable, Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as futures_wait
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, BinaryIO, cast

import anyio.to_thread

from civex.config import S3_VOLUME, S3Config
from civex.domain.exceptions import ConfigError
from civex.domain.dtos import (
    VOLUME_OFFLINE,
    VOLUME_ONLINE,
    DirectPart,
    DirectUpload,
    ResumedUpload,
    FileCopy,
    FileRef,
    StoredObjectInfo,
    UploadedPart,
    VolumeStatus,
)
from civex.domain.exceptions import (
    BucketBusyError,
    CopyStopped,
    NotFoundError,
    GCAlreadyRunningError,
    ValidationError,
    VolumeUnavailableError,
)
from civex.repositories.local import inventory
from civex.repositories.streaming import pump, release_connection
from civex.server.files import attachment

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

# A presigned PUT for a whole file up to this size (S3's limit for one PUT);
# bigger files go in parts.
SINGLE_PUT_MAX = 5 * 1024**3
# A file above MULTIPART_MIN goes in parts of PART_SIZE (more for a very big
# file), so the uploader can send several at once: one PUT is one connection,
# and one connection does not fill a fast line.
MULTIPART_MIN = 32 * 1024**2
PART_SIZE = 16 * 1024**2
MAX_PARTS = 10_000  # S3's limit on a multipart upload
# Parts of a server-side copy past SINGLE_PUT_MAX (bigger parts, fewer calls:
# nothing travels, so there is no reason to keep them small).
COPY_PART_SIZE = 512 * 1024**2
# How long a presigned URL works. Uploads get longer: a big file over a slow
# link takes a while, and an expired part means asking for a fresh target.
UPLOAD_SECONDS = 6 * 3600
DOWNLOAD_SECONDS = 3600
# How many bytes are read at once from the bucket.
_CHUNK = 1024 * 1024
_RECONCILE_BATCH = 500
# Files the inventory doesn't know are looked for in the bucket, a bounded
# number per request, like a drive's `_LOCATE_DISK_FALLBACK`.
_LOCATE_FALLBACK = 20
_KEY_RE = re.compile(r"^([0-9a-f]{2})/([0-9a-f]{62})$")
_UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}$")
# Direct uploads are staged here (under the prefix) until checked and copied
# to their own key; a staging object never completed is swept by the host.
STAGING_DIR = "incoming"
# Many objects at once (`store_many`, `exists_many`, `sizes_of`, a batch of
# uploads begun or finished, `copy_objects`): a bucket on hard disks answers
# each request in a fixed ~0.3 s whatever its size, so the time goes on
# requests one after another, and side by side they scale. This many at once
# per call; the client keeps as many connections open as all calls together
# may use.
S3_WORKERS = 16
S3_POOL_CONNECTIONS = 64
# Bytes held in memory at once by one call that sends or reads many files (a
# pack streamed into the bucket, a pack read ahead out of it): a file is taken
# only while what is in flight is under this. A file above S3_BUFFER_FILE_MAX
# goes through a temporary file instead of memory.
S3_BUFFER_BYTES = 64 * 1024**2
S3_BUFFER_FILE_MAX = 8 * 1024**2
# A request the bucket answers "slow down" (503 SlowDown), a 5xx, or that
# times out, is sent again after a pause that doubles, S3_TRIES times in all.
S3_TRIES = 5
S3_BACKOFF_SECONDS = 0.2
S3_BACKOFF_MAX_SECONDS = 5.0
# What a device is told to wait when the bucket stays busy past those tries.
S3_BUSY_RETRY_AFTER_SECONDS = 5
# Seconds to connect to the bucket, and to wait for its answer to a request.
S3_CONNECT_TIMEOUT_SECONDS = 10
S3_READ_TIMEOUT_SECONDS = 60
_RETRY_CODES = (
    "SlowDown",
    "ServiceUnavailable",
    "503",
    "RequestTimeout",
    "RequestTimeoutException",
    "InternalError",
    "500",
    "502",
    "504",
    "Throttling",
    "ThrottlingException",
)
# botocore's and urllib3's names for a request that timed out or lost its
# connection (matched by name: botocore is imported only when needed).
_RETRY_ERRORS = frozenset(
    {
        "ReadTimeoutError",
        "ConnectTimeoutError",
        "EndpointConnectionError",
        "ConnectionClosedError",
        "ResponseStreamingError",
        "IncompleteReadError",
        "TimeoutError",
        "ConnectionResetError",
    }
)
_sleep = time.sleep  # (tests make the pauses instant)


def _retryable(error: BaseException) -> bool:
    """A bucket error that trying again after a pause may cure."""
    seen: BaseException | None = error
    while seen is not None:
        if isinstance(seen, Exception) and _is_code(seen, *_RETRY_CODES):
            return True
        if type(seen).__name__ in _RETRY_ERRORS:
            return True
        seen = seen.__cause__
    return False


def _with_retries(method: Any, *args: Any, **kwargs: Any) -> Any:
    """`method(*args, **kwargs)`, sent again on SlowDown, a 5xx or a timeout,
    after a pause that doubles (with jitter), S3_TRIES times in all. Every call
    civex makes carries its body as bytes or a path, so sending it again sends
    the same thing."""
    import random

    attempt = 1
    while True:
        try:
            return method(*args, **kwargs)
        except Exception as e:
            if attempt >= S3_TRIES or not _retryable(e):
                raise
            pause = min(S3_BACKOFF_MAX_SECONDS, S3_BACKOFF_SECONDS * 2 ** (attempt - 1))
            log.debug("the bucket said %s; trying again in %.1f s", e, pause)
            _sleep(pause * (0.5 + random.random() / 2))
            attempt += 1


_POOL: ThreadPoolExecutor | None = None
_POOL_LOCK = threading.Lock()


def bucket_pool() -> ThreadPoolExecutor:
    """The one pool every bucket request civex sends side by side goes
    through. Only single requests run on it, never work that waits on it in
    turn, so it cannot deadlock; each call keeps its own window inside it."""
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = ThreadPoolExecutor(
                S3_POOL_CONNECTIONS, thread_name_prefix="civex-bucket"
            )
        return _POOL


def in_parallel(
    work: Callable[[Any], Any],
    items: Iterable[Any],
    workers: int | None = None,
    budget: int | None = None,
    cost: Callable[[Any], int] | None = None,
) -> Iterator[tuple[Any, Future[Any]]]:
    """Run `work(item)` for each item on the bucket pool, at most `workers` at
    once, yielding (item, its finished future) in the order the items came.
    Items are taken from `items` only as room frees up, so a lazy iterable is
    never read far ahead. With a `budget`, the items on their way or waiting
    to be taken cost at most that many bytes together (`cost(item)`; one item
    is always let through). Leaving early cancels what has not started and
    waits for what has."""
    width = max(1, workers or S3_WORKERS)
    pool = bucket_pool()
    flying: deque[tuple[Any, Future[Any]]] = deque()
    held = 0
    try:
        for item in items:
            price = cost(item) if cost is not None else 0
            while flying and (
                len(flying) >= width or (budget is not None and held + price > budget)
            ):
                head = flying.popleft()
                futures_wait([head[1]])
                if cost is not None:
                    held -= cost(head[0])
                yield head
            flying.append((item, pool.submit(work, item)))
            held += price
        while flying:
            head = flying.popleft()
            futures_wait([head[1]])
            yield head
    finally:
        for _, future in flying:
            future.cancel()
        futures_wait([f for _, f in flying])


def _is_code(error: Exception, *codes: str) -> bool:
    """A client error carrying one of these codes."""
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        cause = error.__cause__
        response = getattr(cause, "response", None)
    if not isinstance(response, dict):
        return False
    return str(response.get("Error", {}).get("Code", "")) in codes


def _error_code(error: Exception) -> str:
    """The code a client error carries (botocore's ClientError has it in
    `response`)."""
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        return str(response.get("Error", {}).get("Code", ""))
    return ""


def _is_missing(error: Exception) -> bool:
    """A client error that means the object isn't there."""
    return _error_code(error) in ("404", "NoSuchKey", "NotFound")


def _part_size(size: int) -> int:
    """The part size of a multipart upload of `size` bytes: whole MiB, and
    few enough parts for the bucket."""
    part_size = max(PART_SIZE, math.ceil(size / MAX_PARTS))
    return math.ceil(part_size / (1024**2)) * 1024**2


def _read_exactly(reader: BinaryIO, size: int) -> bytes:
    """`size` bytes from `reader`, fewer only at its end (a read may return
    less than asked)."""
    out = bytearray()
    while len(out) < size:
        chunk = reader.read(size - len(out))
        if not chunk:
            break
        out += chunk
    return bytes(out)


def _b64(sha256_hex: str) -> str:
    return base64.b64encode(bytes.fromhex(sha256_hex)).decode("ascii")


def _env_credentials(config: S3Config) -> dict[str, str]:
    """Keys read from the environment variables `config` names, as Session
    arguments; {} when it names none. A named variable that is unset or empty
    is a ConfigError (no silent fallback). Values are never put in a message."""
    names = {
        "aws_access_key_id": config.access_key_env,
        "aws_secret_access_key": config.secret_key_env,
        "aws_session_token": config.session_token_env,
    }
    if not any(names.values()):
        return {}
    if not (config.access_key_env and config.secret_key_env):
        raise ConfigError(
            "[store.s3] access_key_env and secret_key_env must be named together"
        )
    out: dict[str, str] = {}
    for arg, var in names.items():
        if not var:
            continue
        value = os.environ.get(var)
        if not value:
            raise ConfigError(
                f"[store.s3] names the environment variable {var} for "
                f"credentials, but it is not set (or is empty)"
            )
        out[arg] = value
    return out


_CLIENTS: OrderedDict[tuple[Any, ...], Any] = OrderedDict()
_CLIENTS_LOCK = threading.Lock()
_CLIENT_BUILDING: dict[tuple[Any, ...], threading.Lock] = {}
_CLIENTS_MAX = 64
# What else decides which credentials a client finds (boto3 reads these when
# the client is made): a change to any of them is another client.
_AMBIENT = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_PROFILE",
    "AWS_DEFAULT_PROFILE",
    "AWS_REGION",
    "AWS_DEFAULT_REGION",
    "AWS_CONFIG_FILE",
    "AWS_SHARED_CREDENTIALS_FILE",
    "AWS_ENDPOINT_URL",
)


def client_key(config: S3Config) -> tuple[Any, ...]:
    """What makes one client differ from another: only what `_build_client`
    reads (the endpoint, region, profile, which variables hold the keys and
    their values, and the ambient credentials). Not the bucket, the prefix or
    `direct`: a client talks to any bucket of its endpoint, so every project
    on one bucket (or one account) shares one client, its connections and its
    retry state."""
    return (
        config.endpoint,
        config.region,
        config.profile,
        tuple(sorted(_env_credentials(config).items())),
        tuple(os.environ.get(name) for name in _AMBIENT),
    )


def boto_client(config: S3Config) -> Any:
    """A boto3 S3 client for `config`: credentials from the environment
    variables it names (`access_key_env` ...), else the named profile or the
    default chain / machine's role; never from config.toml. One client is kept
    for each endpoint and set of credentials (`client_key`; a store is built
    for every request, and making a client costs about 0.3 s of CPU; boto3
    clients are safe to share between threads), so configs with different
    variables stay independent and a changed variable is a new client. The
    cache keeps the most recently used `_CLIENTS_MAX`; a client is made
    outside the lock every caller shares, so one being made (0.3 s) holds up
    only the callers that want that same client."""
    key = client_key(config)
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(key)
        if client is not None:
            _CLIENTS.move_to_end(key)
            return client
        building = _CLIENT_BUILDING.setdefault(key, threading.Lock())
    with building:
        with _CLIENTS_LOCK:
            client = _CLIENTS.get(key)
            if client is not None:
                _CLIENTS.move_to_end(key)
                return client
        client = _build_client(config)
        with _CLIENTS_LOCK:
            _CLIENTS[key] = client
            _CLIENT_BUILDING.pop(key, None)
            while len(_CLIENTS) > _CLIENTS_MAX:
                _CLIENTS.popitem(last=False)
        return client


def _build_client(config: S3Config) -> Any:
    """A new client (see `boto_client`)."""
    # Imported here, not at the top: boto3 is slow to import and only a
    # project that names a bucket needs it.
    import boto3
    from botocore.config import Config as BotoConfig

    keys = _env_credentials(config)
    if keys:
        # Explicit keys beat the profile; the process environment is only read.
        session = boto3.session.Session(region_name=config.region, **keys)
    else:
        session = boto3.session.Session(
            profile_name=config.profile, region_name=config.region
        )
    options: dict[str, Any] = {
        "signature_version": "s3v4",
        # Enough connections for every request civex sends side by side.
        "max_pool_connections": S3_POOL_CONNECTIONS,
        # civex sends again itself (`_with_retries`, with its own pauses): one
        # retry layer. "adaptive" adds what that one lacks, a rate limit this
        # client puts on itself once the bucket says "slow down", shared by
        # every project that uses the client.
        "retries": {"mode": "adaptive", "total_max_attempts": 2},
        "connect_timeout": S3_CONNECT_TIMEOUT_SECONDS,
        "read_timeout": S3_READ_TIMEOUT_SECONDS,
        "tcp_keepalive": True,
    }
    if config.endpoint:
        # MinIO and friends serve one host: the bucket is in the path.
        options["s3"] = {"addressing_style": "path"}
    return session.client(
        "s3", endpoint_url=config.endpoint, config=BotoConfig(**options)
    )


class _Reader:
    """An object's bytes read from the bucket as they are needed, and again
    from any point (`seek` reopens with a Range), so an upload that has to
    be repeated can start over without holding the file in memory."""

    def __init__(self, client: Any, bucket: str, key: str, size: int) -> None:
        self._client = client
        self._bucket = bucket
        self._key = key
        self._size = size
        self._pos = 0
        self._body: Any = None

    def _open(self) -> Any:
        if self._body is None:
            if self._pos >= self._size:
                return None
            answer = _with_retries(
                self._client.get_object,
                Bucket=self._bucket,
                Key=self._key,
                Range=f"bytes={self._pos}-",
            )
            self._body = answer["Body"]
        return self._body

    def read(self, size: int = -1, /) -> bytes:
        body = self._open()
        if body is None:
            return b""
        data = body.read() if size is None or size < 0 else body.read(size)
        self._pos += len(data)
        return data

    def seek(self, offset: int, whence: int = 0, /) -> int:
        base = {0: 0, 1: self._pos, 2: self._size}[whence]
        target = max(0, base + offset)
        if target != self._pos:
            self.close()
            self._pos = target
        return self._pos

    def tell(self) -> int:
        return self._pos

    def close(self) -> None:
        if self._body is not None:
            with contextlib.suppress(Exception):
                self._body.close()
            self._body = None

    def __enter__(self) -> _Reader:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False


class S3ObjectStore:
    supports_parts = False  # a bucket takes parts straight (`upload_target`)

    def __init__(
        self,
        config: S3Config,
        session: Session | None = None,
        client: Any = None,
    ) -> None:
        """With a `session`, copies are recorded in `stored_objects` and asked
        of it; without one every question goes to the bucket (standalone use).
        `client` is a boto3 S3 client, or something shaped like one (a fake
        in tests); None makes one from `config` when first needed."""
        self._cfg = config
        self._session = session
        self._client = client
        self._injected = client is not None
        self.name = S3_VOLUME
        self._gc = threading.Lock()

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = boto_client(self._cfg)
        return self._client

    # -- keys ---------------------------------------------------------------

    def key_of(self, sha256: str) -> str:
        shard = f"{sha256[:2]}/{sha256[2:]}"
        return f"{self._cfg.prefix}/{shard}" if self._cfg.prefix else shard

    def staging_key(self, upload_id: str) -> str:
        """Where a direct upload lands until it is checked (`complete_upload`):
        never a stored object's key, and outside the layout the inventory
        reads. Made here from the upload id alone, never from what an uploader
        sent."""
        if not _UPLOAD_ID_RE.match(upload_id):
            raise ValidationError("That is not an upload id")
        key = f"{STAGING_DIR}/{upload_id}"
        return f"{self._cfg.prefix}/{key}" if self._cfg.prefix else key

    def _sha_of(self, key: str) -> str | None:
        prefix = f"{self._cfg.prefix}/" if self._cfg.prefix else ""
        if not key.startswith(prefix):
            return None
        m = _KEY_RE.match(key[len(prefix) :])
        return m.group(1) + m.group(2) if m else None

    # -- storing ------------------------------------------------------------

    def put(
        self, data: bytes, original_filename: str, collection_id: str | None = None
    ) -> FileRef:
        sha256 = hashlib.sha256(data).hexdigest()
        if not self.exists(sha256):
            self._call(
                self.client.put_object,
                Bucket=self._cfg.bucket,
                Key=self.key_of(sha256),
                Body=data,
                ChecksumSHA256=_b64(sha256),
            )
            self._register(sha256, len(data), verified=True)
        return self._ref(sha256, original_filename, len(data))

    async def put_stream(
        self,
        chunks: AsyncIterable[bytes],
        original_filename: str,
        size_hint: int | None = None,
        collection_id: str | None = None,
    ) -> FileRef:
        """Hashed as it arrives into a scratch file (the key is the hash, so it
        can't be known before the end), then sent to the bucket. The disk and
        the bucket are used on worker threads, so a slow one stops no other
        request."""
        hasher = hashlib.sha256()
        with self._scratch() as (path, f):

            def write(data: bytes | bytearray) -> None:
                hasher.update(data)
                f.write(data)

            size = await pump(chunks, write)

            def send() -> FileRef:
                f.close()
                return self._upload(path, hasher.hexdigest(), size, original_filename)

            return await anyio.to_thread.run_sync(send)

    def put_chunks(
        self,
        chunks: Iterable[bytes],
        original_filename: str,
        size_hint: int | None = None,
        collection_id: str | None = None,
        volume: str | None = None,
    ) -> FileRef:
        hasher = hashlib.sha256()
        size = 0
        with self._scratch() as (path, f):
            for chunk in chunks:
                if chunk:
                    hasher.update(chunk)
                    f.write(chunk)
                    size += len(chunk)
            f.close()
            return self._upload(path, hasher.hexdigest(), size, original_filename)

    def put_path(
        self,
        path: Path,
        original_filename: str | None = None,
        collection_id: str | None = None,
        volume: str | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> FileRef:
        hasher = hashlib.sha256()
        with path.open("rb") as f:
            while chunk := f.read(_CHUNK):
                if stop is not None and stop():
                    raise CopyStopped(f"Stopped copying {path.name}.")
                hasher.update(chunk)
        return self._upload(
            path,
            hasher.hexdigest(),
            path.stat().st_size,
            original_filename or path.name,
        )

    @contextlib.contextmanager
    def _scratch(self) -> Iterator[tuple[Path, IO[bytes]]]:
        fd, name = tempfile.mkstemp(prefix="civex-s3-", suffix=".part")
        path = Path(name)
        f = os.fdopen(fd, "wb")
        try:
            yield path, f
        finally:
            if not f.closed:
                f.close()
            path.unlink(missing_ok=True)

    def _upload(self, path: Path, sha256: str, size: int, filename: str) -> FileRef:
        """Send a file civex has hashed itself to its key, unless the bucket
        holds it already. boto3 sends a big file in parts and retries them."""
        if not self.exists(sha256):
            self._call(
                self.client.upload_file,
                str(path),
                self._cfg.bucket,
                self.key_of(sha256),
            )
            self._register(sha256, size, verified=True)
        return self._ref(sha256, filename, size)

    @property
    def has_inventory(self) -> bool:
        return self._session is not None

    def put_path_expecting(self, path: Path, sha256: str, check: bool = True) -> int:
        """Send the file at `path` as `sha256`: ValidationError (nothing kept,
        nothing recorded) if its bytes are not `sha256`. The bytes sent are the
        bytes hashed (one open handle, read once; a single PUT also carries the
        checksum for S3 to check). Returns its size."""
        with path.open("rb") as f:
            size = os.fstat(f.fileno()).st_size
            self.put_reader(cast(BinaryIO, f), sha256, size, check=check)
            return size

    def confirm_held(self, shas: Iterable[str]) -> set[str]:
        """Which of these the bucket really holds, asked of the bucket itself
        (a HEAD each, a few at once) rather than the inventory, which can be
        stale. A recorded copy the bucket has lost is forgotten."""
        from concurrent.futures import ThreadPoolExecutor

        wanted = list(dict.fromkeys(shas))
        if not wanted:
            return set()
        with ThreadPoolExecutor(max_workers=min(8, len(wanted))) as pool:
            sizes = list(pool.map(self._head, wanted))
        held = {sha for sha, size in zip(wanted, sizes) if size is not None}
        for sha in wanted:
            if sha not in held:
                self._unregister(sha)
        return held

    # -- many at once --------------------------------------------------------

    def detached(self) -> S3ObjectStore:
        """This bucket and client with no session: what another thread may use
        (the inventory, a database session, stays with the caller's thread,
        which records what the twin stored with `record_stored`)."""
        twin = S3ObjectStore(self._cfg, client=self.client)
        twin._injected = self._injected
        return twin

    def record_stored(self, sha256: str, size: int, verified: bool = True) -> None:
        """Record a file a detached twin stored (on the caller's thread)."""
        self._register(sha256, size, verified=verified)

    def put_known(self, sha256: str, body: bytes | Path, size: int) -> None:
        """Send content civex has hashed itself as `sha256` to its key, held
        in memory (`bytes`, one PUT that the bucket checks against the hash)
        or in a file (sent in parts when big). Bucket only, any thread:
        nothing is asked first and nothing is recorded."""
        bucket, key = self._cfg.bucket, self.key_of(sha256)
        if isinstance(body, Path):
            self._call(self.client.upload_file, str(body), bucket, key)
        else:
            self._call(
                self.client.put_object,
                Bucket=bucket,
                Key=key,
                Body=bytes(body),
                ChecksumSHA256=_b64(sha256),
            )

    def store_many(
        self,
        files: Iterable[tuple[str, int, bytes | Path]],
        workers: int | None = None,
    ) -> list[str]:
        """Store files civex has hashed itself, (sha256, size, the bytes or a
        file holding them), several at once; those held already are skipped.
        `files` is read only as room frees up. Recorded on this thread as each
        arrives; the ones stored, in order. A failure (the bucket can't be
        reached) is raised once what was on its way has landed and been
        recorded."""
        twin = self.detached()

        def wanted() -> Iterator[tuple[str, int, bytes | Path]]:
            for sha, size, body in files:
                if self._session is None or not self.exists(sha):
                    yield sha, size, body

        stored: list[str] = []
        error: Exception | None = None
        self._idle()
        for (sha, size, _), done in in_parallel(
            lambda f: twin.put_known(f[0], f[2], f[1]), wanted(), workers
        ):
            try:
                done.result()
            except Exception as e:  # noqa: BLE001 - raised below
                error = error or e
                continue
            self._register(sha, size, verified=True)
            stored.append(sha)
        if error is not None:
            raise error
        return stored

    def read_many(
        self,
        files: Iterable[tuple[str, int]],
        workers: int | None = None,
        budget: int | None = None,
    ) -> Iterator[tuple[str, BinaryIO | None]]:
        """Read files (sha256, size) from the bucket ahead of the caller,
        several at once, handed over in order: each a reader of its bytes
        (memory up to S3_BUFFER_FILE_MAX, else a temporary file), or None when
        the bucket hasn't got it at that size. What is read ahead and not yet
        taken stays within `budget` bytes of memory. Bucket only: no
        inventory, so any thread may use it. The caller closes each reader."""
        import io

        limit = budget or S3_BUFFER_BYTES

        def fetch(item: tuple[str, int]) -> BinaryIO | None:
            sha, size = item
            spool: BinaryIO = (
                cast(BinaryIO, io.BytesIO())
                if size <= S3_BUFFER_FILE_MAX
                else cast(BinaryIO, tempfile.TemporaryFile())
            )
            reader = _Reader(self.client, self._cfg.bucket, self.key_of(sha), size)
            try:
                got = 0
                while chunk := reader.read(_CHUNK):
                    spool.write(chunk)
                    got += len(chunk)
                if got != size:
                    spool.close()
                    return None
            except Exception as e:
                spool.close()
                if _is_missing(e):
                    return None
                raise VolumeUnavailableError(
                    f"The bucket '{self._cfg.bucket}' can't be reached: {e}"
                ) from e
            finally:
                reader.close()
            spool.seek(0)
            return spool

        def cost(item: tuple[str, int]) -> int:
            return item[1] if item[1] <= S3_BUFFER_FILE_MAX else 0

        self._idle()
        for (sha, _), done in in_parallel(fetch, files, workers, limit, cost):
            yield sha, done.result()

    def lane(self, workers: int | None = None, budget: int | None = None) -> PutLane:
        """Files read one after another (a pack), each sent to the bucket while
        the next is read: see `PutLane`."""
        return PutLane(self, workers or S3_WORKERS, budget or S3_BUFFER_BYTES)

    def copy_from(self, source: S3ObjectStore, sha256: str, size: int) -> None:
        """Have the bucket copy `source`'s object here itself (`copy_object`,
        or `upload_part_copy` in parts past S3's 5 GiB limit for one call): no
        byte passes through this machine. For two buckets one set of
        credentials reaches (the caller checks). Nothing is read back, so the
        copy waits for `verify` like a file that came in parts. FileNotFoundError
        when the source has no such object."""
        bucket, key = self._cfg.bucket, self.key_of(sha256)
        origin = {"Bucket": source._cfg.bucket, "Key": source.key_of(sha256)}
        try:
            if size <= SINGLE_PUT_MAX:
                self._call(
                    self.client.copy_object, Bucket=bucket, Key=key, CopySource=origin
                )
            else:
                self._copy_in_parts(bucket, key, origin, size)
        except Exception as e:
            if _is_missing(e):
                raise FileNotFoundError(f"Object {sha256} is not in the bucket") from e
            raise
        found = self._head(sha256)
        if found != size:
            self._call(self.client.delete_object, Bucket=bucket, Key=key)
            raise ValidationError(
                f"The copy is {found} bytes, not the {size} expected; it was removed"
            )
        self._register(sha256, size, verified=False)

    def _copy_in_parts(
        self, bucket: str, key: str, origin: dict[str, str], size: int
    ) -> None:
        part_size = max(COPY_PART_SIZE, math.ceil(size / MAX_PARTS))
        part_size = math.ceil(part_size / (1024**2)) * 1024**2
        upload_id = self._call(
            self.client.create_multipart_upload, Bucket=bucket, Key=key
        )["UploadId"]
        done: list[dict[str, Any]] = []
        try:
            for n, start in enumerate(range(0, size, part_size), 1):
                end = min(start + part_size, size) - 1
                answer = self._call(
                    self.client.upload_part_copy,
                    Bucket=bucket,
                    Key=key,
                    UploadId=upload_id,
                    PartNumber=n,
                    CopySource=origin,
                    CopySourceRange=f"bytes={start}-{end}",
                )
                done.append({"ETag": answer["CopyPartResult"]["ETag"], "PartNumber": n})
            self._call(
                self.client.complete_multipart_upload,
                Bucket=bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={"Parts": done},
            )
        except BaseException:
            with contextlib.suppress(Exception):
                self.client.abort_multipart_upload(
                    Bucket=bucket, Key=key, UploadId=upload_id
                )
            raise

    def put_reader(
        self, reader: BinaryIO, sha256: str, size: int, check: bool = True
    ) -> bool:
        """Store the `size` bytes read from `reader` as `sha256`, hashed as
        they go, with no scratch file: one PUT for a small file, else a
        multipart upload fed one part at a time (a part of memory, not the
        file). The object is kept only if its bytes are `sha256` (ValidationError
        otherwise, and nothing is left in the bucket under that key). False,
        and nothing sent, when the bucket already holds it (not asked with
        `check` False: the caller knows it doesn't)."""
        if check and self.exists(sha256):
            return False
        bucket, key = self._cfg.bucket, self.key_of(sha256)
        hasher = hashlib.sha256()
        wrong = ValidationError(
            f"The source's bytes for {sha256} are not that content; it was not "
            "stored under that name"
        )
        if size <= MULTIPART_MIN:
            data = _read_exactly(reader, size)
            if len(data) != size or hashlib.sha256(data).hexdigest() != sha256:
                raise wrong
            self._call(
                self.client.put_object,
                Bucket=bucket,
                Key=key,
                Body=data,
                ChecksumSHA256=_b64(sha256),
            )
        else:
            part_size = max(PART_SIZE, math.ceil(size / MAX_PARTS))
            part_size = math.ceil(part_size / (1024**2)) * 1024**2
            upload_id = self._call(
                self.client.create_multipart_upload, Bucket=bucket, Key=key
            )["UploadId"]
            parts: list[dict[str, Any]] = []
            try:
                total = 0
                while total < size:
                    data = _read_exactly(reader, min(part_size, size - total))
                    if not data:
                        break
                    hasher.update(data)
                    total += len(data)
                    answer = self._call(
                        self.client.upload_part,
                        Bucket=bucket,
                        Key=key,
                        UploadId=upload_id,
                        PartNumber=len(parts) + 1,
                        Body=data,
                    )
                    parts.append({"ETag": answer["ETag"], "PartNumber": len(parts) + 1})
                if total != size or hasher.hexdigest() != sha256:
                    raise wrong
                self._call(
                    self.client.complete_multipart_upload,
                    Bucket=bucket,
                    Key=key,
                    UploadId=upload_id,
                    MultipartUpload={"Parts": parts},
                )
            except BaseException:
                with contextlib.suppress(Exception):
                    self.client.abort_multipart_upload(
                        Bucket=bucket, Key=key, UploadId=upload_id
                    )
                raise
        self._register(sha256, size, verified=True)
        return True

    def _ref(self, sha256: str, filename: str, size: int) -> FileRef:
        return FileRef(sha256=sha256, filename=filename, size=size, volume=self.name)

    def _idle(self) -> None:
        """Before a call to the bucket in a request that moves bytes
        (`AppContext.outside_transaction`): end the transaction the caller has
        open, so no database connection waits idle on the bucket."""
        release_connection(self._session)

    def _call(self, method: Any, *args: Any, **kwargs: Any) -> Any:
        """One call to the bucket, with a failure to reach it said in civex's
        terms (the volume isn't available; trying again may work)."""
        self._idle()
        try:
            return _with_retries(method, *args, **kwargs)
        except Exception as e:
            if _is_missing(e):
                raise
            if _retryable(e):
                # Slow down, a 5xx, a timeout, after civex asked again: the
                # bucket is there and busy, not full or gone. The caller waits
                # and asks again (503 + Retry-After), it does not give up.
                raise BucketBusyError(
                    f"The bucket '{self._cfg.bucket}' is busy: wait a moment and "
                    f"try again ({_error_code(e) or type(e).__name__})",
                    retry_after=S3_BUSY_RETRY_AFTER_SECONDS,
                ) from e
            raise VolumeUnavailableError(
                f"The bucket '{self._cfg.bucket}' can't be reached: {e}"
            ) from e

    # -- reading ------------------------------------------------------------

    def get(self, sha256: str) -> bytes:
        try:
            answer = self._call(
                self.client.get_object, Bucket=self._cfg.bucket, Key=self.key_of(sha256)
            )
        except Exception as e:
            if _is_missing(e):
                raise FileNotFoundError(f"Object {sha256} is not in the bucket") from e
            raise
        with answer["Body"] as body:
            return body.read()

    def open(self, sha256: str) -> BinaryIO:
        size = self.size_of(sha256)
        if size is None:
            raise FileNotFoundError(f"Object {sha256} is not in the bucket")
        reader = _Reader(self.client, self._cfg.bucket, self.key_of(sha256), size)
        return cast(BinaryIO, reader)

    def exists(self, sha256: str) -> bool:
        """From the inventory when there is one (a row is written only once
        the bucket confirmed the object), else asked of the bucket."""
        if self._session is not None:
            return sha256 in self.copies([sha256])
        return self._head(sha256) is not None

    def exists_many(self, shas: Iterable[str]) -> set[str]:
        """Which of these are held: from the inventory in one lookup when there
        is one, else asked of the bucket, several at once."""
        wanted = list(dict.fromkeys(shas))
        if self._session is not None:
            return set(self.copies(wanted))
        return set(self._heads(wanted))

    def sizes_of(self, shas: Iterable[str]) -> dict[str, int]:
        """The size of each of these that is held: the inventory asked once,
        and what it doesn't know asked of the bucket, several at once."""
        wanted = list(dict.fromkeys(shas))
        out: dict[str, int] = {}
        if self._session is not None:
            rows = inventory.copies(self._session, wanted, [self.name])
            out = {sha: r[0][1] for sha, r in rows.items() if r}
        out.update(self._heads([sha for sha in wanted if sha not in out]))
        return out

    def _heads(self, shas: list[str]) -> dict[str, int]:
        """Each object's size, asked of the bucket several at once; those it
        hasn't got are left out."""
        out: dict[str, int] = {}
        self._idle()
        for sha, done in in_parallel(self._head, shas):
            size = done.result()
            if size is not None:
                out[sha] = size
        return out

    def size_of(self, sha256: str) -> int | None:
        rows = self.copies([sha256]).get(sha256)
        if rows:
            return rows[0][1]
        return self._head(sha256)

    def _head(self, sha256: str) -> int | None:
        """The object's size, or None when the bucket hasn't got it."""
        try:
            answer = self._call(
                self.client.head_object,
                Bucket=self._cfg.bucket,
                Key=self.key_of(sha256),
            )
        except Exception as e:
            if _is_missing(e):
                return None
            raise
        return int(answer["ContentLength"])

    def delete(self, sha256: str, volume: str | None = None) -> bool:
        if volume not in (None, self.name):
            return False
        had = self.exists(sha256)
        self._call(
            self.client.delete_object, Bucket=self._cfg.bucket, Key=self.key_of(sha256)
        )
        self._unregister(sha256)
        return had

    # -- where is it? One volume, always there. -----------------------------

    def copies(self, shas: Iterable[str]) -> dict[str, list[tuple[str, int]]]:
        if self._session is None:
            found = self._heads(list(dict.fromkeys(shas)))
            return {sha: [(self.name, size)] for sha, size in found.items()}
        return inventory.copies(self._session, shas, [self.name])

    def copies_of(self, sha256: str) -> list[FileCopy]:
        size = self._head(sha256)
        if size is None and sha256 not in self.copies([sha256]):
            return []
        return [
            FileCopy(
                self.name,
                f"s3://{self._cfg.bucket}/{self.key_of(sha256)}",
                size is not None,
                VOLUME_ONLINE,
                network=True,
            )
        ]

    def copies_used(
        self, record_ids: Iterable[uuid.UUID]
    ) -> dict[tuple[uuid.UUID, str], str]:
        if self._session is None:
            return {}
        return inventory.copies_used(self._session, record_ids, [self.name])

    def locate_volumes(self, shas: Iterable[str]) -> dict[str, str | None]:
        """From the inventory; a bounded number of files it doesn't know are
        asked of the bucket and recorded when found (unverified: nothing here
        hashed them)."""
        wanted = list(dict.fromkeys(shas))
        found = {sha: self.name for sha in self.copies(wanted)}
        unknown = [s for s in wanted if s not in found]
        if self._session is not None:
            unknown = unknown[:_LOCATE_FALLBACK]
        for sha in unknown:
            size = self._head(sha)
            if size is not None:
                found[sha] = self.name
                self._register(sha, size, verified=False)
        return {sha: found.get(sha) for sha in wanted}

    def readable_first(self, volumes: Iterable[str]) -> list[str]:
        return list(dict.fromkeys(volumes))

    def homes(self) -> dict[str, str]:
        return {}

    def volume_names(self) -> list[str]:
        return [self.name]

    def resolve_volume(self, ref: str) -> str:
        """The bucket is the one volume, named only by its key."""
        if ref.strip().casefold() == self.name.casefold():
            return self.name
        raise NotFoundError(f"Volume '{ref}' not found")

    def volume_label(self, name: str) -> str:
        return name

    def volume_status(self, name: str) -> VolumeStatus:
        if name == self.name:
            return VolumeStatus(VOLUME_ONLINE)
        return VolumeStatus(
            VOLUME_OFFLINE,
            f"there is no drive '{name}': this project's files are in a bucket",
            "",
        )

    def offline_location(self, sha256: str) -> tuple[str, VolumeStatus] | None:
        return None

    # -- looking after it ---------------------------------------------------

    def iter_objects(self) -> Iterator[StoredObjectInfo]:
        """Every object in the bucket under the prefix, a page at a time: what
        is actually there, which is what a clean-up sweeps against."""
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self._cfg.bucket,
            Prefix=f"{self._cfg.prefix}/" if self._cfg.prefix else "",
        )
        for page in pages:
            for item in page.get("Contents", []):
                sha = self._sha_of(item["Key"])
                if sha is None:
                    continue
                modified = item.get("LastModified")
                yield StoredObjectInfo(
                    sha256=sha,
                    volume=self.name,
                    size=int(item["Size"]),
                    mtime=modified.timestamp() if modified else time.time(),
                )

    def reconcile_inventory(self) -> dict[str, int]:
        """Bring `stored_objects` in line with the bucket: a row for every
        object there (an unknown one unverified, until a read-back), and no
        row for one that is gone."""
        if self._session is None:
            return {"added_or_updated": 0, "removed": 0}
        present: set[str] = set()
        batch: list[tuple[str, str, int]] = []
        for obj in self.iter_objects():
            present.add(obj.sha256)
            batch.append((obj.sha256, self.name, obj.size))
            if len(batch) >= _RECONCILE_BATCH:
                inventory.upsert_copies(self._session, batch, verified=False)
                batch = []
        if batch:
            inventory.upsert_copies(self._session, batch, verified=False)
        removed = inventory.remove_absent(
            self._session, self.name, present, _RECONCILE_BATCH
        )
        return {"added_or_updated": len(present), "removed": removed}

    def sweep_stale_scratch(
        self, older_than_seconds: float, dry_run: bool = False
    ) -> int:
        """Multipart uploads begun more than `older_than_seconds` ago and never
        completed (an uploader that went away): counted, and unless `dry_run`
        aborted, which frees the parts."""
        cutoff = time.time() - older_than_seconds
        count = 0
        pages = self.client.get_paginator("list_multipart_uploads").paginate(
            Bucket=self._cfg.bucket,
            Prefix=f"{self._cfg.prefix}/" if self._cfg.prefix else "",
        )
        for page in pages:
            for upload in page.get("Uploads", []):
                begun = upload.get("Initiated")
                if begun is not None and begun.timestamp() >= cutoff:
                    continue
                count += 1
                if not dry_run:
                    self._call(
                        self.client.abort_multipart_upload,
                        Bucket=self._cfg.bucket,
                        Key=upload["Key"],
                        UploadId=upload["UploadId"],
                    )
        return count

    @contextlib.contextmanager
    def gc_lock(self) -> Iterator[None]:
        """One clean-up at a time in this process. (A host running clean-ups
        for many projects runs each project's in turn.)"""
        if not self._gc.acquire(blocking=False):
            raise GCAlreadyRunningError(
                "A clean-up is already running against this bucket. Wait for it "
                "to finish and retry."
            )
        try:
            yield
        finally:
            self._gc.release()

    def verify(
        self,
        shas: Iterable[str] | None = None,
        progress: Callable[[int], None] | None = None,
    ) -> list[str]:
        """Read back every copy recorded unverified (one that went in by parts,
        or that a reconcile found), or exactly `shas`, and hash it: a match is
        marked verified; a mismatch is removed from the bucket and the
        inventory, and returned, so the records citing it show the file as
        missing rather than serve the wrong bytes. `progress` is told how many
        have been read."""
        if self._session is None:
            return []
        bad: list[str] = []
        done = 0
        for page in self._verify_pages(shas):
            good: list[str] = []
            for sha in page:
                hasher = hashlib.sha256()
                try:
                    with self.open(sha) as f:
                        while chunk := f.read(_CHUNK):
                            hasher.update(chunk)
                except FileNotFoundError:
                    self._unregister(sha)
                    continue
                finally:
                    done += 1
                    if progress:
                        progress(done)
                if hasher.hexdigest() == sha:
                    good.append(sha)
                else:
                    log.warning("Object %s in the bucket does not hash to its key", sha)
                    self.delete(sha)
                    bad.append(sha)
            inventory.mark_verified(self._session, self.name, good)
        return bad

    def _verify_pages(self, shas: Iterable[str] | None) -> Iterator[list[str]]:
        if shas is not None:
            wanted = list(dict.fromkeys(shas))
            for i in range(0, len(wanted), 100):
                yield wanted[i : i + 100]
            return
        after = ""
        assert self._session is not None
        while page := inventory.unverified(self._session, self.name, after, 100):
            yield page
            after = page[-1]

    # -- straight to the bucket (`direct_files`) -----------------------------

    def begin_parts(self, *args: Any, **kwargs: Any) -> tuple[int, list[int]]:
        raise VolumeUnavailableError("This store takes parts straight (direct_files)")

    async def put_part(self, *args: Any, **kwargs: Any) -> None:
        raise VolumeUnavailableError("This store takes parts straight (direct_files)")

    def finish_parts(self, *args: Any, **kwargs: Any) -> FileRef:
        raise VolumeUnavailableError("This store takes parts straight (direct_files)")

    def upload_target(
        self,
        upload_id: str,
        size: int,
        sha256: str | None = None,
        parts: bool = False,
    ) -> DirectUpload | None:
        if not self._cfg.direct:
            return None
        bucket, key = self._cfg.bucket, self.staging_key(upload_id)
        expires = int(time.time()) + UPLOAD_SECONDS
        if (
            sha256 is not None
            and not parts
            and size <= min(SINGLE_PUT_MAX, MULTIPART_MIN)
        ):
            # S3 checks the whole object against this hash before keeping it
            # (and says so in its checksum, `complete_upload`).
            url = self._call(
                self.client.generate_presigned_url,
                "put_object",
                Params={"Bucket": bucket, "Key": key, "ChecksumSHA256": _b64(sha256)},
                ExpiresIn=UPLOAD_SECONDS,
                HttpMethod="PUT",
            )
            return DirectUpload(
                url=url,
                headers={"x-amz-checksum-sha256": _b64(sha256)},
                upload_id=None,
                part_size=size,
                parts=[],
                expires_at=expires,
            )
        part_size = _part_size(size)
        begun = self._call(self.client.create_multipart_upload, Bucket=bucket, Key=key)
        multipart_id = begun["UploadId"]
        urls = [
            DirectPart(
                number=n,
                url=self._call(
                    self.client.generate_presigned_url,
                    "upload_part",
                    Params={
                        "Bucket": bucket,
                        "Key": key,
                        "UploadId": multipart_id,
                        "PartNumber": n,
                    },
                    ExpiresIn=UPLOAD_SECONDS,
                    HttpMethod="PUT",
                ),
            )
            for n in range(1, max(1, math.ceil(size / part_size)) + 1)
        ]
        return DirectUpload(
            url=None,
            headers={},
            upload_id=multipart_id,
            part_size=part_size,
            parts=urls,
            expires_at=expires,
        )

    def resume_upload(
        self, upload_id: str, size: int, multipart_id: str
    ) -> ResumedUpload | None:
        """A multipart upload begun by `upload_target`, picked up again: the
        parts storage holds (ListParts, a page at a time) and fresh URLs for
        the others. A held part of the wrong size (the uploader cut it
        differently) is not counted: it is sent again. None when storage has
        no such upload."""
        bucket, key = self._cfg.bucket, self.staging_key(upload_id)
        part_size = _part_size(size)
        count = max(1, math.ceil(size / part_size))
        held: dict[int, UploadedPart] = {}
        marker = 0
        while True:
            try:
                page = _with_retries(
                    self.client.list_parts,
                    Bucket=bucket,
                    Key=key,
                    UploadId=multipart_id,
                    PartNumberMarker=marker,
                )
            except Exception as e:
                if _error_code(e) == "NoSuchUpload":
                    return None
                raise VolumeUnavailableError(
                    f"The bucket '{bucket}' can't be reached: {e}"
                ) from e
            for part in page.get("Parts", []):
                number = int(part["PartNumber"])
                want = min(part_size, size - (number - 1) * part_size)
                if 1 <= number <= count and int(part.get("Size", -1)) == want:
                    held[number] = UploadedPart(number, str(part["ETag"]))
            if not page.get("IsTruncated"):
                break
            marker = int(page["NextPartNumberMarker"])
        expires = int(time.time()) + UPLOAD_SECONDS
        urls = [
            DirectPart(
                number=n,
                url=self._call(
                    self.client.generate_presigned_url,
                    "upload_part",
                    Params={
                        "Bucket": bucket,
                        "Key": key,
                        "UploadId": multipart_id,
                        "PartNumber": n,
                    },
                    ExpiresIn=UPLOAD_SECONDS,
                    HttpMethod="PUT",
                ),
            )
            for n in range(1, count + 1)
            if n not in held
        ]
        return ResumedUpload(
            part_size=part_size,
            parts=urls,
            held=[held[n] for n in sorted(held)],
            expires_at=expires,
        )

    def complete_upload(
        self,
        upload_id: str,
        size: int,
        sha256: str,
        original_filename: str,
        multipart_id: str | None = None,
        parts: list[UploadedPart] | None = None,
    ) -> FileRef:
        """Check a staged upload and promote it: its size must be `size` and
        its bytes must hash to `sha256` (storage's own full-object checksum
        where it gives one, else read back here, a chunk at a time). Only then
        is it copied to the file's own key, if the file isn't held already,
        and recorded as verified; the staging object is removed either way. A
        file already held is never touched. Asking again after it was done
        answers the same."""
        if self._promote(
            upload_id,
            size,
            sha256,
            multipart_id,
            parts,
            self._held_at(sha256, size),
        ):
            self._register(sha256, size, verified=True)
        return self._ref(sha256, original_filename, size)

    def complete_uploads(
        self, uploads: list[StagedUpload], workers: int | None = None
    ) -> list[FileRef | Exception]:
        """`complete_upload` for many, several at once (each is a few requests
        to the bucket: a check, a copy, a look, a removal). In their order,
        each the file's FileRef, or the error that finishing it met (a
        ValidationError: nothing of it was stored). The inventory is asked and
        written on this thread only."""
        rows = (
            inventory.copies(self._session, [u.sha256 for u in uploads], [self.name])
            if self._session is not None
            else {}
        )
        held = {
            i
            for i, u in enumerate(uploads)
            if (r := rows.get(u.sha256)) and r[0][1] == u.size
        }
        if self._session is None:
            sizes = self._heads([u.sha256 for u in uploads])
            held = {i for i, u in enumerate(uploads) if sizes.get(u.sha256) == u.size}

        def promote(i: int) -> bool:
            u = uploads[i]
            return self._promote(
                u.upload_id, u.size, u.sha256, u.multipart_id, u.parts, i in held
            )

        out: list[FileRef | Exception] = []
        copied: list[StagedUpload] = []
        self._idle()
        for i, done in in_parallel(promote, range(len(uploads)), workers):
            u = uploads[i]
            try:
                if done.result():
                    copied.append(u)
            except (ValidationError, VolumeUnavailableError) as e:
                out.append(e)
                continue
            out.append(self._ref(u.sha256, u.filename, u.size))
        # Recorded once the bucket's work is done: no write is held open over
        # it (on SQLite that would block every other writer meanwhile).
        for u in copied:
            self._register(u.sha256, u.size, verified=True)
        return out

    def upload_targets(
        self,
        wanted: list[tuple[str, int, str | None]],
        workers: int | None = None,
    ) -> list[DirectUpload | None]:
        """`upload_target` for many (upload id, size, sha256), several at once
        (a file in parts costs a request to begin its multipart upload)."""
        self._idle()
        return [
            done.result()
            for _, done in in_parallel(
                lambda w: self.upload_target(w[0], w[1], w[2]), wanted, workers
            )
        ]

    def _promote(
        self,
        upload_id: str,
        size: int,
        sha256: str,
        multipart_id: str | None,
        parts: list[UploadedPart] | None,
        held: bool,
    ) -> bool:
        """The bucket's half of `complete_upload` (no inventory: any thread):
        True when the file was copied to its own key and is to be recorded."""
        bucket, staging = self._cfg.bucket, self.staging_key(upload_id)
        if multipart_id is not None:
            try:
                self._call(
                    self.client.complete_multipart_upload,
                    Bucket=bucket,
                    Key=staging,
                    UploadId=multipart_id,
                    MultipartUpload={
                        "Parts": [
                            {"ETag": p.etag, "PartNumber": p.number}
                            for p in sorted(parts or [], key=lambda p: p.number)
                        ]
                    },
                )
            except Exception as e:
                # Finished before (this is a repeat), or never begun: what is
                # staged, or already held, says which.
                if not _is_code(e, "NoSuchUpload"):
                    if _is_code(e, "InvalidPart", "InvalidPartOrder", "EntityTooSmall"):
                        raise ValidationError(
                            "The parts sent don't make up the file: send it again"
                        ) from e
                    raise
        head = self._head_key(staging, checksum=True)
        if head is None:
            if held:
                return False  # done before
            raise ValidationError("The upload did not arrive: send the file again")
        found, checksum = head
        if found != size:
            self._drop(staging)
            raise ValidationError(
                f"The upload is {found} bytes, not the {size} announced; "
                "it was not kept"
            )
        if checksum != _b64(sha256):
            try:
                digest = self._hash_key(staging, size)
            except FileNotFoundError:
                # Another finish of the same upload took it meanwhile.
                if held or self._head(sha256) == size:
                    return False
                raise ValidationError(
                    "The upload did not arrive: send the file again"
                ) from None
            if digest != sha256:
                self._drop(staging)
                raise ValidationError(
                    "The file that arrived doesn't match its hash; it was not kept"
                )
        copied = False
        if not held:
            origin = {"Bucket": bucket, "Key": staging}
            key = self.key_of(sha256)
            if size <= SINGLE_PUT_MAX:
                self._call(
                    self.client.copy_object, Bucket=bucket, Key=key, CopySource=origin
                )
            else:
                self._copy_in_parts(bucket, key, origin, size)
            if self._head(sha256) != size:
                raise VolumeUnavailableError(
                    f"The bucket '{bucket}' did not keep the copy; try again"
                )
            copied = True
        self._drop(staging)
        return copied

    def abort_upload(self, upload_id: str, multipart_id: str | None = None) -> None:
        """Drop a staged upload: its multipart upload, and what was staged."""
        staging = self.staging_key(upload_id)
        if multipart_id is not None:
            self._abort(staging, multipart_id)
        self._drop(staging)

    def _held_at(self, sha256: str, size: int) -> bool:
        """Whether the file is held (inventory, else the bucket) at `size`."""
        if self._session is not None:
            rows = self.copies([sha256]).get(sha256) or []
            return bool(rows) and rows[0][1] == size
        return self._head(sha256) == size

    def _head_key(
        self, key: str, checksum: bool = False
    ) -> tuple[int, str | None] | None:
        """An object's size and, with `checksum`, its full-object SHA-256 as
        storage gives it (base64; None when it gives none, or only a checksum
        of parts, which is not the file's), or None when it isn't there."""
        extra = {"ChecksumMode": "ENABLED"} if checksum else {}
        try:
            answer = self._call(
                self.client.head_object, Bucket=self._cfg.bucket, Key=key, **extra
            )
        except Exception as e:
            if _is_missing(e):
                return None
            raise
        value = answer.get("ChecksumSHA256") if checksum else None
        if value and ("-" in str(value) or answer.get("ChecksumType") == "COMPOSITE"):
            value = None  # a checksum of the parts' checksums
        return int(answer["ContentLength"]), (str(value) if value else None)

    def _hash_key(self, key: str, size: int) -> str:
        """The SHA-256 of an object, read back a chunk at a time."""
        hasher = hashlib.sha256()
        reader = _Reader(self.client, self._cfg.bucket, key, size)
        try:
            while chunk := reader.read(_CHUNK):
                hasher.update(chunk)
        except Exception as e:
            if _is_missing(e):
                raise FileNotFoundError(key) from e
            raise
        finally:
            reader.close()
        return hasher.hexdigest()

    def _drop(self, key: str) -> None:
        """Remove a staging object; already gone is fine."""
        try:
            self.client.delete_object(Bucket=self._cfg.bucket, Key=key)
        except Exception as e:  # noqa: BLE001 - the host sweeps what is left
            log.debug("Could not drop %s: %s", key, e)

    def _abort(self, key: str, upload_id: str) -> None:
        """Drop an unfinished multipart upload; gone already is fine."""
        try:
            self.client.abort_multipart_upload(
                Bucket=self._cfg.bucket, Key=key, UploadId=upload_id
            )
        except Exception as e:  # noqa: BLE001 - its parts expire with the sweep
            log.debug("Could not drop upload %s: %s", upload_id, e)

    def download_urls(self, shas: Iterable[str]) -> dict[str, str]:
        """A presigned GET for each of these, which the caller knows are held
        (no question to the bucket or the inventory: a URL is signed here).
        Empty unless this store hands out URLs (`direct`)."""
        if not self._cfg.direct:
            return {}
        return {
            sha: str(
                self.client.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self._cfg.bucket, "Key": self.key_of(sha)},
                    ExpiresIn=DOWNLOAD_SECONDS,
                )
            )
            for sha in dict.fromkeys(shas)
        }

    def download_url(self, sha256: str, filename: str | None = None) -> str | None:
        """None unless the bucket is known to hold the file: a redirect to a
        404 would hide that the file isn't here."""
        if not self._cfg.direct or not self.exists(sha256):
            return None
        params: dict[str, Any] = {
            "Bucket": self._cfg.bucket,
            "Key": self.key_of(sha256),
        }
        if filename:
            params["ResponseContentDisposition"] = attachment(filename)
        return str(
            self._call(
                self.client.generate_presigned_url,
                "get_object",
                Params=params,
                ExpiresIn=DOWNLOAD_SECONDS,
            )
        )

    # -- inventory ----------------------------------------------------------

    def _register(self, sha256: str, size: int, *, verified: bool) -> None:
        if self._session is not None:
            inventory.upsert_copies(
                self._session, [(sha256, self.name, size)], verified=verified
            )

    def _unregister(self, sha256: str) -> None:
        if self._session is not None:
            inventory.forget_copy(self._session, sha256, self.name)


@dataclasses.dataclass(frozen=True)
class StagedUpload:
    """A direct upload to finish (`complete_uploads`)."""

    upload_id: str
    size: int
    sha256: str
    filename: str
    multipart_id: str | None = None
    parts: list[UploadedPart] | None = None


class PutLane:
    """Files read one after another from one stream (a pack), each sent to the
    bucket while the next is read. The reader hashes each file itself and hands
    it over (`send`) only when it is the content it claims, so it goes straight
    to its own key. At most `workers` are on their way, and the bytes they hold
    in memory stay within `budget` (`room` says when to wait, `wait_one`
    waits). What arrived is recorded on the reader's thread (`settled`); a
    failure (the bucket can't be reached) is raised there once the rest have
    landed (`finish`).

    `held_bytes` is what the files on their way hold in memory now;
    `peak_bytes` the most they ever held."""

    def __init__(self, store: S3ObjectStore, workers: int, budget: int) -> None:
        self._store = store
        self._twin = store.detached()
        self.workers = max(1, workers)
        self.budget = budget
        self._flying: deque[tuple[str, int, int, Path | None, Future[None]]] = deque()
        self.held_bytes = 0
        self.peak_bytes = 0
        self._error: Exception | None = None

    def holds(self, sha256: str) -> bool:
        """Whether the bucket holds it already (asked of the inventory)."""
        return self._store.exists(sha256)

    def buffers(self, size: int) -> bool:
        """Whether a file of `size` is kept in memory (else in a temporary
        file) while it waits to be sent."""
        return size <= S3_BUFFER_FILE_MAX

    def room(self, size: int) -> bool:
        """Whether a file of `size` may be read now, or one on its way must
        land first."""
        cost = size if self.buffers(size) else 0
        return not self._flying or (
            len(self._flying) < self.workers and self.held_bytes + cost <= self.budget
        )

    def oldest(self) -> Future[None] | None:
        return self._flying[0][4] if self._flying else None

    def send(self, sha256: str, size: int, body: bytes | Path) -> None:
        cost = size if isinstance(body, (bytes, bytearray)) else 0
        path = body if isinstance(body, Path) else None
        future = bucket_pool().submit(self._twin.put_known, sha256, body, size)
        self._flying.append((sha256, size, cost, path, future))
        self.held_bytes += cost
        self.peak_bytes = max(self.peak_bytes, self.held_bytes)

    def settled(self) -> list[str]:
        """Record those at the front that have landed; their hashes."""
        out: list[str] = []
        while self._flying and self._flying[0][4].done():
            sha, size, cost, path, future = self._flying.popleft()
            self.held_bytes -= cost
            if path is not None:
                path.unlink(missing_ok=True)
            try:
                future.result()
            except Exception as e:  # noqa: BLE001 - raised by `finish`
                self._error = self._error or e
                continue
            self._store.record_stored(sha, size, verified=True)
            out.append(sha)
        return out

    def failed(self) -> Exception | None:
        return self._error

    def finish(self) -> list[str]:
        """Wait for all on their way and record them; raises the first
        failure once they have."""
        futures_wait([f[4] for f in self._flying])
        out = self.settled()
        if self._error is not None:
            raise self._error
        return out

    def abandon(self) -> None:
        """The stream broke: wait for what is on its way (what landed is
        still recorded), and drop the temporary files."""
        futures_wait([f[4] for f in self._flying])
        self.settled()
