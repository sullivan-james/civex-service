"""Releases: frozen, citable copies of the data (`civex.domain.release`).

One rule for `/releases` and the app. **A release is
published on a host (a hub), never made on a personal device, and never
synced**: `features.RELEASES` gates the routes and the app's views, the
`RELEASE` permission (implied by `change_structure`) gates making, correcting,
withdrawing and yanking, and sync carries no release entries (protocol 6).

**Files are referenced, never copied.** Making a release writes a small
bundle of its records with `BundleService.export` (no files), adds its
structure and each record's hash, hashes it (the
hash covers every cited file by its sha256, so no file is read), adds
`release.json` and `CITATION.cff`, and keeps it in the object store. The
release then *owns* every file its records cite, and its bundle, through
`file_references.release_id`: one INSERT ... SELECT from the records' own
rows, each pointing at the copy its records point at. So garbage collection
keeps them, "used by" names the release, file moves carry its pointers with
its records' (`domain.placement.moving`), and making a release asks no drive
for anything: the only bytes written are the bundle's.

A release's content never changes. Its citation metadata may be corrected and
it may be withdrawn with a reason (both keep everything), or **yanked**: its
data is given up (it owns nothing any more, and clean-up then removes what
nothing else uses), leaving a tombstone that still answers a citation. Each is
a history entry. A host may hold a release back as it is made
(`publish=False`, e.g. while files it needs arrive): it is frozen all the
same but can't be cited, downloaded or copied, and `discard` removes it
altogether (its name is free again) until it is published; once published
only a yank gives it up. Making, correcting, withdrawing, publishing,
discarding and yanking need `release`.

**Getting the data out** goes through `FileAccessService` reading the
release's frozen records (`release_records.FrozenRecords`): the same path
rule, plan (what is out of reach, by drive), folder of links or copies on a
drive, move onto one drive and (under the zip limit) zip as a live selection.
A folder or zip of them is a BagIt bag (`release_package`).

**What changed since** is the data compared, never history (`compare`):
the bundle's `records.hashes` (each record's hash by field id, written at
creation with `structure.json`) walked beside the live records a page at a
time, each hashed by the same rule, so an undone edit is unchanged, a rename
changes no record and every copy gives the same answer.

Restoring a release is reading its bundle into a new project with
`civex bundle import` (or `POST /bundle/import`): there is no other path.
"""

from __future__ import annotations

import dataclasses
import gc
import shutil
import hashlib
import json
import tempfile
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from civex import __version__
from civex.domain import permissions
from civex.domain import citation as citing
from civex.domain.citation import CITATION_ID, CITATION_KIND
from civex.domain import release as rules
from civex.domain import release_views
from civex.domain.crosswalk import bagit
from civex.domain.crosswalk.datacite import DATACITE
from civex.domain.deposit import (
    CODE_UNREAD,
    SCAN_BYTES,
    code_listing,
    left_out_code,
    member_entry,
    public_copy,
    public_members,
    write_members,
)
from civex.domain.release import ReleaseScope
from civex.domain.release_rules import fit_advice
from civex.domain import bundle as spec
from civex.domain.bundle import EXTENSION, ExportOptions
from civex.domain.dtos import ReleaseCaptureDTO, ReleaseDTO
from civex.domain.exceptions import (
    AlreadyExistsError,
    CodeReviewNeeded,
    NotAllowedError,
    NotFoundError,
    ReleaseHeldBackError,
    ReleasePublishedError,
    ValidationError,
)
from civex.domain.file_access import FilePlan, FileSelection
from civex.domain.permissions import EVERYTHING, Permissions
from civex.domain.transfers import KIND_FILES, MAX_TRANSFER_FILES, TransferSpec
from civex.repositories.protocols import (
    AuditRepository,
    FileReferenceRepository,
    ObjectStore,
    ReleaseRepository,
)
from civex.services import release_package as package
from civex.services.bundle_service import BundleService
from civex.services.progress import Progress
from civex.services.release_capture import CapturedCollection, CapturedRecords
from civex.services.release_capture import to_dto as capture_to_dto
from civex.services.release_estimate import DEFAULT_SAMPLE, ReleaseEstimate
from civex.services.release_estimate import estimate as estimate_release

# The RecordQuery fields a release's scope may hold (`sort` is not a scope).
# What a folder of a release's files carries beside them.
BAG_MANIFEST = bagit.MANIFEST
# Refused while this copy has changes its authority hasn't got.
_UNSENT = (
    "This computer has {n} change{s} the server hasn't got yet: sync first, so "
    "the release is taken at a point every copy of the project shares"
)


def scope_options(scope: ReleaseScope, include_workflows: bool) -> ExportOptions:
    return ExportOptions(
        include_records=True,
        include_files=False,
        include_workflows=include_workflows,
        collections=scope.collections,
        query=scope.query,
        record_ids=scope.records,
        below=scope.below,
        rules=scope.rules,
    )


@dataclass
class ReleasePlan:
    """What a release of a scope would hold, from the catalog (no drive is
    asked): records per collection, the files they cite by the drive each
    record's copy is on (informational: a release needs no drive to be made),
    and the history position it would be taken at."""

    records: int = 0
    collections: dict[str, int] = field(default_factory=dict)
    schemas: int = 0
    files: int = 0
    file_bytes: int = 0
    by_drive: list[dict[str, Any]] = field(default_factory=list)
    workflows: int = 0
    feed_seq: int | None = None
    local_seq: int = 0
    unsent: int = 0
    # With rules (`release_rules`): what they leave out, by kind of file and by
    # why; what stays, by kind of file; and, when a repository's limits were
    # given, whether it fits and what to leave out if it does not.
    omitted_files: int = 0
    omitted_bytes: int = 0
    omitted_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    omitted_by_reason: dict[str, int] = field(default_factory=dict)
    kept_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    fit: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class VerifyResult:
    """Whether a release still holds what it was made with: its records'
    hash, and whether every file it cites is recorded here (and, deep, that
    each copy's bytes still hash to its name)."""

    name: str
    matches: bool
    expected: str
    actual: str | None
    # The bundle's own bytes match the hash it is kept under.
    bundle_intact: bool
    files: int = 0
    # Cited files with no copy recorded on this computer.
    files_not_here: int = 0
    # Cited files whose copies here were never read back against their hash.
    files_unchecked: int = 0
    # Deep only: files read back, and those whose bytes didn't match.
    files_read: int = 0
    files_bad: list[str] = field(default_factory=list)
    deep: bool = False
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class YankPlan:
    """What yanking a release gives up: how many of its files (and bytes) are
    used by nothing else, so clean-up would remove them (counted by the
    clean-up's own rule, `copies_in_use`), and how many stay for their other
    users."""

    name: str
    files: int = 0
    unused_files: int = 0
    unused_bytes: int = 0
    kept_files: int = 0

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


#: Above this many records a comparison is a job with its progress in the
#: status bar (`ReleaseResponse.compare_in_background`); below it, inline.
COMPARE_INLINE_MAX = 20_000
#: Records compared per query.
COMPARE_PAGE = 1000
#: Kinds of difference a comparison names records for.
COMPARE_KINDS = ("added", "changed", "removed")


@dataclass
class CollectionComparison:
    collection_id: str
    # Its name now (or as it was, when it is gone).
    collection: str | None
    added: int = 0
    changed: int = 0
    removed: int = 0
    in_scope: bool = True

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Comparison:
    """A release compared with the data now, record by record: three
    disjoint counts (added: in its scope now and not in it; changed: in both,
    its values or place differ; removed: in it, not live now, deleted or
    purged), per collection, and the schemas and fields added, removed or
    changed since. Worked out from the data, never history, so every copy
    gives the same answer."""

    name: str
    records: int = 0
    unchanged: int = 0
    added: int = 0
    changed: int = 0
    removed: int = 0
    collections: list[CollectionComparison] = field(default_factory=list)
    structure: list[dict[str, Any]] = field(default_factory=list)
    # The history position it was worked out at: reused while nothing changed.
    at: int = 0
    # The records each kind means, (id, collection id) in id order.
    ids: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = {k: v for k, v in dataclasses.asdict(self).items() if k != "ids"}
        out["collections"] = [c.to_dict() for c in self.collections]
        return out


#: Comparisons worked out, per (database, release id): (position, result).
_COMPARED: dict[tuple[str, str], Comparison] = {}


class _Undo(Exception):
    """Rolls back the savepoint a yank's plan is counted in."""


Locate = Callable[[dict[str, str | None]], Callable[[str], dict[str, Any]]]


class ReleaseService:
    def __init__(
        self,
        repo: ReleaseRepository,
        bundles: BundleService,
        store: ObjectStore,
        audit_repo: AuditRepository | None = None,
        permissions: Permissions = EVERYTHING,
        actor: str | None = None,
        collections: Callable[[], dict[uuid.UUID, str]] | None = None,
        refs: FileReferenceRepository | None = None,
        captures: Any = None,
    ) -> None:
        self._repo = repo
        # Captures (`LocalReleaseCaptureRepository`): what a release asked for
        # now will hold, copied as it is, for `create(capture=...)` later.
        self._captures = captures
        self._bundles = bundles
        self._store = store
        self._audit = audit_repo
        self._permissions = permissions
        self._actor = actor
        self._refs = refs
        # Live collections by id, for naming what changed since.
        self._collections = collections or (lambda: {})
        # Where history is on the authority, and how many changes here it
        # hasn't got: (feed number or None, unsent). Injected from sync.
        self.position: Callable[[], tuple[int | None, int]] = lambda: (None, 0)
        # Fetch a file from the authority (a bundle made on another copy).
        self.fetch: Callable[[str], bool] | None = None
        # Whether this copy keeps everyone's files (it serves devices, or
        # syncs with nobody). Injected from sync.
        self.keeps_files: Callable[[], bool] = lambda: True
        # FileAccessService, to lay a release's files out; and where a file is
        # for an owner that isn't a record (`RecordService.locate_pointed`).
        self.files: Any = None
        self.locate: Locate | None = None
        # Where its records are copied while laid out (`file_access`,
        # `frozen`): a folder on real disk. None: the temporary folder.
        self.scratch: Path | None = None
        # How many bytes of release views may be cached under `scratch`, all
        # releases together (a host sets it): the least recently used go.
        self.views_budget: int = package.DEFAULT_BUDGET
        # A SAVEPOINT (`AppContext.all_or_nothing`), to count a yank's effect
        # by doing it and taking it back.
        self.savepoint: Callable[[], Any] | None = None
        # Read back exactly these files' copies (`ObjectStore.verify`).
        self.read_back: Callable[..., list[str]] | None = None
        # The project's schemas and collections now, as `rules.structure_of`.
        self.structure: Callable[[], dict[str, Any]] = lambda: {
            "schemas": [],
            "collections": [],
        }
        # The records the explorer's list is about, by id (for names).
        self.records_by_id: Callable[[list[str]], list[Any]] | None = None
        # A query's records for an estimate: (how many, the first n as
        # stored). Injected from the record service.
        self.query_sample: Callable[[Any, int], tuple[int, list[Any]]] | None = None
        # A context of its own on one snapshot of the database
        # (`build_context(snapshot=True)`), where a capture is taken.
        self.snapshot: Callable[[], Any] | None = None
        # Ends the caller's transaction (`capture` reads the feed position
        # on it, which may number waiting entries: a write that must not be
        # held while the capture runs).
        self.commit: Callable[[], None] = lambda: None
        # Each of these kinds as a capture keeps it for naming its records
        # (`release_capture.shape_of`), by schema id.
        self.shapes: Callable[[list[uuid.UUID]], dict[str, Any]] = lambda ids: {}

    # -- reading ---------------------------------------------------------------

    def list_all(self) -> list[ReleaseDTO]:
        self._permissions.require_somewhere(permissions.READ)
        found = self._repo.list_all()
        if self._permissions.can_somewhere(permissions.RELEASE):
            return found
        return [r for r in found if r.published_at is not None]

    def purge_views(self) -> None:
        """Remove every cached view of this project's releases: a host calls
        it before deleting a project (its cache is not in the project)."""
        package.purge(self.scratch, (str(r.id) for r in self._repo.list_all()))

    def _project_id(self) -> str | None:
        """This project's id, as its bundles carry it."""
        found = self._bundles.project_id
        return str(found()) if found is not None else None

    def get(self, name: str) -> ReleaseDTO:
        """A release by its name, its id, or the start of its id."""
        self._permissions.require_somewhere(permissions.READ)
        found = self._repo.get_by_name(name) or self._repo.get_by_prefix(name)
        if found is None or (
            found.published_at is None
            and not self._permissions.can_somewhere(permissions.RELEASE)
        ):  # a held-back release is the host's business: others never see it
            raise NotFoundError(f"Release '{name}' not found")
        return found

    def plan(
        self,
        scope: ReleaseScope | None = None,
        include_workflows: bool = False,
        max_bytes: int | None = None,
        max_file_bytes: int | None = None,
        check_fit: bool = False,
    ) -> ReleasePlan:
        """What a release of `scope` would hold (the bundle's own walk, so the
        count can't disagree with the release), from the catalog."""
        self._permissions.require_somewhere(permissions.READ)
        scope = scope or ReleaseScope()
        counted = self._bundles.plan_export(scope_options(scope, include_workflows))
        collections, ids = self._owners(scope)
        names = self._collections()
        per = self._repo.records_per_collection(collections, ids)
        feed, unsent = self.position()
        return ReleasePlan(
            records=counted.records,
            collections={
                names.get(cid, str(cid)): n for cid, n in sorted(per.items(), key=str)
            },
            schemas=counted.schemas,
            files=counted.files,
            file_bytes=counted.file_bytes,
            by_drive=[
                {"volume": v, "files": n, "bytes": b}
                for v, n, b in self._repo.cited_by_drive(collections, ids)
            ],
            workflows=counted.workflows,
            feed_seq=feed,
            local_seq=self._repo.history_position(),
            unsent=unsent,
            omitted_files=counted.omitted_files,
            omitted_bytes=counted.omitted_bytes,
            omitted_by_kind=counted.omitted_by_kind,
            omitted_by_reason=counted.omitted_by_reason,
            kept_by_kind=counted.kept_by_kind,
            fit=fit_advice(
                counted.kept_by_kind, counted.largest_file, max_bytes, max_file_bytes
            )
            if check_fit
            else None,
        )

    def estimate(
        self,
        scope: ReleaseScope | None = None,
        sample: int = DEFAULT_SAMPLE,
        max_bytes: int | None = None,
        max_file_bytes: int | None = None,
        check_fit: bool = False,
        seed: int | None = None,
    ) -> ReleaseEstimate:
        """About what a release of `scope` would hold, from a sample of
        `sample` records (`release_estimate`): fast at any size, for choosing.
        Counts and sizes per kind of file and per file field, kept and left
        out. Exact when the scope has no more records than the sample;
        publishing always uses the exact `plan`."""
        self._permissions.require_somewhere(permissions.READ)
        return estimate_release(
            scope or ReleaseScope(),
            sample=sample,
            perms=self._permissions,
            collections=self._collections,
            structure=self.structure,
            repo=self._repo,
            query_sample=self.query_sample,
            max_bytes=max_bytes,
            max_file_bytes=max_file_bytes,
            check_fit=check_fit,
            seed=seed,
        )

    def cite(self, name: str, form: str = "text") -> str:
        """How to cite a release: `text`, `bibtex` or `cff`."""
        release = self.get(name)
        self.require_published(release)
        return rules.citation(self.facts(release), form)

    def facts(
        self, r: ReleaseDTO, structure: dict[str, Any] | None = None
    ) -> rules.CitationFacts:
        """What the release says about itself is made from (`structure`, the
        release's kinds and fields, for the data dictionary: kept as the
        release publishes it, so with descriptions only when it gives them)."""

        def day(v: datetime | None) -> str | None:
            return v.date().isoformat() if v else None

        return rules.CitationFacts(
            name=r.name,
            citation=r.cited,
            year=str(r.created_at.year),
            date=r.created_at.date().isoformat(),
            content_hash=r.content_hash,
            doi=r.doi,
            published=day(r.published_at),
            withdrawn=day(r.withdrawn_at or r.yanked_at),
            project_id=self._project_id(),
            counts=dict(r.counts),
            bundle_size=r.bundle_size,
            structure=(
                None
                if structure is None
                else rules.public_structure(structure, r.descriptions)
            ),
        )

    def preview(self, values: dict[str, Any], name: str, form: str = "text") -> str:
        """How a release with these words would be cited, before it is made:
        the project's citation with the title, description and DOI given
        (its content hash isn't known yet, so it shows as `sha256:…`)."""
        self._permissions.require_somewhere(permissions.READ)
        given: dict[str, Any] = {
            k: values.get(k) for k in ("title", "description", "doi") if k in values
        }
        meta = rules.check_metadata(given)
        whole = self.project_citation()
        whole.title = meta.get("title") or whole.title or "Untitled"
        if "description" in meta:
            whole.description = meta["description"]
        now = datetime.now(timezone.utc)
        return rules.citation(
            rules.CitationFacts(
                name=name or "v1",
                citation=whole,
                year=str(now.year),
                date=now.date().isoformat(),
                content_hash=rules.HASH_PREFIX + "…",
                doi=meta.get("doi"),
            ),
            form,
        )

    # -- the project's citation ------------------------------------------------

    def project_citation(self) -> citing.Citation:
        """The project's citation: what each release made from now on
        freezes a copy of."""
        self._permissions.require_somewhere(permissions.READ)
        return citing.Citation.from_dict(self._repo.project_citation())

    def update_project_citation(self, values: dict[str, Any]) -> citing.Citation:
        """Change the parts of the project's citation given in `values`
        (`citation.check_citation`); releases already made keep theirs. In
        history as `citation`, which is never synced."""
        self._permissions.require(permissions.RELEASE)
        stored = self._repo.project_citation()
        saved = self._repo.project_citation_saved()
        before = citing.Citation.from_dict(stored)
        after = citing.check_citation(values, base=before)
        if after == before and stored:
            return after
        self._repo.save_project_citation(
            after.to_dict(), self._actor, datetime.now(timezone.utc)
        )
        if self._audit is not None:
            if stored and not saved:
                # Started by the upgrade, with no history yet: history begins
                # with what it held, so every update has a create before it.
                self._audit.log_change(
                    "create", CITATION_KIND, CITATION_ID, None, before.to_dict()
                )
            self._audit.log_change(
                "update" if stored else "create",
                CITATION_KIND,
                CITATION_ID,
                before.to_dict() if stored else None,
                after.to_dict(),
            )
        return after

    # -- making ----------------------------------------------------------------

    def capture(self, scope: ReleaseScope | None = None) -> ReleaseCaptureDTO:
        """Take what a release of `scope` would hold, as it is now, so a
        release made from it later (`create(capture=id)`) is the data as it
        was at this moment however much changes meanwhile: the records (each
        copied as stored, in the database: none is loaded), the kinds,
        collections and field names, all read on one snapshot of the
        database. A host calls it when a release is asked for and makes the
        release whenever it gets to it. It is a transaction of its own,
        committed before this returns; what it holds stays until the release
        is made from it or it is discarded (`discard_capture`). The caller's
        own transaction is committed first (reading where the feed is may
        number waiting entries). Needs
        `release` and the right to read every collection (it copies records
        the way the database holds them, not the way a limited reader sees
        them)."""
        self._permissions.require(permissions.RELEASE)
        if not self._permissions.read_scope().unrestricted:
            raise NotAllowedError(
                "Taking a release needs the right to read every collection"
            )
        if self.snapshot is None or self._captures is None:
            raise ValidationError("This project can't take a release's capture")
        scope = scope or ReleaseScope()
        # Where the feed is, read here and not in the snapshot: on a project
        # that serves sync, reading it numbers waiting entries (a write the
        # snapshot's isolation would refuse beside a concurrent push). It
        # is said of the release, not used to choose what it holds.
        feed_seq, unsent = self.position()
        if unsent:
            raise ValidationError(
                _UNSENT.format(n=unsent, s="s" if unsent != 1 else "")
            )
        self.commit()
        with self.snapshot() as snap:
            with snap.unlimited():
                return snap.release_svc._capture_here(scope, feed_seq)

    def _capture_here(
        self, scope: ReleaseScope, feed_seq: int | None
    ) -> ReleaseCaptureDTO:
        """`capture`, on the snapshot's own context (see `capture`). Only its
        own rows are written here."""
        self._captures.hold_tables()
        # The row first: on SQLite, writing begins the one transaction every
        # read below is then part of.
        capture_id = self._captures.create(
            created_by=self._actor,
            scope=scope.to_dict(),
            structure={},
            schemas=[],
            collections=[],
            shapes={},
        )
        schemas, collections = self._bundles.copy_selection(
            scope_options(scope, include_workflows=False), self._captures, capture_id
        )
        self._captures.copy_files(capture_id)
        shapes = self.shapes(self._captures.schema_ids(capture_id))
        if any(shape.get("id_to_name") is None for shape in shapes.values()):
            raise ValidationError(
                "A record this release needs (one above those chosen) is of a "
                "kind that has been deleted: restore it, or leave that record out"
            )
        self._captures.update(
            capture_id,
            records=self._captures.count(capture_id),
            local_seq=self._repo.history_position(),
            feed_seq=feed_seq,
            structure=self.structure(),
            schemas=schemas,
            collections=[CapturedCollection.of(d).to_dict() for d in collections],
            shapes=shapes,
        )
        return capture_to_dto(self._captures.get(capture_id))

    def get_capture(self, capture_id: str | uuid.UUID) -> ReleaseCaptureDTO:
        """A capture not yet made into a release (`capture`)."""
        self._permissions.require(permissions.RELEASE)
        return capture_to_dto(self._capture_row(capture_id))

    def discard_capture(self, capture_id: str | uuid.UUID) -> None:
        """Give up a capture no release will be made from (the request was
        cancelled or failed): what it holds is freed."""
        self._permissions.require(permissions.RELEASE)
        if self._captures is None or not self._captures.delete(
            self._capture_row(capture_id).id
        ):
            raise NotFoundError("That capture is gone")

    def discard_captures(self, before: datetime) -> int:
        """Give up every capture taken before `before` (abandoned: a host calls
        this on its own schedule). Returns how many."""
        self._permissions.require(permissions.RELEASE)
        if self._captures is None:
            return 0
        gone = 0
        for capture_id in self._captures.ids_before(before):
            gone += int(self._captures.delete(capture_id))
        return gone

    def _capture_row(self, capture_id: str | uuid.UUID, lock: bool = False) -> Any:
        try:
            wanted = (
                capture_id
                if isinstance(capture_id, uuid.UUID)
                else uuid.UUID(str(capture_id))
            )
        except ValueError:
            raise NotFoundError("That capture is gone") from None
        row = (
            self._captures.get(wanted, lock=lock)
            if self._captures is not None
            else None
        )
        if row is None:
            raise NotFoundError(
                "That capture is gone (already made into a release, or discarded)"
            )
        return row

    def create(
        self,
        name: str,
        title: str | None = None,
        scope: ReleaseScope | None = None,
        description: str | None = None,
        doi: str | None = None,
        include_workflows: bool = False,
        progress: Progress | None = None,
        publish: bool = True,
        capture: str | uuid.UUID | None = None,
        views: list[str] | None = None,
        descriptions: bool = True,
    ) -> ReleaseDTO:
        """Freeze `scope` as a release named `name`: write the bundle of its
        records, hash it, keep it in the object store, record the manifest and
        own the files the records cite. No drive is asked for a file. With
        `publish=False` it is held back (not citable, downloadable or
        copyable) until `publish`, and can be `discard`ed meanwhile.

        With `capture` (`capture`'s id) the release is made from that capture
        alone: its scope, records, kinds and collections as they were when it
        was taken, which is also the release's date. No scope is given then,
        and code can't be included (it is not part of a capture). The capture
        is used up by the release; if making it fails, it stays for another
        try.

        Who made the data, its licence and the rest are the project's
        citation (`project_citation`), frozen into the release now; its
        title and description are the citation's unless given here. It
        offers `views` (`domain.release_views`; the default set when None),
        with kinds' and fields' descriptions unless `descriptions` is off."""
        self._permissions.require(permissions.RELEASE)
        name = rules.check_name(name)
        cited = citing.Citation.from_dict(self._repo.project_citation())
        meta = rules.check_metadata(
            {
                "title": title or cited.title,
                "description": cited.description
                if description is None
                else description,
                "doi": doi,
                "views": list(release_views.DEFAULT) if views is None else views,
                "descriptions": descriptions,
            }
        )
        if self._repo.get_by_name(name) is not None:
            raise AlreadyExistsError(f"A release named '{name}' already exists")
        taken = None
        source: CapturedRecords | None = None
        if capture is not None:
            if scope is not None:
                raise ValidationError(
                    "A release made from a capture covers what the capture took: "
                    "give no scope"
                )
            if include_workflows:
                raise ValidationError(
                    "A release made from a capture can't include code: it is not "
                    "part of what was taken"
                )
            # Packaged as the database held it, so whoever makes it must be
            # able to read all of it (as whoever took it had to).
            if not self._permissions.read_scope().unrestricted:
                raise NotAllowedError(
                    "Making a release needs the right to read every collection"
                )
            # Held until this release is made: a discard, or another release
            # made from the same capture, waits and then finds it gone.
            taken = self._capture_row(capture, lock=True)
            if self._captures.count(taken.id) != taken.records:
                raise ValidationError(
                    "What was taken for this release is no longer all there: ask "
                    "for the release again"
                )
            scope = ReleaseScope.from_dict(taken.scope)
            source = CapturedRecords(self._captures, taken)
            feed_seq, local_seq = taken.feed_seq, taken.local_seq
            now = taken.created_at.replace(microsecond=0)
        else:
            scope = scope or ReleaseScope()
            feed_seq, unsent = self.position()
            if unsent:
                raise ValidationError(
                    _UNSENT.format(n=unsent, s="s" if unsent != 1 else "")
                )
            collections, _ = self._owners(scope, walk=False)
            local_seq = self._repo.history_position()
            now = datetime.now(timezone.utc).replace(microsecond=0)
        with tempfile.TemporaryDirectory(prefix="civex-release-") as tmp:
            path = Path(tmp) / self.file_name_for(name)
            plan = self._bundles.export(
                path, scope_options(scope, include_workflows), progress, source=source
            )
            written = self._bundles.written_ids
            if taken is not None and plan.records != taken.records:
                raise ValidationError(
                    "What was taken for this release is no longer all there: ask "
                    "for the release again"
                )
            structure = self.structure() if taken is None else dict(taken.structure)
            if scope.rules is not None:
                structure = scope.rules.filter_structure(structure)
            with zipfile.ZipFile(path, "a") as zf:
                zf.writestr(rules.STRUCTURE_JSON, json.dumps(structure, indent=1))
            with zipfile.ZipFile(path) as zf:
                lines, _, unread = rules.line_hashes(zf, structure)
            if unread:
                raise ValidationError(unread[0])
            with zipfile.ZipFile(path, "a") as zf:
                zf.writestr(rules.RECORD_HASHES, rules.hashes_text(lines))
            with zipfile.ZipFile(path) as zf:
                hashed = rules.hash_bundle(zf)
                code = code_listing(zf)
            counts = {
                "schemas": plan.schemas,
                "collections": list(plan.collections),
                "records": plan.records,
                "files": len(hashed.cited),
                "file_bytes": plan.file_bytes,
                "workflows": plan.workflows,
            }
            if scope.rules is not None:
                counts["omitted"] = {
                    "files": plan.omitted_files,
                    "bytes": plan.omitted_bytes,
                    "kinds": {
                        k or "no extension": v["files"]
                        for k, v in sorted(plan.omitted_by_kind.items())
                    },
                    "reasons": dict(plan.omitted_by_reason),
                    "fields": list(scope.rules.leave_out_fields),
                }
            draft = ReleaseDTO(
                id=uuid.uuid4(),
                name=name,
                title=meta["title"],
                description=meta.get("description"),
                citation=citing.Citation.from_dict(cited.frozen()),
                doi=meta.get("doi"),
                views=meta["views"],
                descriptions=meta["descriptions"],
                scope=scope.to_dict(),
                content_hash=hashed.content_hash,
                bundle_sha256="",
                bundle_size=0,
                counts=counts,
                local_seq=local_seq,
                feed_seq=feed_seq,
                civex_version=__version__,
                created_at=now,
                created_by=self._actor,
                # When it became citable: now, even for a release dated
                # when its capture was taken. Held back while its code
                # waits to be looked at (`confirm_code`).
                published_at=(
                    datetime.now(timezone.utc).replace(microsecond=0)
                    if publish and code is None
                    else None
                ),
                code=code,
            )
            with zipfile.ZipFile(path, "a") as zf:
                zf.writestr(
                    rules.RELEASE_JSON,
                    json.dumps(_manifest(draft, self._project_id()), indent=1),
                )
                facts = self.facts(draft, structure)
                zf.writestr(rules.CITATION_CFF, rules.citation_cff(facts))
                for member, text in _metadata_records(facts).items():
                    zf.writestr(member, text)
            ref = self._store.put_path(path, original_filename=path.name)
        made = self._repo.create(
            **{
                f.name: getattr(draft, f.name)
                for f in dataclasses.fields(draft)
                if f.name not in ("bundle_sha256", "bundle_size")
            }
            | {"bundle_sha256": ref.sha256, "bundle_size": ref.size}
        )
        if taken is not None:
            # What the records cited when taken, by content: the live records'
            # own rows may cite other files by now.
            self._repo.own(made.id, sorted(set(hashed.cited) | {ref.sha256}))
            self._repo.mark_indexed(made.id)
            self._captures.delete(taken.id)
        else:
            ids = list(written) if written is not None else None
            self._repo.own_cited(made.id, collections if ids is None else None, ids)
            self._repo.own(made.id, [ref.sha256])
            if self._repo.owned(made.id) < len(set(hashed.cited) | {ref.sha256}):
                # The catalog has drifted from the records (`civex store
                # rebuild-refs` mends it): own what the records say, by content.
                self._repo.own(made.id, hashed.cited)
        self._log("create", None, made)
        return made

    @staticmethod
    def file_name_for(name: str) -> str:
        return f"release-{name}{EXTENSION}"

    # -- after it is made ------------------------------------------------------

    def correct(self, name: str, **values: Any) -> ReleaseDTO:
        """Correct a release's citation metadata: its title, description and
        DOI, and its frozen copy of the project's citation (`citation`: the
        parts given change, as `citation.check_citation` checks them; never
        its title or description, which are the release's own). The
        project's citation is not touched. Its content never changes; the
        correction is in history."""
        self._permissions.require(permissions.RELEASE)
        release = self.get(name)
        self._not_yanked(release)
        unknown = set(values) - set(rules.METADATA_FIELDS)
        if unknown:
            raise ValidationError(
                f"Only a release's {', '.join(rules.METADATA_FIELDS)} can be "
                f"corrected, not {', '.join(sorted(unknown))}"
            )
        checked = rules.check_metadata(values)
        if values.get("citation") is not None:
            parts = values["citation"]
            if not isinstance(parts, dict) or {"title", "description"} & set(parts):
                raise ValidationError(
                    "A release's citation is corrected without its title or "
                    "description (those are the release's own)"
                )
            checked["citation"] = citing.check_citation(parts, base=release.citation)
        changes = {k: v for k, v in checked.items() if getattr(release, k) != v}
        if not changes:
            return release
        after = self._repo.update(
            release.id, **changes, updated_at=datetime.now(timezone.utc)
        )
        self._log("update", release, after)
        return after

    def withdraw(self, name: str, reason: str) -> ReleaseDTO:
        """Mark a release withdrawn, saying why. It keeps its data (a paper
        that cited it can still be checked), and it says it was withdrawn
        wherever it is shown. To give the data up, yank it."""
        self._permissions.require(permissions.RELEASE)
        release = self.get(name)
        self._not_held_back(release)
        text = _reason(reason, "withdrawn")
        if release.withdrawn_at is not None:
            raise ValidationError(f"Release '{release.name}' is already withdrawn")
        now = datetime.now(timezone.utc)
        after = self._repo.update(
            release.id,
            withdrawn_at=now,
            withdrawn_by=self._actor,
            withdrawn_reason=text,
            updated_at=now,
        )
        self._log("update", release, after)
        return after

    def publish(self, name: str) -> ReleaseDTO:
        """Make a held-back release available (to cite, download, copy). Against
        a `discard` of it one wins and the other fails cleanly (each is one
        conditional statement, so it holds on any database). Publishing
        twice is refused."""
        self._permissions.require(permissions.RELEASE)
        release = self.get(name)
        self.require_code_looked_at(release)
        now = datetime.now(timezone.utc)
        if not self._repo.mark_published(release.id, now):
            # Not held back any more (published, or discarded meanwhile).
            current = self._repo.get(release.id)
            if current is None:
                raise NotFoundError(f"Release '{name}' not found")
            raise ValidationError(f"Release '{release.name}' is already published")
        after = self._repo.update(release.id, updated_at=now)
        self._log("update", release, after)
        return after

    def discard(self, name: str) -> None:
        """Remove a release that was never published, as if it had not been
        made: its name is free again, it stops owning its files and its bundle
        (clean-up removes what nothing else uses) and a history entry says it
        was discarded. Refused (`ReleasePublishedError`, 409) once it has been
        published, or if it is withdrawn or yanked: a published release stays
        as a record; yank it to give its data up. A release not published
        can't have been cited, downloaded or copied."""
        self._permissions.require(permissions.RELEASE)
        release = self.get(name)
        if not self._repo.delete_held_back(release.id):
            # Published, withdrawn or yanked since we looked (or discarded).
            now = self._repo.get(release.id)
            if now is None:
                raise NotFoundError(f"Release '{name}' not found")
            raise ReleasePublishedError(
                f"Release '{release.name}' is "
                + (
                    "yanked"
                    if now.yanked_at
                    else "withdrawn"
                    if now.withdrawn_at
                    else "published"
                )
                + ", so it stays as a record: yank it to give its data up"
            )
        self._repo.disown(release.id)
        if self._audit is not None:
            self._audit.log_change(
                "delete", "release", release.id, release.to_dict(), None
            )
        package.forget(self.scratch, str(release.id))

    def plan_yank(self, name: str) -> YankPlan:
        """What yanking would give up, counted by the clean-up's own rule
        (`copies_in_use`) on the release's copies before and after it stops
        owning them, inside a savepoint that is then rolled back. From the
        catalog: no drive is read."""
        release = self.get(name)
        plan = YankPlan(release.name)
        if release.yanked_at is not None or self._refs is None:
            return plan
        if self.savepoint is None:
            raise ValidationError("Yanking needs the project's database")
        refs = self._refs
        try:
            with self.savepoint():
                pages: list[list[str]] = []
                after = ""
                while page := self._repo.owned_shas(release.id, after):
                    pages.append(page)
                    after = page[-1]
                copies: dict[str, list[tuple[str, int]]] = {}
                before: set[tuple[str, str]] = set()
                for page in pages:
                    found = self._store.copies(page)
                    copies.update(found)
                    before |= refs.copies_in_use(
                        (sha, v) for sha, rows in found.items() for v, _ in rows
                    )
                self._repo.disown(release.id)
                for page in pages:
                    now = refs.copies_in_use(
                        (sha, v) for sha in page for v, _ in copies.get(sha, [])
                    )
                    for sha in page:
                        plan.files += 1
                        used = [
                            (v, size)
                            for v, size in copies.get(sha, [])
                            if (sha, v) in before
                        ]
                        freed = [size for v, size in used if (sha, v) not in now]
                        plan.unused_bytes += sum(freed)
                        if used and len(freed) == len(used):
                            plan.unused_files += 1
                        else:
                            plan.kept_files += 1
                raise _Undo()
        except _Undo:
            pass
        return plan

    def yank(self, name: str, reason: str) -> ReleaseDTO:
        """Give a release's data up for good: it stops owning its files and
        its bundle, so clean-up removes whatever nothing else uses. What stays
        is a tombstone (name, hash, title, citation, who yanked it, when and
        why) so a citation still finds it. It is withdrawn too. Can't be
        undone."""
        self._permissions.require(permissions.RELEASE)
        release = self.get(name)
        self._not_yanked(release)
        self._not_held_back(release)
        text = _reason(reason, "yanked")
        now = datetime.now(timezone.utc)
        self._repo.disown(release.id)
        after = self._repo.update(
            release.id,
            yanked_at=now,
            yanked_by=self._actor,
            yanked_reason=text,
            withdrawn_at=release.withdrawn_at or now,
            withdrawn_by=release.withdrawn_by or self._actor,
            withdrawn_reason=release.withdrawn_reason or text,
            updated_at=now,
        )
        self._log("update", release, after)
        package.forget(self.scratch, str(release.id))
        return after

    def verify(
        self, name: str, deep: bool = False, progress: Progress | None = None
    ) -> VerifyResult:
        """Whether the release still holds what it was made with: its bundle
        read back and its content hash recomputed (no file is read: the hash
        covers files by their sha256), and every file it cites recorded in
        the inventory here. `deep` also reads every cited file here back
        against its hash (`ObjectStore.verify` over exactly them): a long job
        for a large release, reported through `progress`."""
        release = self.get(name)
        if release.yanked_at is not None:
            return VerifyResult(
                release.name,
                False,
                release.content_hash,
                None,
                False,
                problems=[
                    f"It was yanked on {release.yanked_at.date().isoformat()}: "
                    "its data has been given up"
                ],
            )
        try:
            with self._bundle(release) as f:
                digest = hashlib.sha256()
                while chunk := f.read(1024 * 1024):
                    digest.update(chunk)
                intact = digest.hexdigest() == release.bundle_sha256
                f.seek(0)
                with zipfile.ZipFile(f) as zf:
                    hashed = rules.hash_bundle(zf)
        except (FileNotFoundError, zipfile.BadZipFile) as e:
            return VerifyResult(
                release.name,
                False,
                release.content_hash,
                None,
                False,
                problems=[_unreadable(e)],
            )
        out = VerifyResult(
            release.name,
            False,
            release.content_hash,
            hashed.content_hash,
            intact,
            files=len(hashed.cited),
            deep=deep,
            problems=list(hashed.problems),
        )
        if not intact:
            out.problems.append(
                "The bundle's bytes do not match the hash it is kept under"
            )
        if hashed.content_hash != release.content_hash:
            out.problems.append("Its contents hash differently from when it was made")
        missing, unchecked = self._repo.inventory_state(hashed.cited)
        out.files_not_here = len(missing)
        out.files_unchecked = len(unchecked)
        if missing:
            if not self.keeps_files():
                out.notes.append(
                    f"{len(missing)} of its files are not on this computer: the "
                    "server keeps them"
                )
            else:
                out.problems.append(
                    f"{len(missing)} of its files are recorded on no drive here"
                )
        if deep and self.read_back is not None:
            here = [s for s in hashed.cited if s not in missing]
            if progress:
                progress.phase(f"Reading back {len(here)} files", len(here))
            out.files_bad = self.read_back(here, progress.advance if progress else None)
            out.files_read = len(here)
            out.files_unchecked = 0
            if out.files_bad:
                out.problems.append(
                    f"{len(out.files_bad)} of its files no longer match their hash "
                    "(the bad copies were removed)"
                )
        out.matches = not out.problems
        return out

    def release_structure(self, name: str) -> dict[str, Any]:
        """The kinds and fields a release holds (its `structure.json`), `{}`
        when its bundle has none."""
        with self.open_bundle(name) as (_, f):
            with zipfile.ZipFile(f) as zf:
                if rules.STRUCTURE_JSON in zf.namelist():
                    return dict(json.loads(zf.read(rules.STRUCTURE_JSON)))
        return {}

    @contextmanager
    def open_bundle(self, name: str) -> Iterator[tuple[ReleaseDTO, Any]]:
        """The release and its bundle's bytes to read (fetched from the server
        first when this copy hasn't got them)."""
        release = self.get(name)
        self._not_yanked(release)
        self.require_published(release)
        with self._bundle(release) as f:
            yield release, f

    def write_copy(
        self,
        name: str,
        path: Path,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> ReleaseDTO:
        """Write the release's bundle of records to `path` (fetched from the
        server first on a copy that hasn't got it), as it may leave the
        project (`deposit.public_members`: the one filter every way out goes
        through). `on_progress(bytes_done, bytes_total)` is told how much of
        the bundle has been read, after each member."""
        with self.open_bundle(name) as (release, source):
            with (
                zipfile.ZipFile(source) as src,
                zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as dst,
            ):
                sizes = {i.filename: i.compress_size for i in src.infolist()}
                total, done = release.bundle_size, 0
                members = public_members(
                    src,
                    release.descriptions,
                    None,
                    release.code,
                    release.code_confirmed,
                )
                for member in write_members(dst, members, zipfile.ZIP_DEFLATED):
                    if member is None:
                        continue
                    done += sizes.get(member, 0)
                    if on_progress is not None:
                        on_progress(min(done, total), total)
                if on_progress is not None:
                    on_progress(total, total)
        return release

    def full_bundle(self, name: str) -> FullBundle:
        """The release as one bundle that carries its files too: its records,
        structure, citation and hashes as it holds them, plus every file they
        cite (`files/<sha256>`, as any bundle writes them). Iterate it for the
        zip's bytes, produced as they are read (stored files are not held,
        compressed or copied anywhere), so a host can send the first byte at
        once and a large release costs memory for one chunk. A file that can't
        be read here is named in `bundle.json` (`missing`, known once the
        iteration is done) and left out, as in any bundle. Raises before
        anything is produced if the release can't be had."""
        release, here = self.bundle_here(name)
        if not here:  # (a yanked release has no bundle to give)
            raise FileNotFoundError(release.bundle_sha256)
        cited = [
            s
            for s in self._repo.owned_pointers(release.id)
            if s != release.bundle_sha256
        ]
        return FullBundle(self, release, cited)

    def bundle_here(self, name: str) -> tuple[ReleaseDTO, bool]:
        """The release, and whether its bundle is on this computer (fetched
        from the server first when it isn't)."""
        release = self.get(name)
        if release.yanked_at is not None:
            return release, False
        self.require_published(release)
        if not self._store.exists(release.bundle_sha256) and self.fetch is not None:
            try:
                self.fetch(release.bundle_sha256)
            except Exception:  # the server can't be reached
                pass
        return release, self._store.exists(release.bundle_sha256)

    # -- getting the data out --------------------------------------------------

    @contextmanager
    def whole_plan(
        self, name: str, progress: Progress | None = None
    ) -> Iterator[tuple[Any, FileSelection, FilePlan]]:
        """The release's files laid out as an export takes them, with its
        tables when it offers a Data Package (`with_tables`), planned whole
        (`FileAccessService.plan_whole`: in a scratch SQLite file, so memory
        does not grow with its records or files): (access, selection, plan),
        fetching what isn't here. Removed after the `with`."""
        scratch = Path(tempfile.mkdtemp(prefix="civex-release-plan-", dir=self.scratch))
        try:
            with self.file_access(name, scratch=scratch, whole=True) as (
                access,
                selection,
            ):
                selection = self.with_tables(name, selection)
                plan = access.plan_whole(
                    selection, progress=progress, fetch=True, scratch=scratch
                )
                try:
                    yield access, selection, plan
                finally:
                    access.close_plan(plan)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    @contextmanager
    def file_access(
        self,
        name: str,
        *,
        inventory: bool = False,
        scratch: Path | None = None,
        whole: bool = False,
    ) -> Iterator[tuple[Any, FileSelection]]:
        """`FileAccessService` reading this release's frozen records, and the
        selection of all of them: plan, export, gather or zip with it exactly
        as with a live selection. `inventory=True` lets who may publish the
        release read a held-back one too (to plan with, never to hand out).
        The records are copied into `scratch` (else the service's `scratch`,
        else the temporary folder) while in use. `whole=True`: the selection names no record ids (every
        record of the release, for `FileAccessService.plan_whole`), so none
        is held to name it."""
        from civex.services.release_records import FrozenRecords

        if self.files is None or self.locate is None:
            raise ValidationError("Files can't be laid out here")
        release = self.get(name)
        self._not_yanked(release)
        if inventory and release.published_at is None:
            self._permissions.require(permissions.RELEASE)
        else:
            self.require_published(release)
        locate = self.locate

        def where(cited: set[str]) -> Callable[[str], dict[str, Any]]:
            # On a device the release owns only its bundle: its files are
            # found by content, where the records here have them. Asked for
            # a page of records at a time (never every file at once).
            return locate(self._repo.owned_pointers(release.id, cited))

        with self._bundle(release) as f:
            records = FrozenRecords(f, where, scratch or self.scratch)
        with records:
            yield (
                self.files.with_records(records),
                FileSelection(record_ids=None if whole else records.ids),
            )

    @contextmanager
    def frozen(self, name: str) -> Iterator[Any]:
        """The release's records as it holds them (`FrozenRecords`), without
        asking where any file is."""
        from civex.services.release_records import FrozenRecords

        release = self.get(name)
        self._not_yanked(release)
        self.require_published(release)
        with self._bundle(release) as f:
            records = FrozenRecords(f, lambda cited: lambda sha: {}, self.scratch)
        with records:
            yield records

    def file_plan(self, name: str, progress: Progress | None = None) -> FilePlan:
        """Every file the release cites, each at its path in the record
        hierarchy, and whether it can be reached now (grouped by drive). Who
        may publish the release may plan a held-back one: the inventory of what
        was frozen (cited, present, missing), nothing more."""
        with self.file_access(name, inventory=True) as (access, selection):
            return access.plan(selection, progress=progress)

    @contextmanager
    def views(
        self,
        name: str,
        plan: FilePlan,
        access: Any = None,
        selection: FileSelection | None = None,
        doi: str | None = None,
    ) -> Iterator[package.Views]:
        """The views the release offers (`release.views`), generated from it
        (`release_package.generate`: cached under a hash of what they are
        made from, one copy per release, made again when missing). `plan` is
        its files' plan; with the Data Package ticked it must hold the tables
        of `with_tables`, and `access`/`selection` write them. `doi` is
        written in place of the release's own (a deposit's reserved DOI).
        Read them inside the `with`: the cached copy is kept for it."""
        release = self.get(name)
        self.require_published(release)
        offered = list(release.views)
        facts = self.facts(release, self.release_structure(name))
        if doi:
            facts = dataclasses.replace(facts, doi=doi)
        key = release_views.cache_key(
            content=release.content_hash,
            name=release.name,
            title=release.title,
            description=release.description,
            citation=release.citation.frozen(),
            doi=facts.doi,
            project=facts.project_id,
            views=offered,
            descriptions=release.descriptions,
            code=release.code_confirmed,  # what its maker let go
            files=package.files_digest(plan),
            civex=__version__,
        )

        def make(
            folder: Path, views: list[str]
        ) -> tuple[dict[str, list[package.Generated]], dict[str, list[str]]]:
            data = folder / bagit.PAYLOAD
            data.mkdir(parents=True, exist_ok=True)
            made: dict[str, list[package.Generated]] = {}
            skipped: dict[str, list[str]] = {}
            if release_views.CIVEX in views:
                # The records in Civex's own format, from the allowlist: the
                # bundle itself never leaves as it is.
                copy = data / package.COPY_NAME
                with self._bundle(release) as source:
                    with (
                        zipfile.ZipFile(source) as src,
                        zipfile.ZipFile(copy, "w", zipfile.ZIP_DEFLATED) as dst,
                    ):
                        public_copy(
                            src,
                            dst,
                            release.descriptions,
                            release.code,
                            release.code_confirmed,
                        )
                made[release_views.CIVEX] = [
                    package.generated(bagit.PAYLOAD + package.COPY_NAME, copy)
                ]
                # A zip's objects refer to each other: freed now, not when
                # the collector next runs, so the tables start from nothing.
                gc.collect()
            if release_views.DATACITE in views:
                problems = DATACITE.problems(facts)
                if problems:
                    skipped[release_views.DATACITE] = problems
                else:
                    made[release_views.DATACITE] = []
                    for member, body in DATACITE.export("release", facts).items():
                        (data / member).write_bytes(body)
                        made[release_views.DATACITE].append(
                            package.generated(bagit.PAYLOAD + member, data / member)
                        )
            if release_views.DATAPACKAGE in views:
                if access is None or selection is None or not plan.tables:
                    raise ValueError("A Data Package needs the plan's tables")
                tables = package.write_tables(access, selection, plan, data)
                made[release_views.DATAPACKAGE] = [g for _, g in tables] + [
                    package.write_datapackage(
                        facts, facts.structure or {}, [t for t, _ in tables], plan, data
                    )
                ]
            if release_views.BAGIT in views:
                made[release_views.BAGIT] = []  # the bag is made around them
            return made, skipped

        with package.generate(
            key=key,
            release_id=str(release.id),
            scratch=self.scratch,
            views=offered,
            make=make,
            budget=self.views_budget,
        ) as views:
            yield views

    def view_problems(self, release: ReleaseDTO) -> dict[str, list[str]]:
        """What stops or narrows a view the release offers, by view: a
        DataCite record needs a publisher (left out until then); a workflow
        file that looks like it holds a secret is left out of the Civex copy
        (`deposit.left_out_code`). From what the release records (`code`):
        no bundle is read."""
        out: dict[str, list[str]] = {}
        if release_views.DATACITE in release.views:
            problems = DATACITE.problems(self.facts(release))
            if problems:
                out[release_views.DATACITE] = problems
        if release_views.CIVEX in release.views:
            if release.code == CODE_UNREAD:
                out[release_views.CIVEX] = [
                    "Its workflow files are not read yet: look at its code"
                ]
            elif left := left_out_code(release.code, release.code_confirmed):
                out[release_views.CIVEX] = [f"'{n}' is left out" for n in left]
        return out

    @staticmethod
    def code_needs_a_look(release: ReleaseDTO) -> bool:
        """Whether the release holds code its maker has not confirmed
        looking at (or one made before code was listed, not yet read)."""
        if not release.code:
            return False
        seen = release.code_confirmed or {}
        return "hash" not in release.code or seen.get("hash") != release.code["hash"]

    def require_code_looked_at(self, release: ReleaseDTO) -> None:
        if self.code_needs_a_look(release):
            raise CodeReviewNeeded(
                f"Release '{release.name}' holds workflow code: look at its "
                "files and confirm there is no password, key or token in them "
                "before it is published"
            )

    def code_of(self, release: ReleaseDTO) -> dict[str, Any] | None:
        """The release's code listing; for one made before code was listed
        (`deposit.CODE_UNREAD`, set by the upgrade), read from its bundle
        now (streamed) and kept once its maker confirms it; still unread
        while the bundle can't be had."""
        if release.code != CODE_UNREAD:
            return release.code
        try:
            with self._bundle(release) as source, zipfile.ZipFile(source) as src:
                return code_listing(src)
        except (OSError, zipfile.BadZipFile):
            return release.code

    def code_file(self, name: str, path: str) -> tuple[dict[str, Any], str | None]:
        """One workflow file the release holds, for its maker to read before
        confirming: its listing entry and its text (None when it is not text
        or bigger than `deposit.SCAN_BYTES`). Only the files the listing
        names: nothing else of the bundle is shown."""
        self._permissions.require(permissions.RELEASE)
        release = self.get(name)
        self._not_yanked(release)
        code = self.code_of(release) or {}
        entry = next((f for f in code.get("files") or [] if f["name"] == path), None)
        if entry is None:
            raise NotFoundError(f"Release '{release.name}' holds no file '{path}'")
        if not entry.get("checked", True) or entry.get("size", 0) > SCAN_BYTES:
            return entry, None
        try:
            with self._bundle(release) as source, zipfile.ZipFile(source) as src:
                with src.open(path) as f:
                    data = f.read(SCAN_BYTES + 1)
        except (OSError, KeyError, zipfile.BadZipFile):
            raise NotFoundError(
                f"The bundle of release '{release.name}' is not on this computer"
            )
        try:
            return entry, data[:SCAN_BYTES].decode("utf-8")
        except UnicodeDecodeError:
            return entry, None

    def confirm_code(
        self, name: str, seen: str, include: Iterable[str] = ()
    ) -> ReleaseDTO:
        """Record that the person making the release has looked at the code
        it holds (`seen`: the hash of the list they were shown): who, when,
        what, and which flagged files they said hold no secret (`include`:
        those go with every copy; every other flagged file stays behind).
        Once the release is published, what its copies hold is part of the
        record: only a release made before code was listed, not yet looked
        at, may still be confirmed (once)."""
        self._permissions.require(permissions.RELEASE)
        release = self.get(name)
        self._not_yanked(release)
        code = self.code_of(release)
        if not code:
            raise ValidationError(f"Release '{release.name}' holds no code")
        if release.published_at is not None and release.code != CODE_UNREAD:
            raise ReleasePublishedError(
                f"Release '{release.name}' is published: what its copies "
                "hold can't change"
            )
        if seen != code.get("hash"):
            raise ValidationError(
                "The code in this release is not what you looked at: look again"
            )
        flagged = {f["name"] for f in code["files"] if f["flag"]}
        chosen = sorted(set(include))
        if not set(chosen) <= flagged:
            raise ValidationError(
                "Only a file the check flagged can be let go: "
                + ", ".join(sorted(set(chosen) - flagged))
            )
        now = datetime.now(timezone.utc).replace(microsecond=0)
        after = self._repo.update(
            release.id,
            code=code,
            code_confirmed={
                "by": self._actor,
                "at": now.isoformat(),
                "hash": seen,
                "include": chosen,
            },
            updated_at=now,
        )
        self._log("update", release, after)
        return after

    def write_bag(
        self,
        name: str,
        dest: Path,
        plan: FilePlan,
        access: Any = None,
        selection: FileSelection | None = None,
        doi: str | None = None,
        record: Callable[[list[tuple[str, Path]]], None] | None = None,
    ) -> list[tuple[str, Path]]:
        """Lay the release out at `dest` with the views it offers
        (`release_package`): its stored files are under `data/files/` as
        `plan` lays them out (put there by the export, or into the zip by the
        caller); this writes the generated views into `data/`, then
        `release.json` (naming each view, its version and hash) and
        `CITATION.cff`, and with BagIt ticked makes the folder a bag. Returns
        (path in the folder, file) for each file it wrote; `record` is told
        them before the bag's tag manifest is written (an export's marker)."""
        release = self.get(name)
        data = dest / bagit.PAYLOAD
        data.mkdir(parents=True, exist_ok=True)
        with self.views(name, plan, access, selection, doi) as views:
            payload = package.place(views, dest)
            entries = views.entries
        payload += [
            package.generated(bagit.PAYLOAD + member, path)
            for member, path in self.write_beside(name, data, doi, entries)
        ]
        if release_views.BAGIT not in release.views:
            written = [(g.rel, g.path) for g in payload]
            if record is not None:
                record(written)
            return written
        cited = release.cited
        creators = cited.creators
        doi = doi or release.doi
        project = self._project_id()
        info = bagit.BagInfo(
            bagging_date=release.created_at.date().isoformat(),
            payload_bytes=0,
            payload_files=0,
            external_identifier=(
                f"https://doi.org/{doi}"
                if doi
                else (f"urn:uuid:{project}" if project else None)
            ),
            source_organization=cited.publisher,
            external_description=cited.description,
            contact_name=creators[0].display if creators else None,
        )
        return package.write_bag(dest, plan, payload, info, record)

    def with_tables(
        self, name: str, selection: FileSelection, always: bool = False
    ) -> FileSelection:
        """`selection` with the release's tables (`release_package.table_spec`)
        when it offers a Data Package (or `always`: a deposit sends them
        anyway), for a plan that `views` writes them from."""
        if not always and release_views.DATAPACKAGE not in self.get(name).views:
            return selection
        spec = package.table_spec(self.release_structure(name))
        return dataclasses.replace(selection, tables=[spec])

    def write_beside(
        self,
        name: str,
        dest: Path,
        doi: str | None = None,
        views: list[dict[str, Any]] | None = None,
    ) -> list[tuple[str, Path]]:
        """Write what comes with every view of the release into `dest`:
        `release.json` (with `views`, each view's name, version and hash)
        and `CITATION.cff`. Returns (name, file) for each."""
        release = self.get(name)
        self.require_published(release)
        facts = self.facts(release, self.release_structure(release.name))
        manifest = _manifest(release, self._project_id())
        if doi:
            facts = dataclasses.replace(facts, doi=doi)
            manifest["doi"] = doi
        if views is not None:
            manifest["views"] = views
        written = {
            rules.RELEASE_JSON: json.dumps(manifest, indent=1),
            rules.CITATION_CFF: rules.citation_cff(facts),
        }
        out = []
        for member, text in written.items():
            (dest / member).write_text(text, encoding="utf-8")
            out.append((member, dest / member))
        return out

    def gather_spec(self, name: str, volume: str) -> TransferSpec:
        """The move that puts this release's copies of its files on `volume`:
        only its own pointers move (its records' stay), so a copy records use
        elsewhere is copied there, not moved."""
        release = self.get(name)
        self._not_yanked(release)
        self.require_published(release)
        shas = [
            s
            for s in self._repo.owned_pointers(release.id)
            if s != release.bundle_sha256
        ]
        if len(shas) > MAX_TRANSFER_FILES:
            raise ValidationError(
                f"A release of {len(shas)} files is moved a collection at a time "
                f"(at most {MAX_TRANSFER_FILES} files in one move)"
            )
        return TransferSpec(
            kind=KIND_FILES,
            targets=[volume],
            shas=shas,
            release_ids=[str(release.id)],
            freeze_sources=False,
        )

    def in_background(self, release: ReleaseDTO) -> bool:
        """Whether comparing it is long enough to run as a job."""
        return int(release.counts.get("records") or 0) > COMPARE_INLINE_MAX

    def compare(self, name: str, progress: Progress | None = None) -> Comparison:
        """The release compared with the data now (`Comparison`). Its records'
        hashes (`records.hashes`, sorted by id) are walked beside the live
        records, a page at a time (one query a page, whatever changed), and
        each live record hashed by the same rule (`rules.record_hash`). The
        answer is kept while the project's history position stays the same."""
        release = self.get(name)
        self._not_yanked(release)
        at = self._repo.history_position()
        key = (self._repo.database_key(), str(release.id))
        kept = _COMPARED.get(key)
        if kept is not None and kept.at == at:
            return kept
        with self._bundle(release) as f, zipfile.ZipFile(f) as zf:
            then = rules.read_structure(zf) or {"schemas": [], "collections": []}
            frozen = rules.read_hashes(zf) or []
        now = self.structure()
        fields = {k: set(v.values()) for k, v in rules.stored_fields(now).items()}
        out = Comparison(release.name, records=len(frozen), at=at)
        out.ids = {k: [] for k in COMPARE_KINDS}
        if progress:
            progress.phase(f"Comparing {len(frozen):,} records", len(frozen))

        def hashed(row: tuple[str, str, str, str | None, dict[str, Any]]) -> str:
            rid, cid, sid, pid, data = row
            return rules.record_hash(rid, cid, sid, pid, data, fields.get(sid, ()))

        # What the release holds: still there and the same, changed, or gone.
        for at_ in range(0, len(frozen), COMPARE_PAGE):
            page = frozen[at_ : at_ + COMPARE_PAGE]
            found = {r[0]: r for r in self._repo.stored_rows([i for i, _, _ in page])}
            for rid, digest, cid in page:
                row = found.get(rid)
                if row is None:
                    out.ids["removed"].append((rid, cid))
                elif hashed(row) != digest:
                    out.ids["changed"].append((rid, row[1]))
                else:
                    out.unchanged += 1
            if progress:
                progress.advance(min(at_ + COMPARE_PAGE, len(frozen)))
        # What is in its scope now and not in it: a merge of two id orders.
        held = iter(i for i, _, _ in frozen)
        mine = next(held, None)
        for current in self._scope_now(release, then):
            for live in current:
                while mine is not None and mine < live[0]:
                    mine = next(held, None)
                if mine != live[0]:
                    out.ids["added"].append((live[0], live[1]))
        out.added, out.changed, out.removed = (len(out.ids[k]) for k in COMPARE_KINDS)
        names = {str(k): v for k, v in self._collections().items()}
        names_then = {c["id"]: c["name"] for c in then.get("collections") or []}
        in_scope = set(release.scope.get("collections") or [])
        per: dict[str, CollectionComparison] = {}
        for kind in COMPARE_KINDS:
            for _, cid in out.ids[kind]:
                line = per.get(cid)
                if line is None:
                    label = names.get(cid) or names_then.get(cid)
                    line = per[cid] = CollectionComparison(
                        cid, label, in_scope=not in_scope or label in in_scope
                    )
                setattr(line, kind, getattr(line, kind) + 1)
        out.collections = sorted(
            per.values(), key=lambda c: (c.collection is None, c.collection or "")
        )
        out.structure = rules.structure_changes(then, now)
        _COMPARED[key] = out
        return out

    def _scope_now(
        self, release: ReleaseDTO, then: dict[str, Any]
    ) -> Iterator[list[tuple[str, str, str, str | None, dict[str, Any]]]]:
        """The live records in the release's scope now, a page at a time in
        id order: in its collections (by the ids they had, so a renamed one
        is still the one), the whole project, or what its query or pick takes
        now (with the records above them)."""
        scope = release.scope
        if scope.get("query") is not None or scope.get("records") is not None:
            _, ids = self._owners(ReleaseScope.from_dict(scope), walk=True)
            ordered = sorted(str(i) for i in ids or [])
            for at in range(0, len(ordered), COMPARE_PAGE):
                rows = self._repo.stored_rows(ordered[at : at + COMPARE_PAGE])
                yield sorted(rows)
            return
        collections = None
        if scope.get("collections"):
            by_name = {c["name"]: c["id"] for c in then.get("collections") or []}
            collections = [
                uuid.UUID(by_name[n]) for n in scope["collections"] if n in by_name
            ]
        after = None
        while True:
            rows = self._repo.live_rows(collections, after, COMPARE_PAGE)
            if not rows:
                return
            yield rows
            after = rows[-1][0]

    def compared_records(
        self,
        name: str,
        kind: str,
        offset: int = 0,
        limit: int = 50,
        collection: str | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        """A page of the records one kind of difference means (in one
        collection, by id, when given): how many there are, and `{id, name,
        collection, schema, live}` for each. Added and changed records are
        read as they are now; removed ones from the release's own frozen copy,
        since they may be gone."""
        if kind not in COMPARE_KINDS:
            raise ValidationError(f"Unknown kind '{kind}': {', '.join(COMPARE_KINDS)}")
        compared = self.compare(name)
        chosen = [
            i
            for i, cid in compared.ids[kind]
            if collection is None or cid == collection
        ]
        ids = chosen[offset : offset + limit]
        if kind == "removed":
            with self.frozen(name) as frozen:
                found = frozen.get_many(ids)
        else:
            found = self.records_by_id(ids) if self.records_by_id else []
        return len(chosen), [
            {
                "id": str(r.id),
                "name": r.natural_name,
                "collection": r.dataset_name,
                "schema": r.schema_name,
                "live": kind != "removed",
            }
            for r in found
        ]

    def record_differences(self, name: str, record_id: str) -> list[Any]:
        """How one record differs from the release's copy of it, field by
        field (`audit_diff.Change`, labelled with the field's name now), and
        where it is when that moved. A field renamed since is still the same
        field."""
        from civex.domain import audit_diff

        release = self.get(name)
        self._not_yanked(release)
        with self._bundle(release) as f, zipfile.ZipFile(f) as zf:
            then = rules.read_structure(zf) or {"schemas": [], "collections": []}
        now = self.structure()
        with self.frozen(name) as frozen:
            old = frozen.get(record_id)
        rows = self._repo.stored_rows([str(old.id)])
        if not rows:
            raise NotFoundError(f"Record '{record_id}' is no longer here")
        rid, cid, sid, pid, data = rows[0]
        names_then = rules.stored_fields(then)
        schema_then = {s["name"]: s["id"] for s in then["schemas"]}
        old_ids = names_then.get(schema_then.get(old.schema_name, ""), {})
        cols_then = {c["name"]: c["id"] for c in then.get("collections") or []}
        before = {
            "data": {old_ids[k]: v for k, v in old.data.items() if k in old_ids},
            "dataset_id": cols_then.get(old.dataset_name or ""),
            "parent_record_id": (
                str(old.parent_record_id) if old.parent_record_id else None
            ),
        }
        live = set(rules.stored_fields(now).get(sid, {}).values())
        after = {
            "data": {k: v for k, v in data.items() if k in live},
            "dataset_id": cid,
            "parent_record_id": pid,
        }
        labels = {
            f["id"]: (f.get("label") or f["name"])
            for s in now["schemas"] + then["schemas"]
            for f in s.get("fields") or []
        }
        changes = audit_diff.diff_entry("record", "update", before, after)
        collection_names = {
            c["id"]: c["name"]
            for c in then.get("collections", []) + now.get("collections", [])
        }
        for c in changes:
            if c.field == "dataset_id":
                c.label = "Collection"
                c.before = collection_names.get(str(c.before), c.before)
                c.after = collection_names.get(str(c.after), c.after)
                continue
            if c.field == "parent_record_id":
                c.label = "Inside"
                continue
            c.label = labels.get(c.field, c.field)
            if c.field in labels:
                c.dtype = next(
                    (
                        f["type"]
                        for s in now["schemas"] + then["schemas"]
                        for f in s.get("fields") or []
                        if f["id"] == c.field
                    ),
                    None,
                )
        return changes

    def kept_for(self, record_ids: list[uuid.UUID]) -> dict[str, int]:
        """Of the files these records cite, how many each release keeps (by
        name): what a permanent delete of them leaves on the drives, and
        which release to yank to give it up."""
        if self._refs is None:
            return {}
        return self._refs.releases_keeping(record_ids)

    # -- helpers ---------------------------------------------------------------

    def _owners(
        self, scope: ReleaseScope, walk: bool = True
    ) -> tuple[list[uuid.UUID] | None, list[uuid.UUID] | None]:
        """The scope as the catalog asks it: collection ids (None: all), or
        (with `walk`) the record ids a query or a pick takes."""
        if scope.collections:
            names = {n: cid for cid, n in self._collections().items()}
            missing = [n for n in scope.collections if n not in names]
            if missing:
                raise NotFoundError(f"Collection '{missing[0]}' not found")
            return [names[n] for n in scope.collections], None
        if walk and (scope.query is not None or scope.records is not None):
            self._bundles.plan_export(scope_options(scope, False))
            return None, list(self._bundles.written_ids or [])
        return None, None

    @staticmethod
    def _not_yanked(release: ReleaseDTO) -> None:
        if release.yanked_at is not None:
            raise ValidationError(
                f"Release '{release.name}' was yanked on "
                f"{release.yanked_at.date().isoformat()}: its data has been given up"
            )

    @staticmethod
    def _not_held_back(release: ReleaseDTO) -> None:
        if release.published_at is None:
            raise ReleaseHeldBackError(
                f"Release '{release.name}' is not published; discard it instead"
            )

    @staticmethod
    def require_published(release: ReleaseDTO) -> None:
        if release.published_at is None:
            raise ValidationError(f"Release '{release.name}' is not published yet")

    @contextmanager
    def _bundle(self, release: ReleaseDTO) -> Iterator[Any]:
        sha = release.bundle_sha256
        if not self._store.exists(sha) and self.fetch is not None:
            try:
                self.fetch(sha)
            except Exception:  # the server can't be reached: say it isn't here
                pass
        with self._store.open(sha) as f:
            yield f

    def _log(self, action: str, before: ReleaseDTO | None, after: ReleaseDTO) -> None:
        if self._audit is not None:
            self._audit.log_change(
                action,
                "release",
                after.id,
                before.to_dict() if before else None,
                after.to_dict(),
            )


# What `release.json` says. An allowlist: nothing about who made, withdrew or
# yanked the release, its own id, history positions or where its bundle is
# kept goes into a file that leaves the project. The project's id does
# (`project_id`, as `bundle.json` has it): what a copy records as its origin.
# The citation is written through its own model (`Citation.frozen`), so only
# what a citation has leaves.
_MANIFEST_KEYS = (
    "name",
    "title",
    "description",
    "doi",
    "scope",
    "content_hash",
    "counts",
    "civex_version",
    "created_at",
)


def _manifest(r: ReleaseDTO, project_id: str | None) -> dict[str, Any]:
    full = r.to_dict()
    out = {k: full[k] for k in _MANIFEST_KEYS if k in full}
    out["project_id"] = project_id
    out["citation"] = rules.public_citation(full.get("citation"))
    out["hash_definition"] = f"civex-release-content/{rules.HASH_VERSION}"
    return out


def _metadata_records(facts: rules.CitationFacts) -> dict[str, str]:
    """The metadata records written beside `CITATION.cff`: `datacite.json`,
    when the citation has what DataCite requires."""
    if DATACITE.problems(facts):
        return {}
    return {
        member: data.decode("utf-8")
        for member, data in DATACITE.export("release", facts).items()
    }


def _reason(reason: str | None, what: str) -> str:
    text = (reason or "").strip()
    if not text:
        raise ValidationError(f"Say why the release is {what}")
    return text


def _unreadable(e: Exception) -> str:
    if isinstance(e, FileNotFoundError):
        return (
            "The bundle is not on this computer, and the server hasn't got it "
            "either (or can't be reached)"
        )
    return "The bundle is not a readable zip"


class _Sink:
    """What a zip is written to when it is streamed: it keeps what was written
    since it was last drained, and cannot seek (so every entry carries its size
    after it, and nothing is rewritten)."""

    def __init__(self) -> None:
        self._parts: list[bytes] = []
        self._at = 0

    def write(self, data: bytes) -> int:
        self._parts.append(bytes(data))
        self._at += len(data)
        return len(data)

    def flush(self) -> None:
        pass

    def tell(self) -> int:
        return self._at

    def drain(self) -> bytes:
        out = b"".join(self._parts)
        self._parts.clear()
        return out


class FullBundle:
    """A release's records and its files as one zip, produced as a stream of
    bytes (`ReleaseService.full_bundle`). `missing` is the files that could not
    be read, complete once iterated."""

    def __init__(self, svc: ReleaseService, release: ReleaseDTO, cited: list[str]):
        self.release = release
        self.missing: list[str] = []
        self._svc = svc
        self._cited = cited

    def __iter__(self) -> Iterator[bytes]:
        svc = self._svc
        sink = _Sink()
        count = size = 0
        with svc._store.open(self.release.bundle_sha256) as source:
            with zipfile.ZipFile(source) as src:
                cited = sorted(self._cited) or sorted(rules.hash_bundle(src).cited)
                with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as out:  # type: ignore[call-overload]
                    # As it may leave the project: the one filter every way
                    # out goes through (`deposit.public_members`).
                    manifest_text = b"{}"

                    def members() -> Iterator[tuple[str, Iterator[bytes]]]:
                        nonlocal manifest_text
                        for name, chunks in public_members(
                            src,
                            self.release.descriptions,
                            None,
                            self.release.code,
                            self.release.code_confirmed,
                        ):
                            if name == spec.MANIFEST:
                                manifest_text = b"".join(chunks)
                            else:
                                yield name, chunks

                    for _ in write_members(out, members(), zipfile.ZIP_DEFLATED):
                        if data := sink.drain():
                            yield data
                    for sha in cited:
                        blob = svc._bundles.stream_file(sha)
                        if blob is None:
                            self.missing.append(sha)
                            continue
                        entry = member_entry(spec.FILES_DIR + sha, zipfile.ZIP_STORED)
                        with out.open(entry, "w", force_zip64=True) as target:
                            for chunk in blob:
                                target.write(chunk)
                                size += len(chunk)
                                if data := sink.drain():
                                    yield data
                        count += 1
                    manifest = json.loads(manifest_text)
                    manifest["files"] = {
                        "included": True,
                        "count": count,
                        "bytes": size,
                        "missing": self.missing,
                    }
                    out.writestr(
                        member_entry(spec.MANIFEST, zipfile.ZIP_DEFLATED),
                        json.dumps(manifest),
                    )
        if data := sink.drain():
            yield data
