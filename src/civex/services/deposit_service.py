"""Deposit a published release in a research repository, and carry on where a
stopped deposit left off.

`DepositService` builds the package (`domain/deposit.py`: README, tables,
data dictionary, the files zipped, the checksums, the citation and the
release's records in Civex's own format) and sends it through any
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
import tempfile
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from civex.domain import deposit as rules
from civex.domain import permissions
from civex.domain import release as release_rules
from civex.domain.exceptions import NotAllowedError, ValidationError
from civex.domain.permissions import Permissions
from civex.domain.tables import TableSpec
from civex.services.archive import write_zip
from civex.services.deposit_target import (
    GONE,
    DepositError,
    DepositState,
    DepositTarget,
    SentFile,
    UploadFile,
)
from civex.services.release_service import BAG_MANIFEST, ReleaseService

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
    ) -> DepositResult:
        """Make the deposit, or carry on a stopped one (`state`, as `on_state`
        last gave it). With `publish` false it stops at a draft, which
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
            target.account()
            draft = self._draft(target, pkg, state, on_state)
            pkg.meta.doi = draft.doi
            pkg.write_loose(draft.doi)
            total = sum(f.size for f in pkg.listing())
            done = [sum(s.size for s in state.sent.values())]
            for key, make in pkg.items():
                kept = state.sent.get(key)
                if kept is not None:
                    continue
                with make() as file:
                    base = done[0]

                    def moved(n: int, key: str = key, base: int = base) -> None:
                        done[0] += n
                        if on_progress:
                            on_progress(key, done[0], total)

                    checksum = target.upload(draft, file, moved)
                    done[0] = base + file.size
                    state.sent[key] = SentFile(key, file.size, checksum)
                    if on_state:
                        on_state(state)
            if not state.metadata_set:
                target.set_metadata(draft, pkg.meta)
                state.metadata_set = True
                if on_state:
                    on_state(state)
            if not publish:
                return DepositResult(state, False, state.doi, state.draft_url)
            return self._publish(name, target, draft, state, on_state)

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
        draft = state.draft()
        if draft is None or not state.metadata_set:
            raise ValidationError("There is no finished draft to publish.")
        if state.published:
            return self._finish(name, state.doi, state, on_state)
        return self._publish(name, target, draft, state, on_state)

    def discard(self, target: DepositTarget, state: DepositState) -> None:
        """Delete an unpublished draft at the repository. A published deposit
        and its DOI stay for good."""
        self._permissions.require(permissions.RELEASE)
        if state.published:
            raise ValidationError(
                "This deposit is published; its DOI cannot be undone."
            )
        draft = state.draft()
        if draft is not None:
            target.discard(draft)

    # -- steps -------------------------------------------------------------

    def _draft(self, target, pkg, state, on_state):  # noqa: ANN001, ANN202
        draft = state.draft()
        if draft is not None:
            now = target.state(draft)
            if now == "published":
                raise DepositError(
                    "This deposit was published meanwhile; check it at the repository.",
                    GONE,
                )
            if now == "gone":
                state.draft_id = state.draft_url = state.doi = None
                state.extra, state.sent, state.metadata_set = {}, {}, False
                draft = None
        if draft is None:
            draft = target.create(pkg.meta)
        if draft.doi is None:
            draft = target.reserve_doi(draft)
        state.draft_id, state.draft_url = draft.id, draft.url
        state.doi, state.extra = draft.doi, dict(draft.extra)
        if on_state:
            on_state(state)
        return draft

    def _publish(self, name, target, draft, state, on_state):  # noqa: ANN001, ANN202
        done = target.publish(draft)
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
        facts = self._releases.facts(release)
        meta = rules.metadata_from(facts, access=access, embargo_until=embargo_until)
        with tempfile.TemporaryDirectory(
            prefix="civex-deposit-", dir=self._scratch()
        ) as tmp:
            with self._releases.file_access(name) as (files, selection):
                # One table for each kind of record, beside the files.
                selection = dataclasses.replace(selection, tables=[TableSpec()])
                plan = files.plan(selection, fetch=True)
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


class _Package:
    """One release laid out as a deposit: what is in it, and how to make each
    file when it is its turn."""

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
        self.problems = rules.readiness(meta)
        reached = [i for i in plan.items if i.available]
        if not plan.complete:
            missing = len(plan.items) - len(reached)
            self.problems.append(
                f"{missing} file(s) are not on this server yet, so they cannot "
                "be deposited."
            )
        self._entries = files.zip_entries(plan)
        (self.tmp / "tables").mkdir()
        taken: set[str] = set()
        self._tables = [
            (rules.table_name(rel, taken), path)
            for rel, path in files.write_tables(selection, plan, self.tmp / "tables")
        ]
        self._structure = self._read_structure()
        self._dictionary = rules.render_fields_csv(self._structure)
        self.processing_text: str | None = None
        if processing:
            self.processing_text = self._processing()
        # The attached files go as they are when the whole package fits the
        # repository's limit on files; else zipped in parts.
        others = (
            4  # README, manifest, release.json, CITATION.cff
            + 1  # the copy of the records
            + len(self._tables)
            + (1 if self._dictionary.count("\n") > 1 else 0)
            + (1 if self.processing_text else 0)
        )
        self.loose_files = svc.loose is not False and rules.files_go_loose(
            others + 1,
            len(self._entries),
            limits,  # + files-index.csv
        )
        self._ranges: list[range] = []
        self._parts: list[str] = []
        self._data: list[tuple[str, Any]] = []  # loose: (name, FileRef)
        if self.loose_files:
            used = {k.lower() for k, _ in self._tables}
            self._data = [
                (rules.flat_name(path, used), ref) for path, ref in self._entries
            ]
        elif self._entries:
            total = sum(ref.size for _, ref in self._entries)
            limit = limits.max_files or 1000
            self._ranges = rules.split_parts(
                [ref.size for _, ref in self._entries],
                rules.part_size_for(total, max(limit - 20, 1), svc.part_bytes),
            )
            self._parts = [
                rules.part_name(i + 1, len(self._ranges))
                for i in range(len(self._ranges))
            ]
        self._loose: dict[str, Path] = {}
        self.write_loose(None)
        self.problems += rules.fit_problems(self.listing(), limits)

    def _processing(self) -> str | None:
        """How the data was processed, as text; what stops it goes to
        `problems`."""
        from civex.workflows.definition import parse_workflow

        texts = self.svc.workflow_texts() if self.svc.workflow_texts else {}
        found = []
        for file, text in sorted(texts.items()):
            try:
                found.append(rules.processing_of(parse_workflow(text)))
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

    def _read_structure(self) -> dict[str, Any]:
        with self.svc._releases.open_bundle(self.name) as (_, f):
            with zipfile.ZipFile(f) as zf:
                if release_rules.STRUCTURE_JSON in zf.namelist():
                    return json.loads(zf.read(release_rules.STRUCTURE_JSON))
        return {}

    def write_loose(self, doi: str | None) -> None:
        """The small files that go beside the zips (they preview at the
        repository). Written again once the DOI is known."""
        facts = self.facts if not doi else _with_doi(self.facts, doi)
        out = self.tmp / "loose"
        out.mkdir(exist_ok=True)
        (out / rules.README).write_text(
            rules.render_readme(
                facts,
                self.release.counts,
                [k for k, _ in self._tables],
                self._parts,
                bool(self._dictionary.count("\n") > 1),
                loose_files=self.loose_files,
                processing=bool(self.processing_text),
            ),
            encoding="utf-8",
        )
        loose = {rules.README: out / rules.README}
        if self._dictionary.count("\n") > 1:
            (out / rules.FIELDS_CSV).write_text(self._dictionary, encoding="utf-8")
            loose[rules.FIELDS_CSV] = out / rules.FIELDS_CSV
        for key, path in self._tables:
            loose[key] = path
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
        for member, path in self.svc._releases.write_bag(
            self.name, out, self._plan, doi=doi
        ):
            loose[member] = path
        copy = out / rules.COPY_NAME
        if not copy.exists():
            # The records in Civex's own format, from the allowlist: the
            # release's bundle itself is not sent as it is.
            with self.svc._releases.open_bundle(self.name) as (_, source):
                with (
                    zipfile.ZipFile(source) as src,
                    zipfile.ZipFile(copy, "w", zipfile.ZIP_DEFLATED) as dst,
                ):
                    rules.public_copy(src, dst)
        loose[rules.COPY_NAME] = copy
        self._loose = loose

    def listing(self) -> list[rules.PackageFile]:
        files = [rules.PackageFile(k, p.stat().st_size) for k, p in self._loose.items()]
        for key, ref in self._data:
            files.append(rules.PackageFile(key, ref.size))
        for part, r in zip(self._parts, self._ranges):
            files.append(
                rules.PackageFile(part, sum(self._entries[i][1].size for i in r))
            )
        return files

    def items(self) -> Iterator[tuple[str, Callable[[], Any]]]:
        """(key, a way to make that file) in the order they are sent: the small
        ones first, then the zips."""
        for key, path in self._loose.items():
            yield key, functools.partial(_present, key, path)
        for key, ref in self._data:
            yield key, functools.partial(self._loose_file, key, ref)
        for part, r in zip(self._parts, self._ranges):
            yield part, functools.partial(self._zip, part, r)

    @contextmanager
    def _loose_file(self, key: str, ref: Any) -> Iterator[UploadFile]:
        on_disk = self.svc._files.local_path(ref.sha256)
        if on_disk is not None:
            yield fingerprint(key, Path(on_disk))
            return
        path = self.tmp / f"file-{ref.sha256[:16]}"  # a bucket: copied through
        try:
            with open(path, "wb") as out:
                for chunk in self.svc._files.stream(ref.sha256):
                    out.write(chunk)
            yield fingerprint(key, path)
        finally:
            path.unlink(missing_ok=True)

    @contextmanager
    def _zip(self, part: str, r: range) -> Iterator[UploadFile]:
        path = self.tmp / part
        try:
            write_zip(
                path,
                self.svc._files,
                [self._entries[i] for i in r],
            )
            yield fingerprint(part, path)
        finally:
            path.unlink(missing_ok=True)


@contextmanager
def _present(key: str, path: Path) -> Iterator[UploadFile]:
    yield fingerprint(key, path)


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
    "BAG_MANIFEST",
    "DepositPlan",
    "DepositResult",
    "DepositService",
    "NotAllowedError",
    "fingerprint",
]
