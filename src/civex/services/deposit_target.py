"""What a repository can do for a deposit, said once (`DepositTarget`).

Shaped for Zenodo (a draft, files one at a time, publish) and Figshare (an
article, files in parts after their md5 and size are given, publish): a
target takes the neutral `DepositMetadata`, one file at a time, and tells
the flow where it stands. It holds nothing between calls but the token; what
a retry needs is in `DepositState`, which the caller stores.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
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


# The key under which `set_metadata` leaves in `Draft.extra` what it sent of
# the metadata (the target's own form). The deposit keeps it with the record
# and hands it back with the next edit, so an update can take away what was
# sent before and is no more, and nothing else.
SENT = "sent_metadata"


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
class PartState:
    """Where one further record of a split deposit stands (record 2 on;
    record 1 is the `DepositState` itself)."""

    draft_id: str | None = None
    draft_url: str | None = None
    doi: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    metadata_set: bool = False
    published: bool = False
    published_url: str | None = None

    def draft(self) -> Draft | None:
        if self.draft_id is None:
            return None
        return Draft(self.draft_id, self.draft_url or "", self.doi, dict(self.extra))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PartState:
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in names})


@dataclass
class DepositState:
    """Where a deposit stands, as plain data to store and hand back. A retry
    carries on from it: nothing recorded is made or sent twice.

    A release too large for one record is split across several: the fields
    here are record 1 (whose DOI is the release's), `parts` the others, and
    `layout` which files each record holds (fixed when the deposit starts, so
    a retry sends each file to the record it was meant for)."""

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
    parts: list[PartState] = field(default_factory=list)
    layout: list[list[str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DepositState:
        names = {f.name for f in fields(cls)}
        kept = {k: v for k, v in data.items() if k in names}
        kept["sent"] = {k: SentFile(**v) for k, v in (data.get("sent") or {}).items()}
        kept["parts"] = [PartState.from_dict(p) for p in data.get("parts") or []]
        kept["layout"] = [list(r) for r in data.get("layout") or []]
        return cls(**kept)

    def draft(self) -> Draft | None:
        if self.draft_id is None:
            return None
        return Draft(self.draft_id, self.draft_url or "", self.doi, dict(self.extra))

    @property
    def records(self) -> int:
        """How many records the deposit is split across (1: not split)."""
        return max(1, len(self.layout))

    def part_of(self, key: str) -> int:
        """Which record (from 1) a file of the deposit goes to."""
        for i, keys in enumerate(self.layout):
            if key in keys:
                return i + 1
        return 1

    def holders(self) -> list[Any]:
        """Record 1 (this state) then the further records' states."""
        return [self, *self.parts]

    @property
    def dois(self) -> list[str | None]:
        return [h.doi for h in self.holders()]
