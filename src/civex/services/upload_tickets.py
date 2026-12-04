"""Tickets for uploads that go straight to storage (`direct_files`).

The server hands out a target for a staging object (`incoming/<upload id>`)
together with a ticket: what was promised (the upload id, its size, the file's
hash when the uploader knew it, the multipart upload storage began), for which
project, and until when, signed with a key kept with the project. Finishing the
upload needs the ticket back, so an uploader can only ever finish what it was
given, at the size it declared, and nothing it sends is promoted into the
project before the server has checked its size and its hash. The ticket needs
no table: every worker of a host reads the same key from the project's
database."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import uuid
import time
from collections.abc import Callable
from dataclasses import dataclass

from civex.domain.exceptions import ValidationError

# How long after its URLs stop working a ticket still finishes an upload whose
# bytes all arrived in time (the staging object stays until it is swept).
TICKET_GRACE_SECONDS = 24 * 3600
_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class UploadTicket:
    upload_id: str  # 32 hex: names the staging object
    size: int
    sha256: str | None  # None when the uploader hashes while it sends (a browser)
    multipart_id: str | None  # storage's id of the multipart upload, if any
    project: str
    expires: int  # unix time

    def to_dict(self) -> dict[str, object]:
        return {
            "u": self.upload_id,
            "n": self.size,
            "h": self.sha256,
            "m": self.multipart_id,
            "p": self.project,
            "e": self.expires,
        }


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class UploadTickets:
    """Signs and reads tickets with the project's key (`secret`), for the
    project named by `project`. Both are asked for only when needed."""

    def __init__(self, secret: Callable[[], bytes], project: Callable[[], str]) -> None:
        self._secret = secret
        self._project = project

    def project(self) -> str:
        return self._project()

    @staticmethod
    def new_upload_id() -> str:
        return uuid.uuid4().hex

    def sign(
        self,
        upload_id: str,
        size: int,
        sha256: str | None,
        multipart_id: str | None,
        urls_expire: int,
    ) -> str:
        ticket = UploadTicket(
            upload_id=upload_id,
            size=size,
            sha256=sha256,
            multipart_id=multipart_id,
            project=self._project(),
            expires=urls_expire + TICKET_GRACE_SECONDS,
        )
        body = _b64(json.dumps(ticket.to_dict(), separators=(",", ":")).encode())
        return f"{body}.{self._mac(body)}"

    def read(self, ticket: str, now: float | None = None) -> UploadTicket:
        """The ticket's promise, once its signature, project and expiry are
        checked; ValidationError for anything else."""
        body, _, mac = ticket.partition(".")
        if not body or not mac or not hmac.compare_digest(mac, self._mac(body)):
            raise ValidationError("That upload ticket isn't valid here")
        try:
            raw = json.loads(_unb64(body))
            parsed = UploadTicket(
                upload_id=str(raw["u"]),
                size=int(raw["n"]),
                sha256=None if raw["h"] is None else str(raw["h"]),
                multipart_id=None if raw["m"] is None else str(raw["m"]),
                project=str(raw["p"]),
                expires=int(raw["e"]),
            )
        except (ValueError, KeyError, TypeError) as e:
            raise ValidationError("That upload ticket can't be read") from e
        if (
            not _UPLOAD_ID.match(parsed.upload_id)
            or (parsed.sha256 is not None and not _SHA.match(parsed.sha256))
            or parsed.size < 0
        ):
            raise ValidationError("That upload ticket can't be read")
        if parsed.project != self._project():
            raise ValidationError("That upload ticket is for another project")
        if parsed.expires < (time.time() if now is None else now):
            raise ValidationError("That upload has expired: send the file again")
        return parsed

    def _mac(self, body: str) -> str:
        digest = hmac.new(self._secret(), body.encode(), hashlib.sha256).digest()
        return _b64(digest)
