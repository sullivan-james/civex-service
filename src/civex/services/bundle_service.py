"""Writing a project's bundle and reading one into a project.

One rule for `civex bundle export|import`, `GET /bundle`, `POST /bundle/import`
and the app. A bundle (`domain/bundle.py`) is a zip: `bundle.json`,
`records.jsonl` written a page of records at a time, the stored files its
records cite (optional), and the project's workflows with the text files of
their folders. Without the records (`include_records` false) a bundle is the
project's design: its schemas, its collections (empty) and its workflows.

Reading one in: schemas by name (one already here only gains the fields it
lacks), collections by name (one already here is reused), records by id (one
already here, live or deleted, is left as it is), each record through
`RecordService.add` so it is checked, in the history and synced like any
other, and the whole import is one event in Activity. A record is written
only once the record it sits inside and the records it references are here,
whatever order the bundle lists them in; one whose parent or target never
arrives is reported, not half written. Files are stored through the file
service, so placement and de-duplication apply, and a file whose bytes don't
hash to their name is refused.
"""

from __future__ import annotations

import itertools
import json
import shutil
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Protocol

from civex import __version__
from civex.domain import bundle as spec
from civex.domain import units
from civex.domain.field_descriptors import COMPUTED_DTYPES
from civex.domain.bundle import (
    BundleError,
    BundleFiles,
    ExportOptions,
    Manifest,
    RecordLine,
)
from civex.domain.exceptions import (
    AlreadyExistsError,
    CivexError,
    NotFoundError,
    ValidationError,
    VolumeUnavailableError,
)
from civex.domain.file_types import kind_of
from civex.domain.query import RecordQuery
from civex.domain.release import RELEASE_JSON
from civex.domain.release_rules import OMITTED_FILES, RULES_JSON
from civex.services.collection_service import CollectionService
from civex.services.file_service import FileService
from civex.services.progress import Progress
from civex.services.record_service import MAX_REPORTED, MAX_TRAIL_DEPTH, RecordService
from civex.services.schema_service import SchemaService
from civex.services.workflow_service import WorkflowService
from civex.workflows.definition import parse_workflow, set_enabled_text

# Records written per commit while importing: a commit per record made a large
# import dominated by fsyncs.
IMPORT_BATCH = 1000
_CHUNK = 1024 * 1024


# Restrictions that can name other fields, set once every field exists.
_DEFERRED_RESTRICTIONS = ("filename_template", "from_filename")


class RecordSource(Protocol):
    """What a bundle is written from instead of the project as it is now: a
    release's capture (`release_capture.CapturedRecords`). The kinds in the
    bundle's own form, the collections (objects with `id`, `name`,
    `description`, `scope`, `timezone`) and the records a page at a time
    (`RecordDTO`s with values keyed by field name, as kept)."""

    def schemas(self) -> list[dict[str, Any]]: ...

    def collections(self) -> list[Any]: ...

    def total(self) -> int: ...

    def pages(self) -> Iterator[list[Any]]: ...


class CaptureTarget(Protocol):
    """Where `BundleService.copy_selection` copies the records it would write
    (`LocalReleaseCaptureRepository`), each as one statement in the database."""

    def copy_collections(
        self, capture_id: uuid.UUID, dataset_ids: list[uuid.UUID]
    ) -> None: ...

    def copy_ids(self, capture_id: uuid.UUID, ids: list[uuid.UUID]) -> None: ...

    def copy_query(self, capture_id: uuid.UUID, query: Any) -> None: ...

    def copy_above(self, capture_id: uuid.UUID, depth: int) -> None: ...

    def copy_below(self, capture_id: uuid.UUID, depth: int) -> None: ...

    def dataset_ids(self, capture_id: uuid.UUID) -> set[uuid.UUID]: ...


@dataclass
class BundlePlan:
    """What a bundle would (or does) hold."""

    schemas: int = 0
    collections: list[str] = field(default_factory=list)
    records: int = 0
    files: int = 0
    file_bytes: int = 0
    # Files cited by the records but on no reachable drive here.
    files_unreachable: int = 0
    # Of those, files a server this project follows said it hasn't got either
    # (the device that added them hasn't uploaded them).
    files_not_on_server: int = 0
    workflows: int = 0
    include_files: bool = True
    # What the release rules left out: files and bytes by kind of file, why,
    # and the largest file kept.
    omitted_files: int = 0
    omitted_bytes: int = 0
    omitted_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    omitted_by_reason: dict[str, int] = field(default_factory=dict)
    kept_by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    largest_file: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemas": self.schemas,
            "collections": list(self.collections),
            "records": self.records,
            "files": self.files,
            "file_bytes": self.file_bytes,
            "files_unreachable": self.files_unreachable,
            "files_not_on_server": self.files_not_on_server,
            "workflows": self.workflows,
            "include_files": self.include_files,
            "omitted_files": self.omitted_files,
            "omitted_bytes": self.omitted_bytes,
            "omitted_by_kind": self.omitted_by_kind,
            "omitted_by_reason": self.omitted_by_reason,
            "kept_by_kind": self.kept_by_kind,
            "largest_file": self.largest_file,
        }


@dataclass
class Skipped:
    """A record (or workflow) the import left out, and why."""

    id: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"id": self.id, "reason": self.reason}


@dataclass
class ImportResult:
    schemas_new: int = 0
    schemas_existing: list[str] = field(default_factory=list)
    collections_new: int = 0
    collections_existing: list[str] = field(default_factory=list)
    records_added: int = 0
    records_existing: int = 0
    records_skipped: int = 0
    skipped: list[Skipped] = field(default_factory=list)
    files_added: int = 0
    # Files the records cite that the bundle did not carry and this project
    # hasn't got: the records keep citing them, and their location says so.
    files_missing: int = 0
    # Files in the bundle whose bytes don't hash to their name: not stored.
    files_refused: int = 0
    workflows: int = 0
    # Text files of the workflows' folders (their scripts) written.
    workflow_files: int = 0
    # Workflow definitions the bundle carried that were not
    # installed because the host doesn't allow installing code (`install_code`
    # false): counted, never written.
    workflows_dropped: int = 0
    members_skipped: list[Skipped] = field(default_factory=list)

    def note(self, record_id: str, reason: str) -> None:
        self.records_skipped += 1
        if len(self.skipped) < MAX_REPORTED:
            self.skipped.append(Skipped(record_id, reason))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemas_new": self.schemas_new,
            "schemas_existing": list(self.schemas_existing),
            "collections_new": self.collections_new,
            "collections_existing": list(self.collections_existing),
            "records_added": self.records_added,
            "records_existing": self.records_existing,
            "records_skipped": self.records_skipped,
            "skipped": [s.to_dict() for s in self.skipped],
            "files_added": self.files_added,
            "files_missing": self.files_missing,
            "files_refused": self.files_refused,
            "workflows": self.workflows,
            "workflow_files": self.workflow_files,
            "workflows_dropped": self.workflows_dropped,
            "members_skipped": [s.to_dict() for s in self.members_skipped],
        }


class BundleService:
    def __init__(
        self,
        schema_svc: SchemaService,
        collection_svc: CollectionService,
        record_svc: RecordService,
        file_svc: FileService,
        commit: Callable[[], None],
        civex_dir: Path | None,
        batch: Callable[..., Any] | None = None,
        after_bulk_write: Callable[[], None] | None = None,
    ) -> None:
        self._schemas = schema_svc
        self._datasets = collection_svc
        self._records = record_svc
        self._files = file_svc
        self._commit = commit
        self._civex_dir = civex_dir
        # `history_svc.batch`: everything an import writes is one event.
        self._batch = batch
        # The ids of the records the last walk chose (a query's or exactly
        # some), None when it took whole collections.
        self.written_ids: list[uuid.UUID] | None = None
        # The project's workflows (`WorkflowService`), set by the context: a
        # host keeps them in the project's library (`workflows_in_library`),
        # not in `_civex/workflows`, so a bundle reads and writes them through
        # the service there. The text files of each workflow's folder go
        # through it everywhere.
        self.workflows: WorkflowService | None = None
        self.workflows_in_library = False
        # Injected by the context when this project follows a server: fetches
        # files not on a drive here (`SyncService.fetch_files`), so an export
        # from a computer that downloads files when opened carries them.
        self.fetch_missing: Callable[[list[str]], Any] | None = None
        # Injected by the context: this project's id (`sync_meta.project_id`),
        # written into every bundle, and where a copy records its origin.
        self.project_id: Callable[[], uuid.UUID] | None = None
        self.set_derived_from: Callable[[dict[str, Any]], None] | None = None
        self._cited: dict[str, int] = {}

        # `index_svc.after_bulk_write`: the planner's statistics, refreshed
        # once the records are in.
        self._after_bulk_write = after_bulk_write

    # -- export ------------------------------------------------------------

    def plan_export(self, options: ExportOptions | None = None) -> BundlePlan:
        """What `export` would write, without writing it: the same walk over
        the records, so the counts can't disagree."""
        options = options or ExportOptions()
        plan, _, _ = self._walk(options, sink=None)
        return plan

    def export(
        self,
        path: Path,
        options: ExportOptions | None = None,
        progress: Progress | None = None,
        source: RecordSource | None = None,
    ) -> BundlePlan:
        """Write the bundle to `path` and say what went in. With a `source`
        (a release's capture) its kinds, collections and records are written
        instead of the project's own as they are now."""
        options = options or ExportOptions()
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            plan, schemas, collections = self._walk(
                options, sink=zf, progress=progress, source=source
            )
            refs = self._cited  # set by _walk
            missing: list[str] = []
            absent: set[str] = set()
            if options.include_files and refs:
                if progress:
                    progress.phase("Adding files", len(refs), plan.file_bytes)
                written = 0
                for sha, size in refs.items():
                    if not self.write_file(zf, sha) and not self._fetched_then_written(
                        zf, sha, absent
                    ):
                        missing.append(sha)
                    written += 1
                    if progress:
                        progress.advance(written)
                        progress.add_bytes(size)
            plan.files_unreachable = len(missing)
            plan.files_not_on_server = len(absent.intersection(missing))
            workflows = self._write_workflows(zf) if options.include_workflows else 0
            plan.workflows = workflows
            manifest = Manifest(
                format=spec.FORMAT,
                civex_version=__version__,
                exported_at=datetime.now(timezone.utc).isoformat(),
                schemas=schemas,
                collections=collections,
                records=plan.records,
                files=BundleFiles(
                    included=options.include_files,
                    count=plan.files - len(missing) if options.include_files else 0,
                    bytes=plan.file_bytes,
                    missing=missing,
                ),
                workflows=workflows,
                project_id=str(self.project_id()) if self.project_id else None,
            )
            zf.writestr(spec.MANIFEST, json.dumps(manifest.to_dict(), indent=1))
        return plan

    def _walk(
        self,
        options: ExportOptions,
        sink: zipfile.ZipFile | None,
        progress: Progress | None = None,
        source: RecordSource | None = None,
    ) -> tuple[BundlePlan, list[dict[str, Any]], list[dict[str, Any]]]:
        """Count (and, with a `sink`, write) the records: one pass, a page at a
        time. Sets `self._cited` to the files they cite (sha -> size)."""
        plan = BundlePlan(include_files=options.include_files)
        rules = options.rules
        schemas = self._export_schemas() if source is None else source.schemas()
        if rules is not None:
            schemas = self._without_left_out(schemas, rules)
        plan.schemas = len(schemas)
        chosen = (
            self._chosen_records(options.query, options.record_ids, options.below)
            if source is None
            and options.include_records
            and (options.query is not None or options.record_ids is not None)
            else None
        )
        self.written_ids = [r.id for r in chosen] if chosen is not None else None
        # Without the records a bundle still names its collections (empty): a
        # project's design is its kinds, its collections and its workflows.
        datasets: list[Any] = (
            source.collections()
            if source is not None
            else self._selected_collections(options, chosen)
        )
        collections = [
            {
                "id": str(d.id),
                "name": d.name,
                "description": d.description,
                "scope": d.scope,
                "timezone": d.timezone,
            }
            for d in datasets
        ]
        plan.collections = [d.name for d in datasets]
        cited: dict[str, int] = {}
        omitted_seen: set[str] = set()
        notes = (
            tempfile.TemporaryFile()
            if rules is not None and sink is not None and options.include_records
            else None
        )
        total = (
            0
            if not options.include_records
            else source.total()
            if source is not None
            else len(chosen)
            if chosen is not None
            else sum(d.record_count for d in datasets)
        )
        if progress:
            progress.phase("Writing records", total)
        out = (
            sink.open(spec.RECORDS, "w", force_zip64=True)
            if sink and options.include_records
            else None
        )
        try:
            names = {d.id: d.name for d in datasets}
            pages: Iterator[list[Any]] = (
                iter(())
                if not options.include_records
                else source.pages()
                if source is not None
                else self._pages(datasets, chosen)
            )
            for page in pages:
                for record in page:
                    data = spec.plain_data(record.data)
                    if rules is not None:
                        data, left = rules.apply(
                            data, record.schema_name, str(record.id)
                        )
                        for o in left:
                            if notes is not None:
                                notes.write(
                                    (
                                        json.dumps(o.to_dict(), ensure_ascii=False)
                                        + "\n"
                                    ).encode("utf-8")
                                )
                            plan.omitted_by_reason[o.reason] = (
                                plan.omitted_by_reason.get(o.reason, 0) + 1
                            )
                            if o.sha256 not in omitted_seen:
                                omitted_seen.add(o.sha256)
                                plan.omitted_files += 1
                                plan.omitted_bytes += o.size
                                _add(plan.omitted_by_kind, o.filename, o.size)
                    for ref in spec.file_refs(data):
                        if ref["sha256"] not in cited:
                            _add(
                                plan.kept_by_kind,
                                str(ref.get("filename") or ""),
                                int(ref.get("size") or 0),
                            )
                            plan.largest_file = max(
                                plan.largest_file, int(ref.get("size") or 0)
                            )
                        cited.setdefault(ref["sha256"], int(ref.get("size") or 0))
                    if out is not None:
                        line = RecordLine(
                            id=record.id,
                            collection=names[record.dataset_id],
                            schema=record.schema_name,
                            parent=record.parent_record_id,
                            data=data,
                            created_at=record.created_at.isoformat(),
                            updated_at=record.updated_at.isoformat(),
                        )
                        out.write((line.to_json() + "\n").encode("utf-8"))
                plan.records += len(page)
                if progress:
                    progress.advance(plan.records)
        finally:
            if out is not None:
                out.close()
        if sink is not None and rules is not None and options.include_records:
            # What was left out, and the rules, are part of the release (and of
            # its hash): two releases made by different rules differ.
            if notes is not None and notes.tell():
                notes.seek(0)
                with sink.open(OMITTED_FILES, "w", force_zip64=True) as member:
                    shutil.copyfileobj(notes, member)
            sink.writestr(RULES_JSON, json.dumps(rules.to_dict(), sort_keys=True))
        if notes is not None:
            notes.close()
        plan.files = len(cited)
        plan.file_bytes = sum(cited.values())
        if options.include_files and sink is None:
            plan.files_unreachable = sum(
                1 for sha in cited if not self._files.exists(sha)
            )
        self._cited = cited
        if options.include_workflows:
            plan.workflows = len(self._workflow_stems())
        return plan, schemas, collections

    @staticmethod
    def _without_left_out(
        schemas: list[dict[str, Any]], rules: Any
    ) -> list[dict[str, Any]]:
        out = []
        for s in schemas:
            gone = {
                f["name"]
                for f in s["fields"]
                if rules.drops_field(s["name"], f["name"])
            }
            out.append(
                s
                | {
                    "fields": [f for f in s["fields"] if f["name"] not in gone],
                    "unique_keys": [
                        k
                        for k in s.get("unique_keys") or []
                        if not gone.intersection(k)
                    ],
                }
            )
        return out

    def _pages(self, datasets, chosen: list[Any] | None) -> Iterator[list[Any]]:
        """The records to write, a page at a time: the chosen ones (the records
        above them first), else every record of each collection."""
        if chosen is not None:
            for at in range(0, len(chosen), 500):
                yield chosen[at : at + 500]
            return
        for dataset in datasets:
            # As kept: the bundle holds the records, and asks no drive where
            # a file is.
            yield from self._records.stream_records(
                RecordQuery(collection=dataset.name), as_stored=True
            )

    def _chosen_records(
        self, query: Any, record_ids: list[str] | None, below: bool = False
    ) -> list[Any]:
        """The records a query lists (or exactly these), with every record
        above them (so each has its parent in the bundle), parents first,
        and with `below` every record beneath them too. A few queries per
        page of records and one per level above and beneath them."""
        listed = (
            self._records.get_many(record_ids, as_stored=True)
            if record_ids is not None
            else [
                r
                for page in self._records.stream_records(query, as_stored=True)
                for r in page
            ]
        )
        trails = self._records.ancestor_trails(listed)
        seen: set[Any] = set()
        out: list[Any] = []
        for record in listed:
            for above in trails.get(record.id, []):
                if above.id not in seen:
                    seen.add(above.id)
                    out.append(above)
        for record in listed:
            if record.id not in seen:
                seen.add(record.id)
                out.append(record)
        if below:
            for record in self._records.beneath(listed, as_stored=True):
                if record.id not in seen:
                    seen.add(record.id)
                    out.append(record)
        return out

    def copy_selection(
        self, options: ExportOptions, into: CaptureTarget, capture_id: uuid.UUID
    ) -> tuple[list[dict[str, Any]], list[Any]]:
        """Copy the records `export` would write for `options` into a release's
        capture, as they are (`_chosen_records` and `_pages`' rule, each step
        one statement in the database, so nothing is held in memory however
        many records there are). Returns the kinds as `export` writes them and
        the collections it would write, in its order."""
        schemas = self._export_schemas()
        if options.query is None and options.record_ids is None:
            datasets = self._selected_collections(options)
            into.copy_collections(capture_id, [d.id for d in datasets])
            return schemas, datasets
        if options.record_ids is not None:
            ids: dict[uuid.UUID, None] = {}
            for raw in options.record_ids:  # as `get_many` reads them, each once
                try:
                    ids[uuid.UUID(raw)] = None
                except (ValueError, AttributeError, TypeError):
                    continue
            into.copy_ids(capture_id, list(ids))
        elif options.query is not None:
            into.copy_query(capture_id, self._records.resolve(options.query))
        # Beneath first: both start from the chosen records (level 0), and
        # going up moves a chosen record that is above another one out of it.
        if options.below:
            into.copy_below(capture_id, MAX_TRAIL_DEPTH)
        into.copy_above(capture_id, MAX_TRAIL_DEPTH)
        used = into.dataset_ids(capture_id)
        every = self._datasets.list_all(with_count=False)
        if used - {d.id for d in every}:
            raise ValidationError(
                "A record this release needs (one above those chosen) is in a "
                "collection that has been deleted: restore it, or leave that "
                "record out"
            )
        return schemas, [d for d in every if d.id in used]

    def _selected_collections(self, options: ExportOptions, chosen=None):
        every = self._datasets.list_all(with_count=True)
        if chosen is not None:
            used = {r.dataset_id for r in chosen}
            return [d for d in every if d.id in used]
        if options.collections is None:
            return every
        by_name = {d.name: d for d in every}
        missing = [n for n in options.collections if n not in by_name]
        if missing:
            raise NotFoundError(f"Collection '{missing[0]}' not found")
        return [by_name[n] for n in options.collections]

    def _export_schemas(self) -> list[dict[str, Any]]:
        schemas = self._schemas.list_all()
        names = {s.id: s.name for s in schemas}
        return spec.sort_schemas(
            [
                {
                    "id": str(s.id),
                    "name": s.name,
                    "label": s.label,
                    "description": s.description,
                    "term": s.term,
                    "parent": names.get(s.parent_id) if s.parent_id else None,
                    "display_template": s.display_template,
                    "unique_keys": s.unique_key_names,
                    "charts": s.charts,
                    "fields": [
                        {
                            "id": str(f.id),
                            "name": f.name,
                            "label": f.label,
                            "description": f.description,
                            "term": f.term,
                            "type": f.dtype,
                            "required": f.required,
                            "restrictions": f.restrictions,
                            "default_value": f.default_value,
                        }
                        for f in s.fields
                    ],
                }
                for s in schemas
            ]
        )

    def stream_file(self, sha: str) -> Iterator[bytes] | None:
        """A stored file's bytes in chunks (an empty file is one empty chunk),
        or None when they can't be read here (on no drive, or one that isn't
        reachable). Readable means the first chunk was read."""
        try:
            chunks = self._files.stream(sha)
            first = next(chunks, b"")
        except (FileNotFoundError, OSError, VolumeUnavailableError):
            return None
        return itertools.chain([first], chunks)

    def _fetched_then_written(
        self, zf: zipfile.ZipFile, sha: str, absent: set[str]
    ) -> bool:
        """A file on no drive here, downloaded from the server this project
        follows (when it follows one), then written. `absent` collects those
        the server hasn't got either."""
        if self.fetch_missing is None:
            return False
        try:
            report = self.fetch_missing([sha])
        except Exception:  # noqa: BLE001 — unreachable server: left out, as before
            return False
        absent.update(getattr(report, "absent", None) or [])
        return self.write_file(zf, sha)

    def write_file(self, zf: zipfile.ZipFile, sha: str) -> bool:
        """Copy one stored file into the bundle, uncompressed (media rarely
        compresses, and this keeps the import a plain copy). False when its
        bytes can't be read here (on no drive, or one that isn't reachable)."""
        try:
            chunks = self._files.stream(sha)
            first = next(chunks, b"")
        except (FileNotFoundError, OSError, VolumeUnavailableError):
            return False
        info = zipfile.ZipInfo(spec.FILES_DIR + sha)
        info.compress_type = zipfile.ZIP_STORED
        try:
            with zf.open(info, "w", force_zip64=True) as out:
                out.write(first)
                for chunk in chunks:
                    out.write(chunk)
        except (FileNotFoundError, OSError, VolumeUnavailableError):
            return False
        return True

    @staticmethod
    def _members(directory: Path, suffixes: tuple[str, ...]) -> list[Path]:
        if not directory.exists():
            return []
        return sorted(
            p
            for p in directory.iterdir()
            if p.is_file()
            and p.suffix.lower() in suffixes
            and spec.member_name_problem(p.name, suffixes) is None
        )

    def _workflow_stems(self) -> list[str]:
        """The workflows a bundle carries: the library's on a host, else the
        files of `_civex/workflows`."""
        if self.workflows_in_library and self.workflows is not None:
            return [Path(i["filename"]).stem for i in self.workflows.list_raw()]
        if self._civex_dir is None:
            return []
        return [
            p.stem
            for p in self._members(
                self._civex_dir / "workflows", spec.WORKFLOW_SUFFIXES
            )
        ]

    def _write_workflows(self, zf: zipfile.ZipFile) -> int:
        """Write the workflows, each with the text files of its own folder
        (`steps/<workflow>/...`); returns how many workflows went in."""
        stems: list[str] = []
        if self.workflows_in_library and self.workflows is not None:
            for item in self.workflows.list_raw():
                zf.writestr(spec.WORKFLOWS_DIR + item["filename"], item["content"])
                stems.append(Path(item["filename"]).stem)
        elif self._civex_dir is not None:
            for p in self._members(
                self._civex_dir / "workflows", spec.WORKFLOW_SUFFIXES
            ):
                zf.write(p, spec.WORKFLOWS_DIR + p.name)
                stems.append(p.stem)
        if self.workflows is not None:
            for stem in stems:
                for path in self.workflows.list_files(stem):
                    if not path.startswith(spec.STEPS_DIR):
                        continue
                    try:
                        text = self.workflows.read_script(path)
                    except ValidationError:
                        continue  # not a text file: a bundle carries text only
                    if text is not None:
                        zf.writestr(path, text)
        return len(stems)

    # -- import ------------------------------------------------------------

    def inspect(self, path: Path) -> Manifest:
        """What a bundle holds, read before deciding to import it."""
        with self._open(path) as zf:
            return self._manifest(zf)

    def import_bundle(
        self,
        path: Path,
        progress: Progress | None = None,
        label: str | None = None,
        *,
        install_code: bool = True,
        workflows_off: bool = False,
        copy: bool = False,
    ) -> ImportResult:
        """Read a bundle into this project. See the module docstring for what
        is new, what is reused and what is left out. With `install_code`
        false (a host that runs no workflows of its own) the
        bundle's workflow definitions are counted in the result
        but never written. With `workflows_off` each workflow arrives switched
        off: a copy of another project's design must not start runs here
        until a person switches them on.

        With `copy` this project is being made as a copy of the bundle's (a
        new project read from another's bundle or release): it records where
        it came from (`derived_from`: the bundle's `project_id` and, for a
        release, its name). This project keeps its own id."""
        result = ImportResult()
        with self._open(path) as zf:
            manifest = self._manifest(zf)
            # (asked before anything is read in, recorded once all of it is)
            origin = self._origin(zf, manifest) if copy else None
            if self._batch is not None:
                with self._batch("import", label or path.name):
                    self._import(
                        zf, manifest, result, progress, install_code, workflows_off
                    )
            else:
                self._import(
                    zf, manifest, result, progress, install_code, workflows_off
                )
        if origin is not None and self.set_derived_from is not None:
            self.set_derived_from(origin)
        if self._after_bulk_write is not None and result.records_added:
            self._after_bulk_write()
        return result

    def _origin(self, zf: zipfile.ZipFile, manifest: Manifest) -> dict[str, Any]:
        """Where a copy made from this bundle comes from (`derived_from`, set
        by `import_bundle` once the copy is whole: the one place a project's
        origin is set). A bundle of this very project is refused."""
        ours = str(self.project_id()) if self.project_id else None
        if manifest.project_id is not None and manifest.project_id == ours:
            raise ValidationError(
                "This bundle is of this project: a copy is made into a new one"
            )
        return {"project_id": manifest.project_id, "release": _release_name(zf)}

    def add_design(
        self, schemas: list[dict[str, Any]], collections: list[dict[str, Any]]
    ) -> ImportResult:
        """Make what these design entries (as a bundle's manifest has them)
        hold that this project lacks, the way reading a bundle does: a schema
        already here only gains the fields it lacks. What `DesignService`
        adds goes through here, so a design applied and one read in from a
        bundle can't come out different."""
        result = ImportResult()
        self._import_schemas(schemas, result)
        self._import_collections(collections, result)
        return result

    def _import(
        self,
        zf: zipfile.ZipFile,
        manifest: Manifest,
        result: ImportResult,
        progress: Progress | None,
        install_code: bool,
        workflows_off: bool = False,
    ) -> None:
        self._check_units(manifest.schemas)
        self._import_schemas(manifest.schemas, result)
        self._import_collections(manifest.collections, result)
        if spec.RECORDS in zf.namelist():
            self._import_records(zf, manifest, result, progress)
        self._import_members(zf, result, install_code, workflows_off)

    def _check_units(self, schemas: list[dict[str, Any]]) -> None:
        """A field already here that the bundle names takes its values: in
        another unit they would be read in this one, since nothing is
        converted (`units.stamp_differs`: a value with no unit included). Such
        a bundle is refused, before anything is written."""
        for s in schemas:
            try:
                here = {f.name: f for f in self._schemas.get(s["name"]).fields}
            except NotFoundError:
                continue
            for f in s.get("fields", []):
                mine = here.get(f["name"])
                if mine is None or f["type"] in COMPUTED_DTYPES:
                    continue
                theirs = units.stamp_of(f.get("restrictions"))
                if units.stamp_differs(theirs, mine.restrictions):
                    raise ValidationError(
                        f"'{s['name']}.{f['name']}' is in "
                        f"{units.shown(units.stamp_of(mine.restrictions))} here "
                        f"but in {units.shown(theirs)} in the bundle, and "
                        "nothing is converted: give them the same unit, or "
                        "rename one, before reading it in"
                    )

    def _import_formulas(self, fields: list[tuple[str, dict[str, Any]]]) -> None:
        """Add formula fields once every other field exists: a round adds each
        whose fields are all there now (one may read another formula), and a
        round that adds none raises the first one's reason."""
        waiting = list(fields)
        while waiting:
            left: list[tuple[str, dict[str, Any]]] = []
            problem: ValidationError | None = None
            for schema_name, f in waiting:
                try:
                    self._schemas.add_field(
                        schema_name,
                        f["name"],
                        f["type"],
                        restrictions=f.get("restrictions") or {},
                        label=f.get("label"),
                        description=f.get("description"),
                        term=f.get("term"),
                        id=_id_of(f),
                        allow_legacy_name=True,
                        auto_name=False,
                    )
                    self._commit()
                except AlreadyExistsError:
                    continue
                except ValidationError as e:
                    left.append((schema_name, f))
                    problem = problem or e
            if len(left) == len(waiting):
                assert problem is not None
                raise problem
            waiting = left

    def _import_schemas(
        self, schemas: list[dict[str, Any]], result: ImportResult
    ) -> None:
        """The bundle's schemas and fields, restrictions and defaults included.
        One already here is reported and only gains fields it lacks. Name
        templates, and a file field's `filename_template`, can name fields
        defined later (or, through a reference, on another schema), so they are
        set once every schema and field exists. So are formula fields, which
        can read fields of the records above and of linked records, and each
        other: they are added last, in rounds, until every one that can be
        has been."""
        created: set[str] = set()
        formula_fields: list[tuple[str, dict[str, Any]]] = []
        deferred: list[tuple[str, dict[str, Any]]] = []
        for s in spec.sort_schemas(schemas):
            try:
                self._schemas.create(
                    s["name"],
                    description=s.get("description"),
                    parent=s.get("parent"),
                    label=s.get("label"),
                    term=s.get("term"),
                    id=_id_of(s),
                    # A bundle from before slug validation reads back as it was.
                    allow_legacy_name=True,
                )
                self._commit()
                created.add(s["name"])
            except AlreadyExistsError:
                result.schemas_existing.append(s["name"])
            for f in s.get("fields", []):
                if f["type"] in COMPUTED_DTYPES:
                    formula_fields.append((s["name"], f))
                    continue
                restrictions = {
                    k: v
                    for k, v in (f.get("restrictions") or {}).items()
                    if k not in _DEFERRED_RESTRICTIONS
                }
                try:
                    self._schemas.add_field(
                        s["name"],
                        f["name"],
                        f["type"],
                        required=f.get("required", False),
                        restrictions=restrictions,
                        default_value=f.get("default_value"),
                        label=f.get("label"),
                        description=f.get("description"),
                        term=f.get("term"),
                        id=_id_of(f),
                        allow_legacy_name=True,
                        auto_name=False,  # the bundle says what the name rule is
                    )
                    self._commit()
                except AlreadyExistsError:
                    continue
                if any(
                    (f.get("restrictions") or {}).get(k) for k in _DEFERRED_RESTRICTIONS
                ):
                    deferred.append((s["name"], f))
        # Each of these can name a field listed after it (a `from_filename` rule
        # reads a file field that may come later in the bundle), so they are set
        # once every field exists.
        for schema_name, f in deferred:
            self._schemas.update_field(
                schema_name, f["name"], restrictions=f["restrictions"]
            )
            self._commit()
        self._import_formulas(formula_fields)
        for s in schemas:
            if s["name"] in created and s.get("display_template"):
                self._schemas.update(s["name"], display_template=s["display_template"])
                self._commit()
        for s in schemas:
            if s["name"] in created and s.get("unique_keys"):
                self._schemas.set_unique_keys(s["name"], s["unique_keys"])
                self._commit()
        for s in schemas:
            if s["name"] in created and s.get("charts"):
                try:
                    self._schemas.set_charts(s["name"], s["charts"])
                except (NotFoundError, ValidationError):
                    continue  # a chart of a field this project lacks: left out
                self._commit()
        result.schemas_new = len(created)

    def _import_collections(
        self, collections: list[dict[str, Any]], result: ImportResult
    ) -> None:
        for c in collections:
            try:
                self._datasets.create(
                    c["name"],
                    description=c.get("description"),
                    scope=c.get("scope") or "local",
                    timezone=c.get("timezone"),
                    id=_id_of(c),
                )
                self._commit()
                result.collections_new += 1
            except AlreadyExistsError:
                result.collections_existing.append(c["name"])

    def _import_records(
        self,
        zf: zipfile.ZipFile,
        manifest: Manifest,
        result: ImportResult,
        progress: Progress | None,
    ) -> None:
        """Each record through `RecordService.add`, with its id. A record whose
        parent or referenced record is later in the bundle waits for it; one
        whose parent or target is in neither the bundle nor the project is
        skipped and named."""
        in_bundle = self._ids_in(zf)
        here: set[uuid.UUID] = set()  # written or found during this import
        waiting: dict[uuid.UUID, list[RecordLine]] = {}
        held: set[uuid.UUID] = set()
        has_files = manifest.files.included
        stored: set[str] = set()
        shapes: dict[str, dict[str, str]] = {}  # schema -> field name -> dtype
        done = 0
        pending_commit = 0
        if progress:
            progress.phase("Adding records", manifest.records)

        def dtypes(schema_name: str) -> dict[str, str]:
            if schema_name not in shapes:
                try:
                    shape = self._schemas.resolve(self._schemas.get(schema_name))
                    shapes[schema_name] = {
                        name: f.dtype for name, f in shape.by_name.items()
                    }
                except NotFoundError:
                    shapes[schema_name] = {}
            return shapes[schema_name]

        def present(record_id: uuid.UUID) -> bool:
            if record_id in here:
                return True
            if self._records.exists(str(record_id)):
                here.add(record_id)
                return True
            return False

        def blocker(line: RecordLine) -> uuid.UUID | None:
            """A record this one needs that is in the bundle but not here yet."""
            needs: list[uuid.UUID | None] = [line.parent] if line.parent else []
            kinds = dtypes(line.schema)
            for name, value in line.data.items():
                dtype = kinds.get(name)
                if dtype == "reference" and isinstance(value, str):
                    needs.append(_uuid(value))
                elif dtype == "reference_list" and isinstance(value, list):
                    needs.extend(_uuid(v) for v in value if isinstance(v, str))
            for need in needs:
                if need and need in in_bundle and not present(need):
                    return need
            return None

        def write(line: RecordLine) -> None:
            nonlocal done, pending_commit
            collection_id = None
            try:
                collection_id = str(self._datasets.id_of(line.collection))
                self._records.add(
                    line.collection,
                    line.schema,
                    line.data,
                    parent_record_id=str(line.parent) if line.parent else None,
                    with_labels=False,
                    record_id=line.id,
                    created_at=_when(line.created_at),
                    updated_at=_when(line.updated_at),
                )
            except (NotFoundError, ValidationError) as e:
                result.note(str(line.id), str(e))
                return
            here.add(line.id)
            result.records_added += 1
            pending_commit += 1
            for ref in spec.file_refs(line.data):
                self._import_file(
                    zf, ref["sha256"], has_files, stored, collection_id, result
                )
            if pending_commit >= IMPORT_BATCH:
                self._commit()
                pending_commit = 0

        def settle(line: RecordLine) -> None:
            """Write `line` unless it waits for another record; then whatever
            was waiting for it, and so on."""
            stack = [line]
            while stack:
                current = stack.pop()
                if present(current.id):
                    result.records_existing += 1
                    continue
                need = blocker(current)
                if need is not None:
                    waiting.setdefault(need, []).append(current)
                    held.add(current.id)
                    continue
                write(current)
                held.discard(current.id)
                stack.extend(waiting.pop(current.id, []))

        for line in self._lines(zf):
            settle(line)
            done += 1
            if progress:
                progress.advance(done)
        self._commit()
        for lines in waiting.values():
            for line in lines:
                if line.id in held:
                    held.discard(line.id)
                    result.note(
                        str(line.id),
                        "a record it sits inside or references was not added",
                    )

    def _import_file(
        self,
        zf: zipfile.ZipFile,
        sha: str,
        has_files: bool,
        stored: set[str],
        collection_id: str | None,
        result: ImportResult,
    ) -> None:
        """Store one file the bundle carries, once, with the collection it is
        for (so placement applies). The bytes must hash to their name."""
        if sha in stored or self._files.exists(sha):
            return
        member = spec.FILES_DIR + sha
        if not has_files or member not in zf.namelist():
            stored.add(sha)
            result.files_missing += 1
            return
        with tempfile.NamedTemporaryFile(prefix="civex-bundle-", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            with zf.open(member) as src:
                shutil.copyfileobj(src, tmp, _CHUNK)
        try:
            ref = self._files.store(tmp_path, collection_id=collection_id)
            if ref.sha256 != sha:
                self._files.discard(ref.sha256)
                result.files_refused += 1
            else:
                result.files_added += 1
        finally:
            tmp_path.unlink(missing_ok=True)
        stored.add(sha)

    def _import_members(
        self,
        zf: zipfile.ZipFile,
        result: ImportResult,
        install_code: bool = True,
        workflows_off: bool = False,
    ) -> None:
        """Workflows, and the text files of their folders. Without
        `install_code` nothing is written: the workflows that would have been
        are counted as dropped. With `workflows_off` each arrives switched off
        (`enabled: false`), so nothing it would start runs until a person
        switches it on.

        Into `_civex/workflows` each is written as the file it is (one already
        there is replaced). Into a host's library each is saved like any
        workflow, so checked: one that fails the check, or whose name a
        workflow here already has, is skipped and named."""
        prefix = spec.WORKFLOWS_DIR
        names = [
            n[len(prefix) :]
            for n in zf.namelist()
            if n.startswith(prefix) and n != prefix
        ]
        if not names:
            return
        if not install_code:
            result.workflows_dropped += len(names)
            return
        in_library = self.workflows_in_library and self.workflows is not None
        if not in_library and self._civex_dir is None:
            return
        here = set(self._workflow_stems()) if in_library else set()
        written: set[str] = set()
        for name in names:
            member = prefix + name
            problem = spec.member_name_problem(name, spec.WORKFLOW_SUFFIXES)
            stem = Path(name).stem
            if problem is None and stem in here:
                problem = "a workflow of that name is already here"
            text: str | None = None
            if problem is None and (in_library or workflows_off):
                try:
                    text = zf.read(member).decode("utf-8")
                except UnicodeDecodeError:
                    problem = "it is not a text file"
            if problem is None and text is not None and workflows_off:
                text = set_enabled_text(text, False)
                problem = _still_on(text)
            if problem is None and in_library:
                assert self.workflows is not None and text is not None
                try:
                    self.workflows.save(stem, text)
                    self._commit()
                except (CivexError, ValueError) as e:
                    problem = str(e) or "it is not a workflow this project can run"
            elif problem is None:
                assert self._civex_dir is not None
                target = self._civex_dir / "workflows"
                target.mkdir(parents=True, exist_ok=True)
                if text is not None:
                    (target / name).write_text(text, encoding="utf-8")
                else:
                    with zf.open(member) as src, (target / name).open("wb") as dst:
                        shutil.copyfileobj(src, dst, _CHUNK)
            if problem:
                result.members_skipped.append(Skipped(member, problem))
                continue
            result.workflows += 1
            written.add(stem)
        self._import_steps(zf, result, written)
        if workflows_off and in_library:
            # Saving a file of a workflow's folder makes a new version of it:
            # whatever was saved, the one that runs is off.
            assert self.workflows is not None
            for stem in written:
                self.workflows.set_enabled(stem, False)
                self._commit()

    def _import_steps(
        self, zf: zipfile.ZipFile, result: ImportResult, written: set[str]
    ) -> None:
        """The text files of the folders of the workflows just written
        (`steps/<workflow>/...`), through the workflow service; a file of any
        other folder is left out."""
        if self.workflows is None or not written:
            return
        for member in zf.namelist():
            parts = member.split("/")
            if (
                not member.startswith(spec.STEPS_DIR)
                or member.endswith("/")
                or len(parts) < 3
                or parts[1] not in written
            ):
                continue
            try:
                self.workflows.write_script(member, zf.read(member).decode("utf-8"))
                self._commit()
            except UnicodeDecodeError:
                result.members_skipped.append(Skipped(member, "it is not a text file"))
                continue
            except (CivexError, ValueError) as e:
                result.members_skipped.append(Skipped(member, str(e)))
                continue
            result.workflow_files += 1

    # -- reading -------------------------------------------------------------

    @staticmethod
    def _open(path: Path) -> zipfile.ZipFile:
        if not path.exists():
            raise NotFoundError(f"File not found: {path}")
        if not zipfile.is_zipfile(path):
            raise BundleError(
                f"{path.name} is not a civex bundle (a zip with a bundle.json inside)"
            )
        return zipfile.ZipFile(path)

    @staticmethod
    def _manifest(zf: zipfile.ZipFile) -> Manifest:
        try:
            raw = zf.read(spec.MANIFEST)
        except KeyError:
            raise BundleError(
                "Not a civex bundle: there is no bundle.json inside"
            ) from None
        try:
            return Manifest.from_dict(json.loads(raw))
        except json.JSONDecodeError as e:
            raise BundleError(f"bundle.json is not valid JSON: {e}") from None

    @staticmethod
    def _lines(zf: zipfile.ZipFile) -> Iterator[RecordLine]:
        with zf.open(spec.RECORDS) as f:
            for raw in f:
                text = raw.decode("utf-8").strip()
                if text:
                    yield RecordLine.parse(text)

    def _ids_in(self, zf: zipfile.ZipFile) -> set[uuid.UUID]:
        """Every record id in the bundle (a first, cheap pass), so a record
        can wait for one that comes later rather than being refused."""
        return {line.id for line in self._lines(zf)}


def _release_name(zf: zipfile.ZipFile) -> str | None:
    """The name of the release a bundle is, from its `release.json` (None for
    a bundle that is not a release's)."""
    try:
        raw = json.loads(zf.read(RELEASE_JSON))
    except (KeyError, ValueError):
        return None
    name = raw.get("name") if isinstance(raw, dict) else None
    return str(name) if name else None


def _still_on(text: str) -> str | None:
    """Why a workflow rewritten to be off would not be, or None when it is off:
    `set_enabled_text` changes only a plain top-level `enabled:` line, so a
    definition that says it another way (a quoted key, flow style) is never
    let in rather than let in switched on."""
    try:
        if parse_workflow(text).enabled is False:
            return None
    except Exception:  # noqa: BLE001 -- not a workflow this civex reads
        return "it is not a workflow this civex can read"
    return "it could not be brought in switched off"


def _id_of(item: dict[str, Any]) -> uuid.UUID | None:
    """The id a bundle names a schema, field or collection by (None: none, or
    not an id), which reading it in keeps where it is free."""
    raw = item.get("id")
    return _uuid(str(raw)) if raw else None


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _add(into: dict[str, dict[str, int]], filename: str, size: int) -> None:
    """Count one file under its kind (its extension; "" has none)."""
    row = into.setdefault(kind_of(filename), {"files": 0, "bytes": 0})
    row["files"] += 1
    row["bytes"] += size
