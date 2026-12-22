"""Zenodo as a `DepositTarget`, over InvenioRDM's records API.

`POST /api/records` makes a draft, `POST .../draft/pids/doi` reserves its DOI,
each file is `POST .../draft/files` then `PUT .../content` then `POST
.../commit`, and `POST .../draft/actions/publish` makes it permanent
(https://inveniordm.docs.cern.ch/reference/rest_api_drafts_records/). The
address is a setting: https://zenodo.org, or https://sandbox.zenodo.org (own
accounts and tokens; its DOIs start 10.5072 and are not real).

The token is sent as a bearer header and appears in no log or error. A file's
bytes are streamed from disk, so memory does not grow with a file. A request
is repeated only where that is safe (a busy answer, or a request that can
repeat); redirects are never followed (the token must not leave the address
it was given for).
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, BinaryIO
from urllib.parse import quote, urlsplit

from civex.domain.deposit import DepositMetadata
from civex.domain.deposit_targets import (
    ZENODO_LIMITS,
    merge_published,
    sent_summary,
    zenodo_record,
)
from civex.domain.exceptions import ValidationError
from civex.services.deposit_target import (
    CHECKSUM,
    GONE,
    REFUSED,
    TOKEN,
    UNAVAILABLE,
    Account,
    DepositError,
    Draft,
    OnBytes,
    SENT,
    Published,
    UploadFile,
)

ZENODO = "https://zenodo.org"
SANDBOX = "https://sandbox.zenodo.org"
_BLOCK = 1024 * 1024
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_BUSY = {429, 503}  # not processed: safe to repeat whatever the method
_FLAKY = {500, 502, 504}  # may have been processed: repeat only what can repeat
_REPEATABLE = {"GET", "PUT", "DELETE"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class _Body:
    """A file as a request body: read in blocks, counting what went out."""

    def __init__(self, f: BinaryIO, on_bytes: OnBytes | None) -> None:
        self._f = f
        self._on = on_bytes
        self.sent = 0

    def read(self, n: int = -1) -> bytes:
        data = self._f.read(n if n and n > 0 else _BLOCK)
        self.sent += len(data)
        if data and self._on:
            self._on(len(data))
        return data


_COMMUNITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


# The metadata keys civex may send from a release. Updating a published
# record changes only what civex sent, then or now (`merge_published`); the
# rest of the record's metadata, set at Zenodo, is kept.
MANAGED_FIELDS = frozenset(
    {
        "resource_type",
        "title",
        "publication_date",
        "publisher",
        "creators",
        "description",
        "version",
        "rights",
        "subjects",
        "contributors",
        "languages",
        "funding",
        "related_identifiers",
        "additional_descriptions",
    }
)


class ZenodoTarget:
    name = "zenodo"
    limits = ZENODO_LIMITS

    def __init__(
        self,
        token: str,
        base_url: str = ZENODO,
        *,
        timeout: float = 120.0,
        attempts: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        parts = urlsplit(base_url)
        if parts.scheme != "https" and not (
            parts.scheme == "http" and parts.hostname in _LOOPBACK
        ):
            raise ValidationError("A repository address starts with https://")
        if not token.strip():
            raise ValidationError("A token is needed to deposit")
        self.base_url = base_url.rstrip("/")
        self._token = token.strip()
        self._timeout = timeout
        self._attempts = attempts
        self._sleep = sleep
        ctx = None
        if parts.scheme == "https":
            from civex.tls import ssl_context

            ctx = ssl_context()
        handlers: list[Any] = [_NoRedirect()]
        if ctx is not None:
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        self._opener = urllib.request.build_opener(*handlers)

    def __repr__(self) -> str:  # never shows the token
        return f"ZenodoTarget({self.base_url})"

    # -- the protocol ------------------------------------------------------

    def account(self) -> Account:
        """Checks the token (any signed-in request will do)."""
        self._call("GET", "/api/user/records?size=1")
        return Account()

    def create(self, meta: DepositMetadata) -> Draft:
        got = self._call("POST", "/api/records", zenodo_record(meta), ok=(201,))
        return self._draft(got)

    def reserve_doi(self, draft: Draft) -> Draft:
        try:
            got = self._call(
                "POST", f"/api/records/{draft.id}/draft/pids/doi", ok=(201,)
            )
        except DepositError as e:
            if e.code != REFUSED:
                raise
            # One is reserved already (a retry): take it.
            got = self._call("GET", f"/api/records/{draft.id}/draft")
        pid = (got.get("pids") or {}).get("doi") or {}
        if not pid.get("identifier"):
            raise DepositError("The repository did not reserve a DOI.", REFUSED)
        return Draft(
            draft.id,
            draft.url,
            pid["identifier"],
            {"pids": {"doi": pid}},
        )

    def state(self, draft: Draft) -> str:
        try:
            self._call("GET", f"/api/records/{draft.id}/draft")
            return "draft"
        except DepositError as e:
            if e.code != GONE:
                raise
        try:
            self._call("GET", f"/api/records/{draft.id}")
            return "published"
        except DepositError as e:
            if e.code == GONE:
                return "gone"
            raise

    def upload(
        self, draft: Draft, file: UploadFile, on_bytes: OnBytes | None = None
    ) -> str:
        base = f"/api/records/{draft.id}/draft/files"
        have = {e.get("key"): e for e in self._call("GET", base).get("entries") or []}
        entry = have.get(file.key)
        if entry and entry.get("status") == "completed":
            if (
                entry.get("size") == file.size
                and _md5(entry.get("checksum")) == file.md5
            ):
                if on_bytes:
                    on_bytes(file.size)
                return f"md5:{file.md5}"
            self._call("DELETE", f"{base}/{quote(file.key)}", ok=(204,))
            entry = None
        if entry is None:
            self._call("POST", base, [{"key": file.key}], ok=(201,))
        sent = [0]

        def counted(n: int) -> None:
            sent[0] += n
            if on_bytes:
                on_bytes(n)

        def thrown_away() -> None:
            if on_bytes and sent[0]:
                on_bytes(-sent[0])
            sent[0] = 0

        self._send_file(f"{base}/{quote(file.key)}/content", file, counted, thrown_away)
        done = self._call("POST", f"{base}/{quote(file.key)}/commit")
        checksum = str(done.get("checksum") or "")
        if _md5(checksum) != file.md5 or done.get("size", file.size) != file.size:
            raise DepositError(
                f"{file.key} arrived different from what was sent. Try again.",
                CHECKSUM,
            )
        return checksum

    def set_metadata(self, draft: Draft, meta: DepositMetadata) -> None:
        body = zenodo_record(meta, draft.extra.get("pids"))
        sent = body["metadata"]
        if "access" in draft.extra:
            # Editing a published record: its access (and embargo) stay as
            # they are, and so does what was set at Zenodo; what civex sent
            # last time and sends no more goes.
            body["access"] = draft.extra["access"]
            body["metadata"] = merge_published(
                draft.extra.get("metadata") or {}, sent, draft.extra.get(SENT)
            )
        self._call("PUT", f"/api/records/{draft.id}/draft", body)
        draft.extra[SENT] = sent_summary(sent)

    def edit(self, record_id: str) -> Draft:
        """Open a published record for editing (Zenodo's edit draft: the same
        record, its DOI and files kept). `set_metadata` then `publish` save
        the change; `discard` drops it and leaves the record as it was."""
        got = self._call(
            "POST", f"/api/records/{quote(record_id, safe='')}/draft", ok=(200, 201)
        )
        draft = self._draft(got)
        pids = got.get("pids") or {}
        return Draft(
            draft.id,
            draft.url,
            draft.doi,
            {
                "pids": pids,
                "access": got.get("access") or {},
                "metadata": got.get("metadata") or {},
            },
        )

    def publish(self, draft: Draft) -> Published:
        got = self._call(
            "POST", f"/api/records/{draft.id}/draft/actions/publish", ok=(202,)
        )
        doi = ((got.get("pids") or {}).get("doi") or {}).get("identifier") or draft.doi
        if not doi:
            raise DepositError("The repository published without a DOI.", REFUSED)
        links = got.get("links") or {}
        return Published(
            doi, links.get("self_html") or f"{self.base_url}/records/{draft.id}"
        )

    def ask_community(self, record_id: str, community: str) -> str:
        """Ask a community to include a published record (Zenodo's inclusion
        request: the community's curators decide, so the record and its DOI
        never wait for them). `community` is its short name, as in its address
        on Zenodo, or its id. Returns the request's state as Zenodo gives it
        (`submitted`, or `accepted` where no review is needed)."""
        community = community.strip()
        if not _COMMUNITY.fullmatch(community):
            raise ValidationError(
                "A community is named by its short name, as in its address on Zenodo"
            )
        got = self._call(
            "POST",
            f"/api/records/{quote(record_id, safe='')}/communities",
            {"communities": [{"id": community}]},
            ok=(200, 201),
        )
        processed = got.get("processed") or []
        if not processed:
            why = _words(json.dumps(got.get("errors") or []).encode())
            raise DepositError(
                f"The community did not take the request ({why}).", REFUSED
            )
        request = (processed[0] or {}).get("request") or {}
        return str(request.get("status") or "submitted")

    def discard(self, draft: Draft) -> None:
        try:
            self._call("DELETE", f"/api/records/{draft.id}/draft", ok=(204,))
        except DepositError as e:
            if e.code != GONE:
                raise

    # -- the wire ----------------------------------------------------------

    def _draft(self, got: dict[str, Any]) -> Draft:
        rid = str(got["id"])
        links = got.get("links") or {}
        pid = (got.get("pids") or {}).get("doi") or {}
        return Draft(
            rid,
            links.get("self_html") or f"{self.base_url}/uploads/{rid}",
            pid.get("identifier"),
            {"pids": {"doi": pid}} if pid.get("identifier") else {},
        )

    def _send_file(
        self,
        path: str,
        file: UploadFile,
        counted: OnBytes,
        thrown_away: Callable[[], None],
    ) -> None:
        def body() -> _Body:
            return _Body(open(file.path, "rb"), counted)

        self._request(
            "PUT",
            path,
            body,
            {
                "Content-Type": "application/octet-stream",
                "Content-Length": str(file.size),
            },
            ok=(200,),
            on_retry=thrown_away,
        )

    def _call(
        self,
        method: str,
        path: str,
        payload: Any = None,
        ok: tuple[int, ...] = (200, 201, 202, 204),
    ) -> dict[str, Any]:
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Accept": "application/vnd.inveniordm.v1+json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        raw = self._request(method, path, (lambda: data) if data else None, headers, ok)
        if not raw:
            return {}
        try:
            out = json.loads(raw)
        except ValueError:
            raise DepositError(
                "The repository answered with something that is not a deposit reply.",
                UNAVAILABLE,
            )
        return out if isinstance(out, dict) else {}

    def _request(
        self,
        method: str,
        path: str,
        body: Callable[[], Any] | None,
        headers: dict[str, str],
        ok: tuple[int, ...],
        on_retry: Callable[[], None] | None = None,
    ) -> bytes:
        last = "no answer"
        for attempt in range(self._attempts):
            made = body() if body else None
            req = urllib.request.Request(  # noqa: S310
                self.base_url + path,
                data=made,
                method=method,
                headers={**headers, "Authorization": f"Bearer {self._token}"},
            )
            wait = 2.0**attempt
            try:
                with self._opener.open(req, timeout=self._timeout) as resp:
                    raw = resp.read()
                    if resp.status in ok or 200 <= resp.status < 300:
                        return raw
                    raise self._refused(resp.status, raw)
            except urllib.error.HTTPError as e:
                status, raw = e.code, e.read()
                again = status in _BUSY or (status in _FLAKY and method in _REPEATABLE)
                if not again or attempt == self._attempts - 1:
                    raise self._refused(status, raw)
                retry_after = e.headers.get("Retry-After") if e.headers else None
                if retry_after and retry_after.strip().isdigit():
                    wait = min(float(retry_after), 120.0)
                last = f"status {status}"
            except (
                urllib.error.URLError,
                socket.timeout,
                http.client.HTTPException,
                OSError,
            ) as e:
                if method not in _REPEATABLE or attempt == self._attempts - 1:
                    raise DepositError(
                        "Could not reach the repository "
                        f"({type(e).__name__}). Check the connection and try again.",
                        UNAVAILABLE,
                    ) from e
                last = type(e).__name__
            finally:
                if isinstance(made, _Body):
                    made._f.close()
            if on_retry:
                on_retry()
            self._sleep(wait)
        raise DepositError(f"The repository did not answer ({last}).", UNAVAILABLE)

    def _refused(self, status: int, raw: bytes) -> DepositError:
        words = _words(raw)
        if status == 401:
            return DepositError(
                "The repository did not accept the token (HTTP 401). Make a new one.",
                TOKEN,
            )
        if status == 403:
            return DepositError(
                "The token is not allowed to do this (HTTP 403). A token needs the "
                "deposit:write and deposit:actions permissions."
                + (f" ({words})" if words else ""),
                TOKEN,
            )
        if status == 404:
            return DepositError(
                "That deposit is no longer at the repository (HTTP 404).", GONE
            )
        if status in _BUSY or status >= 500:
            return DepositError(
                "The repository is busy or not working right now (HTTP "
                f"{status}{': ' + words if words else ''}). Try again later.",
                UNAVAILABLE,
            )
        return DepositError(
            f"The repository refused this (HTTP {status})"
            + (f": {words}" if words else "."),
            REFUSED,
        )


def _md5(checksum: Any) -> str:
    return str(checksum or "").removeprefix("md5:")


def _words(raw: bytes) -> str:
    """The repository's own explanation of a refusal, in a sentence."""
    try:
        data = json.loads(raw)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    out = [str(data.get("message") or "")]
    for e in data.get("errors") or []:
        if isinstance(e, dict):
            field = e.get("field") or ""
            out += [
                f"{field}: {m}" if field else str(m) for m in _list(e.get("messages"))
            ]
    return "; ".join(x for x in out if x)[:500]


def _list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else [v] if v else []
