"""A bucket in memory, shaped like a boto3 S3 client, with an HTTP front for
the presigned URLs it hands out, so the direct-upload path (device → storage →
authority) runs end to end over real sockets without AWS or moto.

Only what `S3ObjectStore` calls is here. A presigned URL is
`http://127.0.0.1:<port>/<bucket>/<key>?op=...`; the front checks what S3
would: a whole-file PUT must carry the `x-amz-checksum-sha256` the URL was
signed with and the bytes must hash to it.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import io
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from collections.abc import Callable
from typing import Any


class ClientError(Exception):
    """Shaped like botocore's: the code is in `response`."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.response = {"Error": {"Code": code, "Message": message}}


class _Body:
    def __init__(self, data: bytes) -> None:
        self._f = io.BytesIO(data)

    def read(self, size: int | None = None) -> bytes:
        return self._f.read(-1 if size is None else size)

    def close(self) -> None:
        self._f.close()

    def __enter__(self) -> _Body:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class _Paginator:
    def __init__(self, pages: list[dict[str, Any]]) -> None:
        self._pages = pages

    def paginate(self, **_kwargs: Any) -> list[dict[str, Any]]:
        return self._pages


class ReadTimeoutError(Exception):
    """Named like botocore's: a request that timed out."""


def _api(method: Callable[..., Any]) -> Callable[..., Any]:
    """A call of the client's API: faults injected for it are raised first
    (`fail_next`), it takes `delay` seconds, and the calls in flight at once
    are counted (`in_flight`, `peak_in_flight`)."""

    @functools.wraps(method)
    def call(self: FakeS3, *args: Any, **kwargs: Any) -> Any:
        name = method.__name__
        with self._lock:
            queued = self.faults.get(name)
            fault = queued.pop(0) if queued else None
            self.in_flight += 1
            self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            if self.on_call is not None:
                self.on_call(name)
            if self.delay:
                time.sleep(self.delay)
            if fault is not None:
                self.calls.append(f"{name}!")
                raise fault
            return method(self, *args, **kwargs)
        finally:
            with self._lock:
                self.in_flight -= 1

    return call


class FakeS3:
    def __init__(self, serve: bool = False, page_size: int = 2) -> None:
        self._lock = threading.Lock()
        # Errors to raise, per API method, before doing it (`fail_next`).
        self.faults: dict[str, list[Exception]] = {}
        # Seconds each API call takes (a bucket on hard disks: ~0.3 s), and
        # how many ran at once.
        self.delay = 0.0
        # Called with the API method's name before each call (a test checking
        # what the caller holds while the bucket is asked).
        self.on_call: Callable[[str], None] | None = None
        self.in_flight = 0
        self.peak_in_flight = 0
        self.objects: dict[tuple[str, str], tuple[bytes, datetime]] = {}
        self.uploads: dict[str, dict[str, Any]] = {}
        # The full-object SHA-256 (base64) S3 keeps for an object put whole
        # with a checksum it checked; HeadObject gives it with ChecksumMode.
        self.checksums: dict[tuple[str, str], str] = {}
        # Whether it does (a provider that keeps no checksum: False).
        self.keeps_checksums = True
        self.calls: list[str] = []
        self.page_size = page_size  # small, so paging is exercised
        # Presigned URLs are numbered as they are made; those numbered below
        # `expired_below` answer as an expired URL does (`expire_urls`).
        self.minted = 0
        self.expired_below = 0
        # Each GET served over HTTP: (key, the Range asked, or None).
        self.gets: list[tuple[str, str | None]] = []
        # Each part PUT over HTTP: the part's number (a refused one counts).
        self.part_puts: list[int] = []
        # When set, the part PUT with this number (counting from 1) finds
        # every URL made so far expired, as `expire_at_get` does for reads.
        self.expire_at_put: int | None = None
        # When set, the GET with this number (counting from 1) finds every URL
        # made so far expired: an expiry in the middle of a download.
        self.expire_at_get: int | None = None
        self._server: ThreadingHTTPServer | None = None
        self.base = "http://s3.invalid"
        if serve:
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self))
            threading.Thread(target=self._server.serve_forever, daemon=True).start()
            self.base = f"http://127.0.0.1:{self._server.server_port}"

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    # -- boto3 client shape ----------------------------------------------

    @_api
    def put_object(
        self, Bucket: str, Key: str, Body: Any, ChecksumSHA256: str | None = None
    ) -> dict[str, Any]:
        self.calls.append("put_object")
        data = Body if isinstance(Body, bytes) else Body.read()
        if ChecksumSHA256 is not None and _b64sha(data) != ChecksumSHA256:
            raise ClientError("BadDigest", "The SHA256 you specified did not match")
        self._keep(Bucket, Key, data, ChecksumSHA256)
        return {"ETag": _etag(data)}

    @_api
    def upload_file(
        self, Filename: str, Bucket: str, Key: str, ExtraArgs: Any = None
    ) -> None:
        self.calls.append("upload_file")
        with open(Filename, "rb") as f:
            self.objects[(Bucket, Key)] = (f.read(), _now())

    @_api
    def copy_object(
        self, Bucket: str, Key: str, CopySource: dict[str, str]
    ) -> dict[str, Any]:
        self.calls.append("copy_object")
        data = self._get(CopySource["Bucket"], CopySource["Key"])
        self._keep(Bucket, Key, data)
        return {"CopyObjectResult": {"ETag": _etag(data)}}

    @_api
    def upload_part_copy(
        self,
        Bucket: str,
        Key: str,
        UploadId: str,
        PartNumber: int,
        CopySource: dict[str, str],
        CopySourceRange: str,
    ) -> dict[str, Any]:
        self.calls.append("upload_part_copy")
        data = self._get(CopySource["Bucket"], CopySource["Key"])
        start, _, end = CopySourceRange.removeprefix("bytes=").partition("-")
        part = data[int(start) : int(end) + 1]
        self.uploads[UploadId]["parts"][int(PartNumber)] = part
        return {"CopyPartResult": {"ETag": _etag(part)}}

    @_api
    def get_object(self, Bucket: str, Key: str, Range: str | None = None) -> dict:
        self.calls.append("get_object")
        data = self._get(Bucket, Key)
        if Range:
            start, _, end = Range.removeprefix("bytes=").partition("-")
            data = data[int(start) : (int(end) + 1) if end else None]
        return {"Body": _Body(data), "ContentLength": len(data)}

    @_api
    def head_object(
        self, Bucket: str, Key: str, ChecksumMode: str | None = None
    ) -> dict[str, Any]:
        self.calls.append("head_object")
        data, modified = self._entry(Bucket, Key)
        answer: dict[str, Any] = {"ContentLength": len(data), "LastModified": modified}
        checksum = self.checksums.get((Bucket, Key))
        if ChecksumMode == "ENABLED" and checksum:
            answer["ChecksumSHA256"] = checksum
            answer["ChecksumType"] = "FULL_OBJECT"
        return answer

    @_api
    def delete_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append("delete_object")
        self.objects.pop((Bucket, Key), None)
        self.checksums.pop((Bucket, Key), None)
        return {}

    def list_objects_v2(
        self, Bucket: str, Prefix: str = "", MaxKeys: int = 1000
    ) -> dict[str, Any]:
        self.calls.append("list_objects_v2")
        items = [
            {"Key": key, "Size": len(data), "LastModified": modified}
            for (bucket, key), (data, modified) in sorted(self.objects.items())
            if bucket == Bucket and key.startswith(Prefix)
        ][:MaxKeys]
        return {"Contents": items, "KeyCount": len(items)} if items else {"KeyCount": 0}

    def get_paginator(self, name: str) -> _Paginator:
        if name == "list_objects_v2":
            items = [
                {"Key": key, "Size": len(data), "LastModified": modified}
                for (_, key), (data, modified) in sorted(self.objects.items())
            ]
            pages = [
                {"Contents": items[i : i + self.page_size]}
                for i in range(0, len(items), self.page_size)
            ] or [{}]
            return _Paginator(pages)
        if name == "list_multipart_uploads":
            uploads = [
                {"UploadId": uid, "Key": u["key"], "Initiated": u["initiated"]}
                for uid, u in self.uploads.items()
            ]
            return _Paginator([{"Uploads": uploads}] if uploads else [{}])
        raise ValueError(name)

    @_api
    def create_multipart_upload(self, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append("create_multipart_upload")
        upload_id = uuid.uuid4().hex
        self.uploads[upload_id] = {
            "bucket": Bucket,
            "key": Key,
            "parts": {},
            "initiated": _now(),
        }
        return {"UploadId": upload_id}

    @_api
    def upload_part(
        self, Bucket: str, Key: str, UploadId: str, PartNumber: int, Body: Any
    ) -> dict[str, Any]:
        data = Body if isinstance(Body, bytes) else Body.read()
        if UploadId not in self.uploads:
            raise ClientError("NoSuchUpload", "The upload does not exist")
        self.uploads[UploadId]["parts"][int(PartNumber)] = data
        return {"ETag": _etag(data)}

    @_api
    def list_parts(
        self,
        Bucket: str,
        Key: str,
        UploadId: str,
        PartNumberMarker: int = 0,
        MaxParts: int = 2,
    ) -> dict[str, Any]:
        self.calls.append("list_parts")
        if UploadId not in self.uploads:
            raise ClientError("NoSuchUpload", "The upload does not exist")
        parts = self.uploads[UploadId]["parts"]
        numbers = [n for n in sorted(parts) if n > int(PartNumberMarker)]
        page = numbers[:MaxParts]
        answer: dict[str, Any] = {
            "Parts": [
                {"PartNumber": n, "ETag": _etag(parts[n]), "Size": len(parts[n])}
                for n in page
            ],
            "IsTruncated": len(numbers) > len(page),
        }
        if answer["IsTruncated"]:
            answer["NextPartNumberMarker"] = page[-1]
        return answer

    @_api
    def complete_multipart_upload(
        self, Bucket: str, Key: str, UploadId: str, MultipartUpload: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append("complete_multipart_upload")
        if UploadId not in self.uploads:
            raise ClientError("NoSuchUpload", "The upload does not exist")
        upload = self.uploads.pop(UploadId)
        data = b""
        for part in sorted(MultipartUpload["Parts"], key=lambda p: p["PartNumber"]):
            stored = upload["parts"][int(part["PartNumber"])]
            if _etag(stored) != part["ETag"]:
                raise ClientError("InvalidPart", "ETag does not match")
            data += stored
        self._keep(Bucket, Key, data)
        return {}

    @_api
    def abort_multipart_upload(self, Bucket: str, Key: str, UploadId: str) -> dict:
        self.calls.append("abort_multipart_upload")
        self.uploads.pop(UploadId, None)
        return {}

    def generate_presigned_url(
        self,
        ClientMethod: str,
        Params: dict[str, Any],
        ExpiresIn: int = 3600,
        HttpMethod: str | None = None,
    ) -> str:
        self.minted += 1
        query: dict[str, str] = {
            "X-Amz-Expires": str(ExpiresIn),
            "minted": str(self.minted),
        }
        if ClientMethod == "put_object":
            query["op"] = "put"
            if "ChecksumSHA256" in Params:
                query["checksum"] = Params["ChecksumSHA256"]
        elif ClientMethod == "upload_part":
            query["op"] = "part"
            query["uploadId"] = Params["UploadId"]
            query["partNumber"] = str(Params["PartNumber"])
        elif ClientMethod == "get_object":
            query["op"] = "get"
            if "ResponseContentDisposition" in Params:
                query["response-content-disposition"] = Params[
                    "ResponseContentDisposition"
                ]
        else:
            raise ValueError(ClientMethod)
        path = f"/{Params['Bucket']}/{urllib.parse.quote(Params['Key'])}"
        return f"{self.base}{path}?{urllib.parse.urlencode(query)}"

    # -- for tests ----------------------------------------------------------

    def fail_next(
        self, method: str, error: str | Exception = "SlowDown", times: int = 1
    ) -> None:
        """The next `times` calls of `method` fail with `error` (a client
        error's code, e.g. "SlowDown" for a 503, or an exception) before doing
        anything."""
        fault = (
            ClientError(error, "Please reduce your request rate.")
            if isinstance(error, str)
            else error
        )
        with self._lock:
            self.faults.setdefault(method, []).extend([fault] * times)

    def expire_urls(self) -> None:
        """Every presigned URL made so far now answers as an expired one."""
        self.expired_below = self.minted + 1

    def age_uploads(self, seconds: float) -> None:
        for upload in self.uploads.values():
            upload["initiated"] -= timedelta(seconds=seconds)

    def _keep(
        self, bucket: str, key: str, data: bytes, checksum: str | None = None
    ) -> None:
        self.objects[(bucket, key)] = (data, _now())
        if checksum and self.keeps_checksums:
            self.checksums[(bucket, key)] = checksum
        else:
            self.checksums.pop((bucket, key), None)

    def _entry(self, bucket: str, key: str) -> tuple[bytes, datetime]:
        try:
            return self.objects[(bucket, key)]
        except KeyError:
            raise ClientError("404", "Not Found") from None

    def _get(self, bucket: str, key: str) -> bytes:
        return self._entry(bucket, key)[0]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _etag(data: bytes) -> str:
    return '"' + hashlib.md5(data).hexdigest() + '"'


def _b64sha(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")


def _handler(fake: FakeS3) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # quiet
            pass

        def _where(self) -> tuple[str, str, dict[str, str]]:
            url = urllib.parse.urlsplit(self.path)
            bucket, _, key = url.path.lstrip("/").partition("/")
            query = dict(urllib.parse.parse_qsl(url.query))
            return bucket, urllib.parse.unquote(key), query

        def _body(self) -> bytes:
            return self.rfile.read(int(self.headers.get("Content-Length", "0")))

        def _answer(self, status: int, body: bytes = b"", **headers: str) -> None:
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name.replace("_", "-"), value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_PUT(self) -> None:  # noqa: N802 - the stdlib's name
            bucket, key, query = self._where()
            data = self._body()
            if query.get("op") == "put":
                # S3 refuses an unsigned x-amz header and a wrong checksum.
                sent = self.headers.get("x-amz-checksum-sha256")
                if "checksum" in query and (
                    sent != query["checksum"] or _b64sha(data) != sent
                ):
                    return self._answer(400, b"BadDigest")
                if self.headers.get("Authorization"):
                    return self._answer(400, b"Only one auth mechanism allowed")
                fake._keep(bucket, key, data, sent)
                return self._answer(200, ETag=_etag(data))
            if query.get("op") == "part":
                fake.part_puts.append(int(query["partNumber"]))
                if fake.expire_at_put == len(fake.part_puts):
                    fake.expire_urls()
                if self._expired(query):
                    return self._answer(
                        403, b"<Code>AccessDenied</Code>Request has expired"
                    )
                try:
                    etag = fake.upload_part(
                        bucket, key, query["uploadId"], int(query["partNumber"]), data
                    )["ETag"]
                except ClientError:
                    return self._answer(404, b"NoSuchUpload")
                return self._answer(200, ETag=etag)
            self._answer(400, b"unknown operation")

        def _expired(self, query: dict[str, str]) -> bool:
            return int(query.get("minted", "0")) < fake.expired_below

        def do_GET(self) -> None:  # noqa: N802
            bucket, key, query = self._where()
            if self.headers.get("Authorization"):
                return self._answer(400, b"Only one auth mechanism allowed")
            asked = self.headers.get("Range")
            if self.command == "GET":
                fake.gets.append((key, asked))
                if fake.expire_at_get == len(fake.gets):
                    fake.expire_urls()
            if self._expired(query):
                # As S3 answers a presigned URL past its expiry.
                return self._answer(
                    403, b"<Code>AccessDenied</Code>Request has expired"
                )
            try:
                data = fake._get(bucket, key)
            except ClientError:
                return self._answer(404, b"NoSuchKey")
            headers = {}
            if "response-content-disposition" in query:
                headers["Content_Disposition"] = query["response-content-disposition"]
            if asked and asked.startswith("bytes="):
                # S3 honours a single byte range: 206 with where it lies, or
                # 416 when it starts past the end.
                first, _, last = asked.removeprefix("bytes=").partition("-")
                start = int(first)
                end = min(int(last), len(data) - 1) if last else len(data) - 1
                if start >= len(data):
                    return self._answer(416, Content_Range=f"bytes */{len(data)}")
                headers["Content_Range"] = f"bytes {start}-{end}/{len(data)}"
                return self._answer(206, data[start : end + 1], **headers)
            self._answer(200, data, **headers)

        do_HEAD = do_GET  # noqa: N815

    return Handler
