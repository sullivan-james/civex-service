"""Deposit a published release in a research repository, and carry on where a
stopped deposit left off.

`DepositService` builds the package (the release as its download gives it,
in the formats it offers, flattened: `release_package.flatten`; with the
deposit's README and data dictionary from `domain/deposit.py`) and sends it through any
`DepositTarget` (`services/deposit_target.py`). Everything it needs to carry on
is in a `DepositState` the caller stores (`on_state` is called after each
step), so a stopped deposit sends only what is left, and a published one is
never published twice. Each zip is built in a scratch folder, sent and
removed, so disk and memory stay bounded however large the release is.

Accounts, where a token is kept, running this in the background and the pages
belong to the host.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import json
import shutil
import tempfile
import time
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, cast

from civex.domain import deposit as rules
from civex.domain import permissions
from civex.domain import release as release_rules
from civex.domain import release_views
from civex.domain.exceptions import NotAllowedError, ValidationError
from civex.domain.permissions import Permissions
from civex.services.archive import write_zip
from civex.services.deposit_target import (
    GONE,
    SENT,
    DepositError,
    DepositState,
    DepositTarget,
    PartState,
    Draft,
    SentFile,
    UploadFile,
)
from civex.services import release_package as package
from civex.services.release_service import ReleaseService

# (what is being sent, bytes sent so far, bytes in all)
OnProgress = Callable[[str, int, int], None]
OnState = Callable[[DepositState], None]


@dataclass
class DepositPlan:
    """What a deposit would send: for the person to see before they confirm."""

    metadata: rules.DepositMetadata
    files: list[rules.PackageFile]
    problems: list[str]
    # `processing.md` as it would be sent, for review (None: not included).
    processing: str | None = None
    # Whether the attached files go as they are (else in zip parts).
    loose_files: bool = False
    # A release too large for one record: the files each record holds,
    # record 1 first (empty: one record).
    records: list[list[str]] = dataclasses.field(default_factory=list)

    @property
    def bytes(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def ready(self) -> bool:
        return not self.problems


@dataclass
class DepositResult:
    state: DepositState
    published: bool
    doi: str | None
    url: str | None


class DepositService:
    def __init__(
        self,
        releases: ReleaseService,
        file_svc: Any,
        permissions_: Permissions,
        scratch: Callable[[], Path | None] = lambda: None,
        workflow_texts: Callable[[], dict[str, str]] | None = None,
    ) -> None:
        """`scratch` says where to build zips (None: the system's temporary
        folder); it needs room for one part at a time. `workflow_texts` gives
        the project's workflows (file name -> YAML text), for a deposit that
        includes how the data was processed."""
        self._releases = releases
        self._files = file_svc
        self._permissions = permissions_
        self._scratch = scratch
        self.workflow_texts = workflow_texts
        self.part_bytes = rules.DEFAULT_PART_BYTES
        # Split a release too large for one record across several, where the
        # repository allows it (`TargetLimits.multi_record`).
        self.split = True
        # None: loose when the package fits the repository's file limit, else
        # zip parts. False: always zip parts (a host may want folders kept).
        self.loose: bool | None = None

    # -- what would be sent ------------------------------------------------

    def plan(
        self,
        name: str,
        target: DepositTarget,
        *,
        access: str = rules.PUBLIC,
        embargo_until: str | None = None,
        processing: bool = False,
    ) -> DepositPlan:
        """The deposit as it would go, with what stops it (no authors or
        licence, files not here yet, more than the repository takes). Makes
        nothing at the repository. `processing` adds how the data was
        processed (the steps of the project's workflows, nothing of where they
        run, no secrets); `DepositPlan.processing` is that text for review."""
        self._permissions.require(permissions.RELEASE)
        with self._package(
            name, access, embargo_until, target.limits, processing
        ) as pkg:
            return DepositPlan(
                pkg.meta,
                pkg.listing(),
                pkg.problems,
                pkg.processing_text,
                pkg.loose_files,
                [list(r) for r in pkg.records],
            )

    # -- the deposit -------------------------------------------------------

    def deposit(
        self,
        name: str,
        target: DepositTarget,
        state: DepositState | None = None,
        *,
        publish: bool = True,
        access: str = rules.PUBLIC,
        embargo_until: str | None = None,
        processing: bool = False,
        on_state: OnState | None = None,
        on_progress: OnProgress | None = None,
        on_building: OnProgress | None = None,
        on_listing: Callable[[list[rules.PackageFile]], None] | None = None,
    ) -> DepositResult:
        """Make the deposit, or carry on a stopped one (`state`, as `on_state`
        last gave it). `on_progress` is told the bytes sent of all; while a
        zip part is being built and nothing can be sent, `on_building` is told
        that part's bytes zipped so far (the next part is built while one is
        sent). `on_listing` is told every file of the package (name, size)
        once it is laid out, before anything is sent. With `publish` false it stops at a draft, which
        `publish_draft` or `discard` settles later. Publishing writes the DOI
        into the release's citation."""
        self._permissions.require(permissions.RELEASE)
        state = state or DepositState(target.name, getattr(target, "base_url", ""))
        if state.target != target.name:
            raise ValidationError("This deposit was started at a different repository.")
        release = self._releases.get(name)
        if state.published:
            return self._finish(name, release.doi, state, on_state)
        with self._package(
            name, access, embargo_until, target.limits, processing
        ) as pkg:
            if pkg.problems:
                raise ValidationError(" ".join(pkg.problems))
            layout = [list(r) for r in pkg.records]
            if state.draft_id is not None and state.layout != layout:
                raise ValidationError(
                    "This deposit was started with its files grouped "
                    "differently; discard its draft and deposit again."
                )
            state.layout = layout
            count = max(1, len(layout))
            while len(state.parts) < count - 1:
                state.parts.append(PartState())
            target.account()
            drafts = []
            for i, holder in enumerate(state.holders()[:count]):
                meta = part_metadata(pkg.meta, i + 1, count, [None] * count)
                keys = set(layout[i]) if layout else None
                drafts.append(self._draft(target, meta, holder, state, keys, on_state))
            pkg.meta.doi = drafts[0].doi
            pkg.write_loose(drafts[0].doi)
            if on_listing:
                on_listing(pkg.listing())
            self._send(pkg, target, drafts, state, on_state, on_progress, on_building)
            dois = [d.doi for d in drafts]
            for i, holder in enumerate(state.holders()[:count]):
                if not holder.metadata_set:
                    meta = part_metadata(pkg.meta, i + 1, count, dois)
                    target.set_metadata(drafts[i], meta)
                    _keep_sent(holder, drafts[i])
                    holder.metadata_set = True
                    if on_state:
                        on_state(state)
            if not publish:
                return DepositResult(state, False, state.doi, state.draft_url)
            return self._publish(name, target, drafts, state, on_state)

    def _send(self, pkg, target, drafts, state, on_state, on_progress, on_building):  # noqa: ANN001, ANN202, PLR0913
        """Send what is not sent yet, each file to its record. The next zip
        part is built (in one helper thread, reading only files on disk)
        while one is sent, when the scratch disk has room for two."""
        items = [it for it in pkg.items() if it.key not in state.sent]
        total = sum(f.size for f in pkg.listing())
        done = [sum(s.size for s in state.sent.values())]
        ahead = _room(pkg.tmp, items)
        pool = (
            ThreadPoolExecutor(1, thread_name_prefix="civex-deposit-zip")
            if ahead
            else None
        )

        def begin(it: _Item) -> _Making:
            making = _Making(it)
            if pool is not None and it.built and it.lookup is not None:
                sources = it.lookup()
                if sources is not None:
                    making.future = pool.submit(
                        _enter, it.make(sources=sources, built=making.add)
                    )
            return making

        def finish(making: _Making) -> tuple[Any, UploadFile]:
            it = making.item
            if making.future is None:

                def told(n: int) -> None:
                    making.add(n)
                    if on_building:
                        on_building(it.key, making.built, it.size)

                cm = it.make(built=told) if it.built else it.make()
                return cm, cm.__enter__()
            while True:
                try:
                    return making.future.result(timeout=1.0)
                except FutureTimeout:
                    if on_building:
                        on_building(it.key, making.built, it.size)

        nxt: _Making | None = begin(items[0]) if items and ahead else None
        try:
            for at, it in enumerate(items):
                current = nxt if nxt is not None else begin(it)
                nxt = None
                cm, file = finish(current)
                try:
                    if ahead and at + 1 < len(items):
                        nxt = begin(items[at + 1])
                    draft = drafts[state.part_of(it.key) - 1]
                    base = done[0]

                    def moved(n: int, key: str = it.key) -> None:
                        done[0] += n
                        if on_progress:
                            on_progress(key, done[0], total)

                    checksum = target.upload(draft, file, moved)
                    done[0] = base + file.size
                    state.sent[it.key] = SentFile(it.key, file.size, checksum)
                    if on_state:
                        on_state(state)
                finally:
                    cm.__exit__(None, None, None)
        finally:
            if nxt is not None and nxt.future is not None:
                try:
                    cm, _ = nxt.future.result()
                    cm.__exit__(None, None, None)
                except Exception:  # noqa: BLE001 - the first error is what is raised
                    pass
            if pool is not None:
                pool.shutdown(wait=True)

    def publish_draft(
        self,
        name: str,
        target: DepositTarget,
        state: DepositState,
        on_state: OnState | None = None,
    ) -> DepositResult:
        """Publish a deposit that was left as a draft (all files and the
        metadata are already there)."""
        self._permissions.require(permissions.RELEASE)
        holders = state.holders()[: state.records]
        drafts = [h.draft() for h in holders]
        if any(d is None for d in drafts) or not all(h.metadata_set for h in holders):
            raise ValidationError("There is no finished draft to publish.")
        if state.published:
            return self._finish(name, state.doi, state, on_state)
        return self._publish(name, target, drafts, state, on_state)

    def discard(self, target: DepositTarget, state: DepositState) -> None:
        """Delete an unpublished draft at the repository. A published deposit
        and its DOI stay for good."""
        self._permissions.require(permissions.RELEASE)
        holders = state.holders()[: state.records]
        if any(h.published for h in holders):
            raise ValidationError(
                "This deposit is published; its DOI cannot be undone."
            )
        for h in holders:
            draft = h.draft()
            if draft is not None:
                target.discard(draft)

    def update_published(
        self,
        name: str,
        target: Any,
        state: DepositState,
        on_state: OnState | None = None,
    ) -> DepositResult:
        """Bring a published deposit's details (title, description, authors,
        licence, keywords) in line with the release's, keeping its DOI and its
        files: each record is opened for editing at the repository, given the
        details and published again. Access and anything else set at the
        repository stay as they are. `target` needs an `edit` (Zenodo)."""
        self._permissions.require(permissions.RELEASE)
        if not state.published:
            raise ValidationError("This deposit is not published yet.")
        if state.target != target.name:
            raise ValidationError("This deposit was made at a different repository.")
        release = self._releases.get(name)
        meta = rules.metadata_from(
            self._releases.facts(release, self._releases.release_structure(name))
        )
        # As a first deposit is: refused, saying what to fix, never sent half.
        problems = rules.readiness(meta, target.limits)
        if problems:
            raise ValidationError(" ".join(problems))
        count = state.records
        dois = state.dois[:count]
        for i, holder in enumerate(state.holders()[:count]):
            if holder.draft_id is None:
                continue
            draft = target.edit(holder.draft_id)
            if SENT in holder.extra:
                draft.extra[SENT] = holder.extra[SENT]
            target.set_metadata(draft, part_metadata(meta, i + 1, count, dois))
            target.publish(draft)
            _keep_sent(holder, draft)
        if on_state:
            on_state(state)
        return DepositResult(state, True, state.doi, state.published_url)

    # -- steps -------------------------------------------------------------

    def _draft(self, target, meta, holder, state, keys, on_state):  # noqa: ANN001, ANN202
        """The draft of one record (`holder`: the state or one of its parts):
        the one recorded, or a new one with its DOI reserved. A draft that is
        gone is made again, and its files sent again (`keys`: the files it
        holds, None: all)."""
        draft = holder.draft()
        if draft is not None and holder.published:
            return draft
        if draft is not None:
            now = target.state(draft)
            if now == "published":
                raise DepositError(
                    "This deposit was published meanwhile; check it at the repository.",
                    GONE,
                )
            if now == "gone":
                holder.draft_id = holder.draft_url = holder.doi = None
                holder.extra, holder.metadata_set = {}, False
                state.sent = (
                    {}
                    if keys is None
                    else {k: v for k, v in state.sent.items() if k not in keys}
                )
                draft = None
        if draft is None:
            draft = target.create(meta)
        if draft.doi is None:
            draft = target.reserve_doi(draft)
        holder.draft_id, holder.draft_url = draft.id, draft.url
        holder.doi, holder.extra = draft.doi, dict(draft.extra)
        if on_state:
            on_state(state)
        return draft

    def _publish(self, name, target, drafts, state, on_state):  # noqa: ANN001, ANN202
        """Publish every record, record 1 (the release's DOI) last, so a
        deposit whose record 1 is published is published whole."""
        holders = state.holders()[: len(drafts)]
        for holder, draft in list(zip(holders, drafts))[1:]:
            if holder.published:
                continue
            done = target.publish(draft)
            holder.published, holder.doi = True, done.doi
            holder.published_url = done.url
            if on_state:
                on_state(state)
        done = target.publish(drafts[0])
        state.published, state.doi, state.published_url = True, done.doi, done.url
        if on_state:
            on_state(state)  # the DOI is permanent: kept before anything else
        return self._finish(name, done.doi, state, on_state)

    def _finish(self, name, known, state, on_state):  # noqa: ANN001, ANN202
        """Write the DOI to the release (a retry after a stop here lands in
        this step with the deposit already published)."""
        doi = state.doi or known
        release = self._releases.get(name)
        if doi and release.doi != doi:
            self._releases.correct(name, doi=doi)
        return DepositResult(state, True, doi, state.published_url)

    # -- the package -------------------------------------------------------

    @contextmanager
    def _package(
        self,
        name: str,
        access: str,
        embargo_until: str | None,
        limits: rules.TargetLimits,
        processing: bool = False,
    ) -> Iterator[_Package]:
        release = self._releases.get(name)
        self._releases.require_published(release)
        facts = self._releases.facts(release, self._releases.release_structure(name))
        meta = rules.metadata_from(facts, access=access, embargo_until=embargo_until)
        scratch = self._scratch()
        _clear_stale(scratch)
        with tempfile.TemporaryDirectory(prefix=_SCRATCH_PREFIX, dir=scratch) as tmp:
            # The release's records are copied into the scratch folder and
            # read back as needed: what is held does not grow with them.
            with self._releases.file_access(name, scratch=Path(tmp), whole=True) as (
                files,
                selection,
            ):
                # The tables of its Data Package, when it offers one.
                selection = self._releases.with_tables(name, selection)
                plan = files.plan_whole(selection, fetch=True, scratch=Path(tmp))
                try:
                    yield _Package(
                        self,
                        name,
                        release,
                        facts,
                        meta,
                        files,
                        selection,
                        plan,
                        Path(tmp),
                        limits,
                        processing,
                    )
                finally:
                    files.close_plan(plan)


class _Package:
    """One release laid out as a deposit: what is in it, and how to make each
    file when it is its turn. It is the release as its download gives it,
    with the views it offers, made by the same writer
    (`ReleaseService.write_bag`) and flattened by one rule
    (`release_package.flatten`): every file goes once, and unzipping the zips
    beside the rest gives the release's folder (with BagIt ticked, a valid
    bag). Beside it go the deposit's own README, data dictionary and, when
    asked for, how the data was processed."""

    def __init__(
        self,
        svc,  # noqa: ANN001
        name,  # noqa: ANN001
        release,  # noqa: ANN001
        facts,  # noqa: ANN001
        meta,  # noqa: ANN001
        files,  # noqa: ANN001
        selection,  # noqa: ANN001
        plan,  # noqa: ANN001
        tmp,  # noqa: ANN001
        limits,  # noqa: ANN001
        processing=False,  # noqa: ANN001
    ) -> None:
        self.svc, self.name, self.release = svc, name, release
        self.facts, self.meta = facts, meta
        self._access, self._selection, self._plan = files, selection, plan
        self.tmp = tmp
        self.problems = rules.readiness(meta, limits)
        if svc._releases.code_needs_a_look(release):
            self.problems.append(
                "The release holds workflow code no one has confirmed looking "
                "at: look at its files on the release's page first."
            )
        if not plan.complete:
            missing = plan.total - plan.available
            self.problems.append(
                f"{missing} file(s) are not on this server yet, so they cannot "
                "be deposited."
            )
        self._entries = files.zip_entries(plan)
        self._bag = release_views.BAGIT in release.views
        # The release's structure as it publishes it (descriptions or not).
        self._structure = facts.structure or {}
        self._dictionary = rules.render_fields_csv(self._structure)
        self.processing_text: str | None = None
        if processing:
            self.processing_text = self._processing()
        self._release: list[tuple[str, Path]] = []  # as it is sent, by name
        self._zipped: list[tuple[str, Path]] = []  # in the first zip
        self._prefix = ""
        self._views: list[str] = []
        self._write_release(None)
        # The stored files go as they are when nothing needs their folders
        # (no bag, no Data Package) and the whole package fits the
        # repository's limit on files; else zipped in parts.
        self.loose_files = (
            svc.loose is not False
            and not self._zipped
            and not self._bag
            and rules.files_go_loose(
                len(self._release) + 4,  # README, fields, processing, index
                len(self._entries),
                limits,
            )
        )
        self._ranges: list[range] = []
        self._parts: list[str] = []
        self._data: list[tuple[str, Any]] = []  # loose: (name, FileRef)
        if self.loose_files:
            used = {k.lower() for k, _ in self._release}
            self._data = [
                (rules.flat_name(path, used), ref) for path, ref in self._entries
            ]
        elif self._entries or self._zipped:
            total = sum(ref.size for _, ref in self._entries)
            limit = limits.max_files or 1000
            self._lay_parts(
                rules.part_size_for(total, max(limit - 20, 1), svc.part_bytes)
            )
        self._loose: dict[str, Path] = {}
        # Split across several records: the files each holds (else empty).
        self.records: list[list[str]] = []
        self.write_loose(None)
        fit = rules.fit_problems(self.listing(), limits)
        if fit and limits.multi_record and self._entries and svc.split:
            fit = self._split(limits)
        self.problems += fit

    def _lay_parts(self, part_bytes: int) -> None:
        """The zips: the stored files in parts of about `part_bytes`, the
        release's own zipped files (`flatten`) at the front of the first."""
        self._ranges = rules.split_parts(
            (ref.size for _, ref in self._entries), part_bytes
        )
        if not self._ranges and self._zipped:
            self._ranges = [range(0, 0)]
        self._parts = [
            rules.part_name(i + 1, len(self._ranges)) for i in range(len(self._ranges))
        ]

    def _split(self, limits: rules.TargetLimits) -> list[str]:
        """Lay the package out over several records: the files zipped in parts
        of the usual size, the small files and the first parts in record 1,
        then whole parts per record. What still stops it, per record."""
        self.loose_files, self._data = False, []
        self.records = [[]]  # split: the README says so from the start
        self._lay_parts(self.svc.part_bytes)
        self.write_loose(None)
        small = [(k, p.stat().st_size) for k, p in self._loose.items()]
        sizes = [self._bytes(i, r) for i, r in enumerate(self._ranges)]
        groups = rules.group_records(
            sum(n for _, n in small),
            len(small),
            sizes,
            limits.record_bytes or limits.max_bytes or sum(sizes),
            limits.record_files or limits.max_files or len(sizes),
        )
        self.records = [
            [k for k, _ in small] + [self._parts[i] for i in groups[0]],
            *[[self._parts[i] for i in g] for g in groups[1:]],
        ]
        self.write_loose(None)  # the README now says the deposit is split
        listed = {f.key: f for f in self.listing()}
        out = []
        for n, keys in enumerate(self.records, start=1):
            for problem in rules.fit_problems([listed[k] for k in keys], limits):
                out.append(f"Part {n}: {problem}")
        return out

    def _processing(self) -> str | None:
        """How the data was processed, as text; what stops it goes to
        `problems`."""
        from civex.workflows.definition import parse_workflow, record_kind

        texts = self.svc.workflow_texts() if self.svc.workflow_texts else {}
        found = []
        for file, text in sorted(texts.items()):
            try:
                wf = parse_workflow(text)
                found.append(rules.processing_of(wf, record_kind(wf)))
            except Exception:  # noqa: BLE001 - a workflow that can't be read
                self.problems.append(
                    f"The workflow in '{file}' can't be read, so it can't be "
                    "described in the deposit."
                )
        if not found:
            self.problems.append("This project has no workflows to describe.")
            return None
        text, problems = rules.render_processing(found)
        self.problems += problems
        return text

    def _write_release(self, doi: str | None) -> None:
        """The release as its download lays it out (its stored files apart),
        with `doi` once one is reserved, flattened for the repository."""
        folder = self.tmp / "release"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        written = self.svc._releases.write_bag(
            self.name,
            folder,
            self._plan,
            access=self._access,
            selection=self._selection,
            doi=doi,
        )
        self._release, self._zipped, self._prefix = package.flatten(written, self._bag)
        with open(folder / "data" / release_rules.RELEASE_JSON, encoding="utf-8") as f:
            self._views = [v["view"] for v in json.load(f).get("views") or []]

    def write_loose(self, doi: str | None) -> None:
        """The files that go beside the zips (they preview at the
        repository). Written again once the DOI is known."""
        if doi:
            self._write_release(doi)
        facts = self.facts if not doi else _with_doi(self.facts, doi)
        out = self.tmp / "loose"
        out.mkdir(exist_ok=True)
        (out / rules.README).write_text(
            rules.render_readme(
                facts,
                self.release.counts,
                self._parts,
                bool(self._dictionary.count("\n") > 1),
                loose_files=self.loose_files,
                processing=bool(self.processing_text),
                split=bool(self.records),
                views=self._views,
            ),
            encoding="utf-8",
        )
        loose = {rules.README: out / rules.README}
        if self._dictionary.count("\n") > 1:
            (out / rules.FIELDS_CSV).write_text(self._dictionary, encoding="utf-8")
            loose[rules.FIELDS_CSV] = out / rules.FIELDS_CSV
        if self.processing_text:
            (out / rules.PROCESSING).write_text(self.processing_text, encoding="utf-8")
            loose[rules.PROCESSING] = out / rules.PROCESSING
        if self.loose_files:
            (out / rules.FILES_INDEX).write_text(
                rules.render_files_index(
                    (key, path, ref.sha256, ref.size)
                    for (key, ref), (path, _) in zip(self._data, self._entries)
                ),
                encoding="utf-8",
            )
            loose[rules.FILES_INDEX] = out / rules.FILES_INDEX
        for member, path in self._release:
            loose[member] = path
        self._loose = loose

    def _bytes(self, index: int, r: range) -> int:
        """The size of the files of zip part `index` (before zipping)."""
        extra = sum(p.stat().st_size for _, p in self._zipped) if index == 0 else 0
        if hasattr(self._entries, "size"):
            return extra + int(self._entries.size(r.start, r.stop))
        return extra + sum(ref.size for _, ref in self._entries[r.start : r.stop])

    def _run(self, r: range) -> Iterator[tuple[str, Any]]:
        """The stored files of one zip part, at their path in it, read as
        they are zipped."""
        if hasattr(self._entries, "run"):
            run = cast(Iterator[tuple[str, Any]], self._entries.run(r.start, r.stop))
        else:
            run = iter(self._entries[r.start : r.stop])
        return ((self._prefix + path, ref) for path, ref in run)

    def listing(self) -> list[rules.PackageFile]:
        files = [rules.PackageFile(k, p.stat().st_size) for k, p in self._loose.items()]
        for key, ref in self._data:
            files.append(rules.PackageFile(key, ref.size))
        for i, (part, r) in enumerate(zip(self._parts, self._ranges)):
            files.append(rules.PackageFile(part, self._bytes(i, r)))
        return files

    def items(self) -> Iterator[_Item]:
        """What is sent, in order: the small ones first, then the files or
        zips, each with a way to make it when it is its turn."""
        for key, path in self._loose.items():
            yield _Item(
                key, path.stat().st_size, functools.partial(_present, key, path)
            )
        for key, ref in self._data:
            yield _Item(key, ref.size, functools.partial(self._loose_file, key, ref))
        for i, (part, r) in enumerate(zip(self._parts, self._ranges)):
            yield _Item(
                part,
                self._bytes(i, r),
                functools.partial(self._zip, part, i, r),
                built=True,
                lookup=functools.partial(self.sources, r),
            )

    @contextmanager
    def _loose_file(
        self, key: str, ref: Any, sources: Any = None, built: OnBuilt | None = None
    ) -> Iterator[UploadFile]:
        on_disk = self.svc._files.local_path(ref.sha256)
        if on_disk is not None:
            yield fingerprint(key, Path(on_disk))
            return
        path = self.tmp / f"file-{ref.sha256[:16]}"  # a bucket: copied through
        try:
            with open(path, "wb") as raw:
                out = _Hashing(raw)
                for chunk in self.svc._files.stream(ref.sha256):
                    out.write(chunk)
            yield UploadFile(
                key, path, out.size, out.md5.hexdigest(), out.sha.hexdigest()
            )
        finally:
            path.unlink(missing_ok=True)

    def sources(self, r: range) -> Any:
        """Where each file of a zip part is on this machine's drive, looked up
        now (in the caller's thread and transaction), so the part can be built
        in another thread touching only the files. None when the files are
        not on a drive here (a bucket): the part is then built in turn."""
        found: dict[str, Path] = {}
        for _, ref in self._run(r):
            sha = ref.sha256
            on_disk = self.svc._files.local_path(sha)
            if on_disk is None:
                return None
            found[sha] = Path(on_disk)
        return _OnDisk(found)

    @contextmanager
    def _zip(
        self,
        part: str,
        index: int,
        r: range,
        sources: Any = None,
        built: OnBuilt | None = None,
    ) -> Iterator[UploadFile]:
        """Zip part `part`: the files stored as they are (they are mostly
        compressed already; deflating them costs the CPU and gains little),
        written front to back and hashed as they are written, so the part is
        read only once more, by the upload."""
        path = self.tmp / part
        try:
            with open(path, "wb") as raw:
                out = _Hashing(raw)
                write_zip(
                    cast(BinaryIO, out),
                    sources or self.svc._files,
                    self._run(r),
                    extra_members=self._zipped if index == 0 else (),
                    on_file=built,
                    compression=zipfile.ZIP_STORED,
                    fixed_date=True,
                )
            yield UploadFile(
                part, path, out.size, out.md5.hexdigest(), out.sha.hexdigest()
            )
        finally:
            path.unlink(missing_ok=True)


OnBuilt = Callable[[int], None]


@dataclass
class _Item:
    """One file of the package: its name, about how big, and how to make it
    (`make(sources, built)`, a context manager giving the `UploadFile`).
    `built`: it is built on the scratch disk (a zip part)."""

    key: str
    size: int
    make: Callable[..., Any]
    built: bool = False
    # For a zip part: where its files are on disk (`_Package.sources`).
    lookup: Callable[[], Any] | None = None


@dataclass
class _Making:
    """An item being made: its zip bytes so far, and the helper thread's
    work when it is built there."""

    item: _Item
    future: Any = None
    built: int = 0

    def add(self, n: int) -> None:
        self.built += n


def _enter(cm: Any) -> tuple[Any, UploadFile]:
    return cm, cm.__enter__()


_SCRATCH_PREFIX = "civex-deposit-"
# A deposit's scratch folder untouched this long was left by a process that
# was stopped (a zip part is written in minutes and sent within hours).
_STALE_SECONDS = 12 * 3600


def _clear_stale(scratch: Path | None) -> None:
    """Remove the scratch folders deposits left when their process was killed
    (they would fill the disk a part at a time, one per stop)."""
    folder = Path(scratch or tempfile.gettempdir())
    now = time.time()
    for old in folder.glob(f"{_SCRATCH_PREFIX}*"):
        try:
            if old.is_dir() and now - old.stat().st_mtime > _STALE_SECONDS:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            continue


# Kept free on the scratch disk beyond the parts being built.
_SCRATCH_MARGIN = 256 * 1024**2


def _room(tmp: Path, items: list[_Item]) -> int:
    """How many zip parts may be built ahead of the one being sent (0 or 1),
    from the scratch disk's free space: two parts at a time when there is room,
    else one; not even one is refused before anything is built."""
    sizes = sorted((int(it.size * 1.01) for it in items if it.built), reverse=True)
    if not sizes:
        return 0
    free = shutil.disk_usage(tmp).free
    if free >= sum(sizes[:2]) + _SCRATCH_MARGIN:
        return 1
    if free >= sizes[0] + _SCRATCH_MARGIN:
        return 0
    raise ValidationError(
        f"There isn't room to build the files to send: the scratch folder has "
        f"{_gb(free)} free and a part needs about {_gb(sizes[0] + _SCRATCH_MARGIN)}."
    )


def _gb(n: int) -> str:
    return f"{n / 1000**3:.1f} GB"


class _OnDisk:
    """The files of one zip part by where they are on disk: what `write_zip`
    asks of a file service, answered without the database."""

    def __init__(self, paths: dict[str, Path]) -> None:
        self._paths = paths

    def local_path(self, sha256: str) -> Path:
        return self._paths[sha256]


class _Hashing:
    """A file being written front to back, with its size, md5 and sha256
    counted as it goes. It cannot seek, so `zipfile` writes each member with
    a data descriptor instead of going back to its header."""

    def __init__(self, f: Any) -> None:
        self._f = f
        self.md5 = hashlib.md5(usedforsecurity=False)
        self.sha = hashlib.sha256()
        self.size = 0

    def write(self, b: Any) -> int:
        self._f.write(b)
        self.md5.update(b)
        self.sha.update(b)
        self.size += len(b)
        return len(b)

    def tell(self) -> int:
        return self.size

    def seek(self, *_: Any) -> int:
        raise OSError("written front to back")

    def seekable(self) -> bool:
        return False

    def flush(self) -> None:
        self._f.flush()


@contextmanager
def _present(key: str, path: Path) -> Iterator[UploadFile]:
    yield fingerprint(key, path)


def part_metadata(
    meta: rules.DepositMetadata, index: int, records: int, dois: list[str | None]
) -> rules.DepositMetadata:
    """Record `index` (from 1) of a deposit split across `records`: its title
    says which part it is, its description says where the rest is, and it is
    related to the others by DOI. One record: the metadata as it is."""
    if records <= 1:
        return meta
    note = rules.part_note(index, records, dois[0] if index > 1 else None)
    return dataclasses.replace(
        meta,
        title=rules.part_title(meta.title, index, records),
        description=f"{meta.description}\n\n{note}".strip(),
        doi=dois[index - 1] if index <= len(dois) else None,
        related=rules.part_relations(index, dois),
    )


def _with_doi(facts: release_rules.CitationFacts, doi: str):  # noqa: ANN202
    return dataclasses.replace(facts, doi=doi)


def fingerprint(key: str, path: Path) -> UploadFile:
    """A file's size, md5 and sha256, read once in blocks."""
    md5, sha = hashlib.md5(usedforsecurity=False), hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while block := f.read(1024 * 1024):
            md5.update(block)
            sha.update(block)
            size += len(block)
    return UploadFile(key, path, size, md5.hexdigest(), sha.hexdigest())


__all__ = [
    "DepositPlan",
    "DepositResult",
    "DepositService",
    "NotAllowedError",
    "fingerprint",
    "part_metadata",
]


def _keep_sent(holder: DepositState | PartState, draft: Draft) -> None:
    """Keep with the record what the target says it sent (`SENT`)."""
    if SENT in draft.extra:
        holder.extra[SENT] = draft.extra[SENT]
