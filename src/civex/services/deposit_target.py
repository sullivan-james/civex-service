"""What a repository can do for a deposit, said once (`DepositTarget`).

Shaped for Zenodo (a draft, files one at a time, publish) and Figshare (an
article, files in parts after their md5 and size are given, publish): a
target takes the neutral `DepositMetadata`, one file at a time, and tells
the flow where it stands. It holds nothing between calls but the token; what
a retry needs is in `DepositState`, which the caller stores.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from civex.domain.deposit import DepositMetadata, TargetLimits
from civex.domain.exceptions import CivexError

# What went wrong, for a host to act on.
TOKEN = "token"  # not accepted, or not allowed to do this
REFUSED = "refused"  # the repository rejected the request (its words in the message)
UNAVAILABLE = "unavailable"  # could not be reached or is busy; try again later
GONE = "gone"  # the draft is no longer there
CHECKSUM = "checksum"  # a file arrived different from what was sent


class DepositError(CivexError):
    """A deposit stopped. The message is plain words for the person; `code` is
    one of the constants above."""

    def __init__(self, message: str, code: str = REFUSED) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Draft:
    """A deposit in progress at the repository. `extra` is the target's own
    (Zenodo: the DOI it reserved, to send back with every update)."""

    id: str
    url: str
    doi: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class UploadFile:
    """One file to send: its name in the deposit, where it is, how big, and
    its md5 and sha256 (read once beforehand, which a target that must know
    the md5 first needs, and every target checks arrival against)."""

    key: str
    path: Path
    size: int
    md5: str
    sha256: str


@dataclass(frozen=True)
class Published:
    doi: str
    url: str


@dataclass(frozen=True)
class Account:
    """Whose token it is (None when the repository does not say)."""

    name: str | None = None


# Told how many more bytes went over the wire; negative when an attempt was
# thrown away and the file starts again.
OnBytes = Callable[[int], None]


class DepositTarget(Protocol):
    name: str
    limits: TargetLimits

    def account(self) -> Account: ...

    def create(self, meta: DepositMetadata) -> Draft: ...

    def reserve_doi(self, draft: Draft) -> Draft: ...

    def state(self, draft: Draft) -> str:
        """`draft`, `published` or `gone`."""
        ...

    def upload(
        self, draft: Draft, file: UploadFile, on_bytes: OnBytes | None = None
    ) -> str:
        """Send one file (or find it already there, complete and the same) and
        return the repository's checksum for it."""
        ...

    def set_metadata(self, draft: Draft, meta: DepositMetadata) -> None: ...

    def publish(self, draft: Draft) -> Published: ...

    def discard(self, draft: Draft) -> None: ...


@dataclass
class SentFile:
    key: str
    size: int
    checksum: str


@dataclass
class DepositState:
    """Where a deposit stands, as plain data to store and hand back. A retry
    carries on from it: nothing recorded is made or sent twice."""

    target: str
    base_url: str
    draft_id: str | None = None
    draft_url: str | None = None
    doi: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    sent: dict[str, SentFile] = field(default_factory=dict)
    metadata_set: bool = False
    published: bool = False
    published_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DepositState:
        sent = {k: SentFile(**v) for k, v in (data.get("sent") or {}).items()}
        return cls(**{**data, "sent": sent})

    def draft(self) -> Draft | None:
        if self.draft_id is None:
            return None
        return Draft(self.draft_id, self.draft_url or "", self.doi, dict(self.extra))
